import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.models import Message
from datetime import datetime, timezone

# --- TEST DATA SETUP ---
# This dataset is designed to test:
# 1. Total count (5 messages)
# 2. Unique sender count (3 senders)
# 3. Top senders ranking (Sender A has 3, B and C have 1)
# 4. Min/Max timestamps

def seed_stats_data(db: Session):
    now_ts = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    messages = [
        # m1: Sender A, ts=10:00
        Message(message_id="m1", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-15T10:00:00Z", text="Msg 1 A", created_at=now_ts),
        # m2: Sender C, ts=09:00 (MIN TS)
        Message(message_id="m2", from_msisdn="+222333444555", to_msisdn="+14155550100", 
                ts="2025-01-14T09:00:00Z", text="Msg 2 C", created_at=now_ts),
        # m3: Sender B, ts=10:30
        Message(message_id="m3", from_msisdn="+111222333444", to_msisdn="+14155550100", 
                ts="2025-01-15T10:30:00Z", text="Msg 3 B", created_at=now_ts),
        # m4: Sender A, ts=11:00
        Message(message_id="m4", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-15T11:00:00Z", text="Msg 4 A", created_at=now_ts),
        # m5: Sender A, ts=12:00 (MAX TS)
        Message(message_id="m5", from_msisdn="+919876543210", to_msisdn="+14155550100", 
                ts="2025-01-16T12:00:00Z", text="Msg 5 A", created_at=now_ts),
    ]
    db.add_all(messages)
    db.commit()

@pytest.fixture(scope="function")
def setup_stats_data(db_session: Session):
    """Fixture to seed the database with stats-specific data before each test."""
    seed_stats_data(db_session)
    db_session.flush()  # Ensure data is visible in the same transaction
    yield

# --- TESTS ---

def test_stats_empty_database(client_fixture: TestClient, db_session: Session):
    """Test /stats returns zeros and nulls when the database is empty."""
    # Ensure database is empty by overriding the session fixture's setup
    db_session.query(Message).delete()
    db_session.commit()
    
    response = client_fixture.get("/stats")
    assert response.status_code == 200
    data = response.json()
    
    # Check null/zero requirements
    assert data['total_messages'] == 0
    assert data['senders_count'] == 0
    assert data['messages_per_sender'] == []
    assert data['first_message_ts'] is None
    assert data['last_message_ts'] is None

def test_stats_correctness_with_data(setup_stats_data, client_fixture: TestClient):
    """Test /stats calculates all metrics correctly based on seeded data."""
    response = client_fixture.get("/stats")
    assert response.status_code == 200
    data = response.json()
    
    # 1. Total Messages and Senders Count
    assert data['total_messages'] == 5 # m1, m2, m3, m4, m5
    assert data['senders_count'] == 3 # A, B, C
    
    # 2. Messages per Sender (Top 10, sorted by count desc)
    senders = data['messages_per_sender']
    assert len(senders) == 3
    
    # Check sorting: A (3), B (1), C (1). If counts are equal (B and C), secondary sort is undefined, but the primary sort must be correct.
    assert senders[0]['from'] == "+919876543210" # Sender A (count: 3)
    assert senders[0]['count'] == 3
    
    # Check sum of listed senders matches total messages
    total_listed_messages = sum(s['count'] for s in senders)
    assert total_listed_messages == data['total_messages']
    
    # 3. Timestamps
    assert data['first_message_ts'] == "2025-01-14T09:00:00Z" # m2
    assert data['last_message_ts'] == "2025-01-16T12:00:00Z" # m5