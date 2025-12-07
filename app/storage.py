from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import OperationalError
from typing import Generator

from app.config import settings
from app.models import Base, Message
from app.logging_utils import logger

# SQLAlchemy Engine
# The 'check_same_thread=False' is necessary for SQLite when using it with FastAPI's 
# asynchronous routes, as standard SQLite connections are single-threaded.
engine = create_engine(
    settings.DATABASE_URL, 
    connect_args={"check_same_thread": False}
)

# SessionLocal is the factory for creating new Session objects
SessionLocal = sessionmaker(
    autocommit=False, 
    autoflush=False, 
    bind=engine
)

def create_db_and_tables():
    """
    Creates the database tables based on the models defined in Base.
    This also serves as a readiness check for the DB schema being applied[cite: 126].
    """
    logger.info("Attempting to create database tables...")
    try:
        # Base.metadata.create_all attempts to create the tables 
        # only if they don't exist.
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables successfully created or already exist.")
        return True
    except OperationalError as e:
        logger.error(f"Failed to connect to or initialize database: {e}")
        return False

# Dependency: Generator for getting a database session
def get_db() -> Generator[Session, None, None]:
    """
    Yields a database session that must be closed afterwards.
    Used as a dependency injector in FastAPI routes.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        # Ensures the session is closed even if an error occurs
        db.close()

# --- Readiness Check Helper ---

def is_db_ready() -> bool:
    """
    Checks if the database is reachable and the schema is applied[cite: 126].
    This is used by the /health/ready probe.
    """
    # Simply running create_db_and_tables serves this purpose.
    # It attempts a connection and applies the schema.
    return create_db_and_tables()