import hmac
import hashlib

# --- CONFIGURATION ---
SECRET = b"testsecret" 
# ---------------------

def generate_signature(body_str: str) -> str:
    """Computes the HMAC-SHA256 signature of the raw JSON body bytes."""
    body_bytes = body_str.encode('utf-8')
    signature = hmac.new(SECRET, body_bytes, hashlib.sha256).hexdigest()
    return signature

# Use a compact, single-line JSON string
# This MUST be the exact content you place in Postman's Raw body field.
body_to_sign = '{"message_id":"m1","from":"+919876543210","to":"+14155550100","ts":"2025-01-15T10:00:00Z","text":"Hello"}'
NEW_VALID_SIG = generate_signature(body_to_sign)
print(NEW_VALID_SIG)