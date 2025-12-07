import time
import uuid
import logging
from fastapi import FastAPI, Request, Response, status, HTTPException, Depends, Query
from fastapi.responses import JSONResponse
from typing import Callable, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct
from datetime import datetime, timezone 
from app.utils import verify_signature
from app.config import settings
from app.logging_utils import logger, setup_logging
from app.storage import create_db_and_tables, is_db_ready, get_db
from app.models import Message, WebhookMessage, MessageOut, MessagesResponse, StatsResponse, SenderCount
from app.metrics import (
    HTTP_REQUESTS_TOTAL,
    WEBHOOK_REQUESTS_TOTAL,
    REQUEST_LATENCY_MS,
    get_metrics_content
) 

# Initialize application logger immediately
setup_logging()

# --- Application Startup ---
# We initialize the DB and check the secret key right away.
try:
    # 1. Check WEBHOOK_SECRET status (will be used by /health/ready)
    if not settings.WEBHOOK_SECRET:
        logger.error("WEBHOOK_SECRET environment variable is not set or is empty.")
        # If not set, /health/ready will fail (503), as required
    
    # 2. Database Initialization
    # Attempt to create tables. This serves as a connection test and schema application.
    db_initialized = create_db_and_tables()
    if not db_initialized:
        logger.error("Database connection failed during startup.")

except Exception as e:
    logger.critical(f"Fatal error during application startup: {e}")
    # Application will likely fail to start in a way that requires manual intervention

# --- FastAPI App Instance ---
app = FastAPI(
    title="Lyftr AI Webhook API",
    version="1.0.0",
    description="Containerized Webhook API for message ingestion and reporting.",
)


# --- Global Middleware (Logging and Request ID) ---

@app.middleware("http")
async def log_requests_middleware(request: Request, call_next: Callable[[Request], Any]) -> Response:
    """
    Middleware to handle:
    1. Generating a unique request_id.
    2. Measuring request latency.
    3. Ensuring structured JSON logging and Prometheus metric collection.
    """
    start_time = time.time()
    
    # 1. Generate unique request_id
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id

    # Create a request-specific logger (child logger)
    request_logger = logger.getChild(request_id)
    
    try:
        # Pass the request to the route handler
        response: Response = await call_next(request)
        
        # 2. Log details and METRICS update (Success/Non-Error path)
        process_time = time.time() - start_time
        latency_ms = int(process_time * 1000)
        
        # METRICS: Observe latency
        REQUEST_LATENCY_MS.labels(path=request.url.path).observe(latency_ms)
        
        # METRICS: Increment HTTP total counter
        HTTP_REQUESTS_TOTAL.labels(path=request.url.path, status=response.status_code).inc()
        
        # 3. Inject structured log keys into the logger context
        log_context = {
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "latency_ms": latency_ms,
        }
        
        # Log the request details using the extra parameter
        request_logger.info("Request processed.", extra=log_context)
        
        return response
        
    except Exception as e:
        # Handle exceptions gracefully
        process_time = time.time() - start_time
        latency_ms = int(process_time * 1000)
        
        # METRICS: Observe latency (on crash)
        REQUEST_LATENCY_MS.labels(path=request.url.path).observe(latency_ms)
        
        # METRICS: Increment HTTP total counter for 500 status
        HTTP_REQUESTS_TOTAL.labels(path=request.url.path, status=500).inc()
        
        # Log the error with all context
        log_context = {
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": 500,
            "latency_ms": latency_ms,
        }
        request_logger.error(f"Request failed with unhandled exception: {e}", exc_info=True, extra=log_context)
        
        # Re-raise the exception or return a generic error response
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal Server Error"},
        )

# --- Health Probes ---

@app.get("/health/live", status_code=status.HTTP_200_OK, tags=["Health"])
async def health_live():
    """
    Liveness probe: always returns 200 once the application is running.
    """
    return {"status": "ok"}

@app.get("/health/ready", tags=["Health"])
async def health_ready():
    """
    Readiness probe: returns 200 only if DB is reachable/schema is applied and 
    WEBHOOK_SECRET is set. Otherwise returns 503.
    """
    # 1. Check WEBHOOK_SECRET
    if not settings.WEBHOOK_SECRET:
        logger.warning("Readiness failed: WEBHOOK_SECRET is not set.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WEBHOOK_SECRET is not configured."
        )

    # 2. Check Database connectivity and schema application
    if not is_db_ready():
        logger.warning("Readiness failed: Database is unreachable or schema is not applied.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database not ready."
        )

    return {"status": "ready"}

# --- Webhook Ingestion Route ---

@app.post(
    "/webhook", 
    status_code=status.HTTP_200_OK, 
    tags=["Messages"],
    dependencies=[Depends(verify_signature)] # Runs HMAC verification
)
async def post_webhook(
    request: Request,
    message: WebhookMessage, # Handles Pydantic validation (422)
    db: Session = Depends(get_db)
):
    """
    Ingest inbound messages exactly once, validating signature and payload.
    """
    
    request_logger = logger.getChild(request.state.request_id)
    now_ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    
    # 1. Check for existence (Idempotency)
    existing_message = db.query(Message).filter(Message.message_id == message.message_id).first()
    
    if existing_message:
        # Subsequent calls: Must still return 200 {"status": "ok"} (idempotent)
        result = "duplicate"
        log_context = {
            "message_id": message.message_id,
            "dup": True,
            "result": result
        }
        # METRICS: Increment webhook counter
        WEBHOOK_REQUESTS_TOTAL.labels(result=result).inc() 
        request_logger.info("Webhook received duplicate message.", extra=log_context)
        return {"status": "ok"}
    
    # 2. Insert the new message
    try:
        new_message = Message(
            message_id=message.message_id,
            from_msisdn=message.from_msisdn,
            to_msisdn=message.to_msisdn,
            ts=message.ts.isoformat().replace("+00:00", "Z"),
            text=message.text,
            created_at=now_ts
        )
        
        db.add(new_message)
        db.commit()
        
        result = "created"
        log_context = {
            "message_id": message.message_id,
            "dup": False,
            "result": result
        }
        # METRICS: Increment webhook counter
        WEBHOOK_REQUESTS_TOTAL.labels(result=result).inc()
        request_logger.info("Webhook successfully created new message.", extra=log_context)
        return {"status": "ok"}
        
    except Exception as e:
        db.rollback()
        
        # Handle cases where Pydantic passes but DB fails unexpectedly
        result = "db_error"
        log_context = {
            "message_id": message.message_id,
            "dup": False,
            "result": result
        }
        # METRICS: Increment webhook counter
        WEBHOOK_REQUESTS_TOTAL.labels(result=result).inc()
        request_logger.error(f"Failed to insert message into DB: {e}", exc_info=True, extra=log_context)
        
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error during persistence."
        )

# --- Message Listing Route ---

@app.get(
    "/messages", 
    response_model=MessagesResponse,
    status_code=status.HTTP_200_OK, 
    tags=["Messages"]
)
async def get_messages(
    db: Session = Depends(get_db),
    # Pagination Parameters
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    
    # Filter Parameters
    from_msisdn: Optional[str] = Query(default=None, alias="from"),
    since: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None)
):
    """
    List stored messages with pagination and basic filters.
    Ordering: ts ASC, message_id ASC.
    """
    
    query = db.query(Message)

    # 1. Apply Filters
    if from_msisdn:
        query = query.filter(Message.from_msisdn == from_msisdn)
    if since:
        query = query.filter(Message.ts >= since)
    if q:
        query = query.filter(Message.text.ilike(f"%{q}%"))

    # 2. Calculate Total Count
    total_records = query.count() # Total must reflect the count matching filters

    # 3. Apply Ordering, Offset, and Limit
    query = query.order_by(Message.ts.asc(), Message.message_id.asc())
    messages = query.offset(offset).limit(limit).all()

    # 4. Format Response (Pydantic ORM mode handles Message -> MessageOut)
    message_out_data = [MessageOut.model_validate(msg, from_attributes=True) for msg in messages]

    return MessagesResponse(
        data=message_out_data,
        total=total_records,
        limit=limit,
        offset=offset
    )

# --- Analytics Route ---

@app.get(
    "/stats", 
    response_model=StatsResponse,
    status_code=status.HTTP_200_OK, 
    tags=["Analytics"]
)
async def get_stats(
    db: Session = Depends(get_db)
):
    """
    Provide simple message-level analytics.
    """
    
    # 1. total_messages
    total_messages = db.query(Message).count()
    
    # Check if there are any messages
    if total_messages == 0:
        return StatsResponse(
            total_messages=0, 
            senders_count=0, 
            messages_per_sender=[], 
            first_message_ts=None, 
            last_message_ts=None
        )

    # 2. senders_count
    senders_count = db.query(func.count(distinct(Message.from_msisdn))).scalar()
    
    # 3. messages_per_sender (Top 10, sorted by count desc)
    top_senders_results = (
        db.query(
            Message.from_msisdn,
            func.count(Message.from_msisdn).label('count')
        )
        .group_by(Message.from_msisdn)
        .order_by(func.count(Message.from_msisdn).desc())
        .limit(10)
        .all()
    )
    
    messages_per_sender_list = [
        SenderCount.model_validate(
            {'from': result.from_msisdn, 'count': result.count},
            by_alias=True
        ) 
        for result in top_senders_results
    ]
    
    # 4. first_message_ts and last_message_ts
    first_message_ts = db.query(func.min(Message.ts)).scalar()
    last_message_ts = db.query(func.max(Message.ts)).scalar()
    
    return StatsResponse(
        total_messages=total_messages,
        senders_count=senders_count,
        messages_per_sender=messages_per_sender_list,
        first_message_ts=first_message_ts,
        last_message_ts=last_message_ts
    )

# --- Prometheus Metrics Endpoint (OPTIONAL) ---

@app.get("/metrics", status_code=status.HTTP_200_OK, tags=["Metrics"])
async def get_metrics():
    """
    Expose Prometheus-style metrics in the required text exposition format.
    """
    metrics_content = get_metrics_content()
    
    return Response(
        content=metrics_content,
        media_type="text/plain; version=0.0.4; charset=utf-8"
    )