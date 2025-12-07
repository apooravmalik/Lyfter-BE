import pytest
from fastapi.testclient import TestClient
from app.models import Message
from datetime import datetime, timezone
from sqlalchemy.orm import Session

# Helper to insert data directly into the test DB
def seed_test_data(db: Session):
    now_ts = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    messages = [
        # m1: ts=10:00, from=+91987, text="Hello"
        Message(message_id="m1", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-15T10:00:00Z", text="Hello world", created_at=now_ts),
        # m2: ts=09:00, from=+91987, text="Earlier"
        Message(message_id="m2", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-15T09:00:00Z", text="Earlier check", created_at=now_ts),
        # m3: ts=10:30, from=+11122, text="Late"
        Message(message_id="m3", from_msisdn="+111222333444", to_msisdn="+14155550100", 
                ts="2025-01-15T10:30:00Z", text="Late message", created_at=now_ts),
        # m4: ts=11:00, from=+91987, text="Search"
        Message(message_id="m4", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-15T11:00:00Z", text="This is a SEARCH test.", created_at=now_ts),
    ]
    db.add_all(messages)
    db.commit()

@pytest.fixture(scope="function")
def setup_messages(db_session: Session):
    """Seed data before each test."""
    seed_test_data(db_session)
    db_session.flush()  # Ensure data is visible in the same transaction
    yield

def test_messages_basic_listing_and_ordering(setup_messages, client_fixture: TestClient):
    # Tests default limit (50) and required ordering (ts ASC, message_id ASC)
    response = client_fixture.get("/messages")
    assert response.status_code == 200
    data = response.json()
    
    assert data['total'] == 4
    assert data['limit'] == 50
    assert data['offset'] == 0
    
    # Check required ordering: m2 (09:00), m1 (10:00), m3 (10:30), m4 (11:00)
    assert data['data'][0]['message_id'] == 'm2'
    assert data['data'][1]['message_id'] == 'm1'
    assert data['data'][2]['message_id'] == 'm3'
    assert data['data'][3]['message_id'] == 'm4'

def test_messages_pagination(setup_messages, client_fixture: TestClient):
    # Tests limit=2, offset=1
    response = client_fixture.get("/messages?limit=2&offset=1")
    assert response.status_code == 200
    data = response.json()
    
    assert data['total'] == 4 # Total is independent of pagination
    assert data['limit'] == 2
    assert data['offset'] == 1
    assert len(data['data']) == 2
    
    # Expected: m1 (index 1) and m3 (index 2)
    assert data['data'][0]['message_id'] == 'm1'
    assert data['data'][1]['message_id'] == 'm3'

def test_messages_filter_by_from_msisdn(setup_messages, client_fixture: TestClient):
    # Tests filter by 'from'
    # First, verify data exists without filter
    all_messages = client_fixture.get("/messages")
    print(f"\n=== ALL MESSAGES (no filter) ===")
    print(f"Total: {all_messages.json()['total']}")
    for msg in all_messages.json()['data']:
        print(f"  - {msg['message_id']}: from={msg['from']}")
    
    # Now test with filter - use params dict to ensure proper encoding
    response = client_fixture.get("/messages", params={"from": "+919876543210"})
    print(f"\n=== FILTERED MESSAGES (from=+919876543210) ===")
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    
    assert response.status_code == 200
    data = response.json()
    
    assert data['total'] == 3 # Should include m1, m2, m4
    assert len(data['data']) == 3
    
    # Check ordering is preserved (m2, m1, m4)
    assert data['data'][0]['message_id'] == 'm2'
    assert data['data'][2]['message_id'] == 'm4'

def test_messages_filter_by_since(setup_messages, client_fixture: TestClient):
    # Tests filter by 'since' (ts >= since)
    # Filter should exclude m2 (09:00)
    response = client_fixture.get("/messages?since=2025-01-15T09:30:00Z")
    assert response.status_code == 200
    data = response.json()
    
    assert data['total'] == 3 # Should include m1, m3, m4
    assert len(data['data']) == 3
    assert data['data'][0]['message_id'] == 'm1' # m1 (10:00) is first

def test_messages_filter_by_q(setup_messages, client_fixture: TestClient):
    # Tests free-text search (case-insensitive substring)
    response = client_fixture.get("/messages?q=search")
    assert response.status_code == 200
    data = response.json()
    
    assert data['total'] == 1
    assert data['data'][0]['message_id'] == 'm4'