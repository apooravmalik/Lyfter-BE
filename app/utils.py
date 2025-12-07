import hmac
import hashlib
from fastapi import Header, HTTPException, Request, status
from typing import Annotated

from .config import settings
from .logging_utils import logger

async def verify_signature(
    request: Request,
    x_signature: Annotated[str, Header(alias="X-Signature")]
):
    """
    FastAPI Dependency to validate the HMAC-SHA256 signature of the raw request body.
    
    If the signature is missing or invalid, it raises a 401 error.
    """
    
    # 1. Get the raw request body bytes
    # The body must be read before the route handler, and request.body() is an async function.
    body = await request.body()
    
    secret_bytes = settings.WEBHOOK_SECRET.encode('utf-8')
    
    # 2. Compute the signature: HMAC-SHA256 of raw request body using WEBHOOK_SECRET
    computed_signature = hmac.new(
        secret_bytes, 
        body, 
        hashlib.sha256
    ).hexdigest()
    
    # 3. Compare the computed signature with the header value
    # We use hmac.compare_digest for constant-time comparison to mitigate timing attacks.
    if not hmac.compare_digest(computed_signature, x_signature):
        # 4. If invalid: return 401, log an error, and do not insert to DB
        logger.error(
            "Invalid signature received on webhook",
            extra={
                "request_id": request.state.request_id,
                "result": "invalid_signature"
            }
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid signature"
        )
    
    # Store the raw body on the request state for the route handler to access (if needed)
    request.state.raw_body = body
    
    # Signature is valid, proceed to the route handler.
    return True