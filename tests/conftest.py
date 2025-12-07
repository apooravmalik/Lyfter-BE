import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.main import app as fastapi_app
from app.models import Base
from app.storage import get_db

# Use a temporary, in-memory SQLite database for testing
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="session", autouse=True)
def setup_db():
    """Create and drop the tables for the entire test session."""
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)

@pytest.fixture(scope="function")
def db_session():
    """Create a new database session for each test and rollback after."""
    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)

    yield session

    session.close()
    transaction.rollback()
    connection.close()

@pytest.fixture(scope="function")
def client_fixture(db_session):
    """
    Overrides the dependency to use the test database session.
    Returns a TestClient instance.
    """
    def override_get_db():
        try:
            yield db_session
        finally:
            pass  # Don't close here, let db_session fixture handle it

    # Override the dependency in the main application
    fastapi_app.dependency_overrides[get_db] = override_get_db

    # Create client without context manager to avoid premature cleanup
    client = TestClient(fastapi_app)
    yield client
    
    # Clean up
    client.close()
    fastapi_app.dependency_overrides.clear()