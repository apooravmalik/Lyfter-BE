import time
import uuid
import logging
from fastapi import FastAPI, Request, Response, status, HTTPException, Depends, Query
from fastapi.responses import JSONResponse
from typing import Callable, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct
from datetime import datetime, timezone 

# Import our custom modules
from app.utils import verify_signature
from app.config import settings
from app.logging_utils import logger, setup_logging
from app.storage import create_db_and_tables, is_db_ready, get_db
from app.models import Message, WebhookMessage, MessageOut, MessagesResponse, StatsResponse, SenderCount

# Initialize application logger immediately
setup_logging()

# --- Application Startup ---
# We initialize the DB and check the secret key right away.
try:
    # 1. Check WEBHOOK_SECRET status (will be used by /health/ready)
    if not settings.WEBHOOK_SECRET:
        logger.error("WEBHOOK_SECRET environment variable is not set or is empty.")
        # We don't exit here, but the /health/ready endpoint will return 503.
    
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
    title="Message Webhook API",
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
    3. Ensuring structured JSON logging for every request.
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
        
        # 2. Log details after response is generated
        process_time = time.time() - start_time
        latency_ms = int(process_time * 1000)
        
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
        
        # Log the error with all context
        log_context = {
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": 500, # Assuming unhandled exceptions result in 500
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
    dependencies=[Depends(verify_signature)] # Runs HMAC verification BEFORE processing the body
)
async def post_webhook(
    request: Request,
    message: WebhookMessage, # FastAPI handles Pydantic validation here (returns 422 on failure)
    db: Session = Depends(get_db)
):
    """
    Ingest inbound messages exactly once, validating signature and payload.
    Returns 200 {"status": "ok"} on success or duplicate.
    Returns 401 on invalid signature (handled by verify_signature dependency).
    Returns 422 on invalid payload (handled by FastAPI/Pydantic).
    """
    
    # Extract request logger context
    request_logger = logger.getChild(request.state.request_id)
    
    # Prepare data for insertion
    now_ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    
    # 1. Check for existence (Idempotency)
    existing_message = db.query(Message).filter(Message.message_id == message.message_id).first()
    
    if existing_message:
        # Subsequent calls with the same message_id and valid signature:
        # Must not insert a second row (enforced by the check).
        # Must still return 200 {"status": "ok"} (idempotent).
        
        log_context = {
            "message_id": message.message_id,
            "dup": True,
            "result": "duplicate"
        }
        request_logger.info("Webhook received duplicate message.", extra=log_context)
        return {"status": "ok"}
    
    # 2. Insert the new message
    try:
        new_message = Message(
            message_id=message.message_id,
            from_msisdn=message.from_msisdn,
            to_msisdn=message.to_msisdn,
            ts=message.ts.isoformat().replace("+00:00", "Z"), # Ensure UTC Z suffix for storage
            text=message.text,
            created_at=now_ts # Server time of insertion
        )
        
        db.add(new_message)
        db.commit()
        
        # First valid call for a given message_id: Insert a row and Return 200
        log_context = {
            "message_id": message.message_id,
            "dup": False,
            "result": "created"
        }
        request_logger.info("Webhook successfully created new message.", extra=log_context)
        return {"status": "ok"}
        
    except Exception as e:
        # Catch unexpected DB errors (e.g., if somehow the UNIQUE constraint failed unexpectedly)
        db.rollback()
        
        log_context = {
            "message_id": message.message_id,
            "dup": False,
            "result": "db_error" # Custom result for unhandled persistence errors
        }
        request_logger.error(f"Failed to insert message into DB: {e}", exc_info=True, extra=log_context)
        # We must not expose stack traces.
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
    limit: int = Query(default=50, ge=1, le=100), # Default 50, Min 1, Max 100
    offset: int = Query(default=0, ge=0), # Default 0, Min 0
    
    # Filter Parameters
    from_msisdn: Optional[str] = Query(default=None, alias="from"), # Filter by exact match
    since: Optional[str] = Query(default=None), # Filter by ts >= since (ISO-8601)
    q: Optional[str] = Query(default=None) # Free-text search in text (case-insensitive substring)
):
    """
    List stored messages with pagination and basic filters.
    Ordering: ts ASC, message_id ASC.
    """
    
    # Start the base query
    query = db.query(Message)

    # --- 1. Apply Filters ---
    
    # Filter by 'from_msisdn' exact match
    if from_msisdn:
        query = query.filter(Message.from_msisdn == from_msisdn)

    # Filter by 'since' timestamp (ts >= since)
    if since:
        # We can rely on ISO-8601 string comparison since the format is standardized.
        query = query.filter(Message.ts >= since)

    # Filter by 'q' (free-text search in text, case-insensitive substring)
    if q:
        # Use SQLAlchemy's ilike for case-insensitive LIKE comparison (supported by SQLite)
        query = query.filter(Message.text.ilike(f"%{q}%"))

    # --- 2. Calculate Total Count ---
    # Total must reflect the count matching filters, ignoring limit/offset.
    total_records = query.count()

    # --- 3. Apply Ordering, Offset, and Limit ---
    
    # Deterministic ordering: ORDER BY ts ASC, message_id ASC
    query = query.order_by(Message.ts.asc(), Message.message_id.asc())
    
    # Apply pagination
    messages = query.offset(offset).limit(limit).all()

    # --- 4. Format Response ---
    
    # Use the Pydantic model to format the output
    message_out_data = [MessageOut.model_validate(msg, by_alias=True) for msg in messages]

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
    
    # 1. total_messages (Total count of all messages)
    total_messages = db.query(Message).count()
    
    # Check if there are any messages before running complex aggregations
    if total_messages == 0:
        return StatsResponse(
            total_messages=0, 
            senders_count=0, 
            messages_per_sender=[], 
            first_message_ts=None, 
            last_message_ts=None
        )

    # 2. senders_count (Count of unique 'from_msisdn')
    senders_count = db.query(func.count(distinct(Message.from_msisdn))).scalar()
    
    # 3. messages_per_sender (Top 10 senders, sorted by count desc)
    # This query groups by sender, orders by count, and limits to 10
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
    
    # 4. first_message_ts (Min timestamp) and last_message_ts (Max timestamp)
    first_message_ts = db.query(func.min(Message.ts)).scalar()
    last_message_ts = db.query(func.max(Message.ts)).scalar()
    
    return StatsResponse(
        total_messages=total_messages,
        senders_count=senders_count,
        messages_per_sender=messages_per_sender_list,
        first_message_ts=first_message_ts,
        last_message_ts=last_message_ts
    )

# @app.get("/metrics", status_code=status.HTTP_200_OK, tags=["Metrics"])
# async def get_metrics():
#     ...