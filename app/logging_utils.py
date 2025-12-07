import logging
import json
import time
from datetime import datetime, timezone
from typing import Dict, Any

from .config import settings

# --- Custom JSON Formatter ---

class JsonFormatter(logging.Formatter):
    """
    A custom logging formatter that outputs logs as structured JSON objects.
    """
    def format(self, record: logging.LogRecord) -> str:
        # Base required log keys 
        log_record: Dict[str, Any] = {
            # ts (server time, ISO-8601 UTC)
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "message": record.getMessage(),
            # These fields are expected to be set in the extra dict by middleware
            "request_id": getattr(record, "request_id", None),
            "method": getattr(record, "method", None),
            "path": getattr(record, "path", None),
            "status": getattr(record, "status", None),
            # latency_ms
            "latency_ms": getattr(record, "latency_ms", None),
        }

        # Add /webhook specific fields if they exist in the log record [cite: 165]
        if log_record["path"] == "/webhook":
            # message_id [cite: 167], dup [cite: 168], result [cite: 169]
            webhook_fields = {
                "message_id": getattr(record, "message_id", None),
                "dup": getattr(record, "dup", None),
                "result": getattr(record, "result", None)
            }
            log_record.update(webhook_fields)

        # Remove None values for cleaner logs
        log_record = {k: v for k, v in log_record.items() if v is not None}
        
        return json.dumps(log_record)

# --- Logger Setup ---

def setup_logging():
    """
    Sets up the application logger with the custom JSON formatter and level.
    """
    # Use the root logger or a specific app logger
    logger = logging.getLogger("api_app")
    logger.setLevel(settings.LOG_LEVEL)

    # Prevent logs from propagating to the root handler (which might be default plain text)
    if logger.hasHandlers():
        logger.handlers.clear()
        
    # Create a stream handler that outputs to stdout
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    
    logger.addHandler(handler)

    # Set up uvicorn loggers to use our handler, preventing duplicate/plain logs
    logging.getLogger("uvicorn.error").handlers = [handler]
    logging.getLogger("uvicorn.access").handlers = [handler]
    
    return logger

# Initialize the logger
logger = setup_logging()