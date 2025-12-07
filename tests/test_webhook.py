import pytest
import hmac
import hashlib
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.models import Message

# The secret key used in the application config for local testing
TEST_WEBHOOK_SECRET = "testsecret"

# Standard valid compact JSON body
VALID_BODY_JSON = '{"message_id":"m_test_1","from":"+919876543210","to":"+14155550100","ts":"2025-01-15T10:00:00Z","text":"Hello world"}'

@pytest.fixture(scope="function")  # Changed from module to function
def generate_signature():
    """Fixture that returns a function to calculate the HMAC signature."""
    secret_bytes = TEST_WEBHOOK_SECRET.encode('utf-8')

    def _generate_signature(body_str: str) -> str:
        """Computes the HMAC-SHA256 signature of the raw JSON body bytes."""
        body_bytes = body_str.encode('utf-8')
        signature = hmac.new(secret_bytes, body_bytes, hashlib.sha256).hexdigest()
        return signature
    return _generate_signature

def get_message_count(db_session: Session) -> int:
    """Helper to get the current message count from the database."""
    return db_session.query(Message).count()

def test_invalid_signature_401(client_fixture: TestClient, db_session: Session):
    """Test POST /webhook fails with 401 on invalid X-Signature header."""
    initial_count = get_message_count(db_session)
    
    response = client_fixture.post(
        "/webhook",
        content=VALID_BODY_JSON,
        headers={
            "Content-Type": "application/json",
            "X-Signature": "123_invalid_sig"
        }
    )
    
    # Must return 401
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid signature"}
    
    # Must not insert anything into DB
    assert get_message_count(db_session) == initial_count

def test_valid_first_insert_200(client_fixture: TestClient, db_session: Session, generate_signature):
    """Test POST /webhook successfully inserts a new message and returns 200."""
    initial_count = get_message_count(db_session)
    valid_sig = generate_signature(VALID_BODY_JSON)
    
    response = client_fixture.post(
        "/webhook",
        content=VALID_BODY_JSON,
        headers={
            "Content-Type": "application/json",
            "X-Signature": valid_sig
        }
    )
    
    # Must return 200 {"status": "ok"}
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    
    # Must insert a new row
    assert get_message_count(db_session) == initial_count + 1

def test_duplicate_insert_idempotency(client_fixture: TestClient, db_session: Session, generate_signature):
    """
    Test that a second call with the same message_id is idempotent.
    We rely on the previous test or run a successful insert first.
    """
    # 1. First, ensure a valid message is inserted
    duplicate_body = '{"message_id":"m_idempotent_1","from":"+919876543210","to":"+14155550100","ts":"2025-01-16T12:00:00Z","text":"Idempotency test"}'
    valid_sig = generate_signature(duplicate_body)
    
    client_fixture.post(
        "/webhook",
        content=duplicate_body,
        headers={"Content-Type": "application/json", "X-Signature": valid_sig}
    )
    
    # Get count after first successful insert
    initial_count = get_message_count(db_session)
    
    # 2. Send the exact same request again
    response = client_fixture.post(
        "/webhook",
        content=duplicate_body,
        headers={"Content-Type": "application/json", "X-Signature": valid_sig}
    )
    
    # Must still return 200 {"status": "ok"} (idempotent)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    
    # Must not insert a second row
    assert get_message_count(db_session) == initial_count

def test_invalid_payload_422(client_fixture: TestClient, db_session: Session, generate_signature):
    """Test POST /webhook fails with 422 on invalid message format (Pydantic validation)."""
    # Invalid body: 'from' field does not start with '+'
    invalid_payload = '{"message_id":"m_bad_payload","from":"919876543210","to":"+14155550100","ts":"2025-01-17T13:00:00Z","text":"Bad format"}'
    valid_sig_for_invalid = generate_signature(invalid_payload)
    initial_count = get_message_count(db_session)
    
    response = client_fixture.post(
        "/webhook",
        content=invalid_payload,
        headers={
            "Content-Type": "application/json",
            "X-Signature": valid_sig_for_invalid
        }
    )
    
    # Invalid payload must return 422 (FastAPI/Pydantic style)
    assert response.status_code == 422
    
    # Must not insert anything into DB
    assert get_message_count(db_session) == initial_count