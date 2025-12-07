from sqlalchemy import Column, String, Text
from sqlalchemy.ext.declarative import declarative_base
from pydantic import BaseModel, field_validator, field_serializer, Field
from typing import Optional
from datetime import datetime
import re

# Base class for declarative class definitions
Base = declarative_base()

class Message(Base):
    """
    Data model for storing inbound WhatsApp-like messages.
    """
    __tablename__ = 'messages'

    # message_id: Used for idempotency check and as the primary key.
    message_id = Column(String, primary_key=True)

    # from_msisdn: The sender's phone number in E.164 format.
    # to_msisdn: The recipient's phone number in E.164 format.
    from_msisdn = Column(String, nullable=False)
    to_msisdn = Column(String, nullable=False)

    # ts: The timestamp of the message, stored as an ISO-8601 UTC string.
    ts = Column(String, nullable=False)

    # text: Optional message content, max length 4096.
    text = Column(Text, nullable=True)
    
    # created_at: The server time when the row was first inserted (ISO-8601).
    created_at = Column(String, nullable=False)

    def __repr__(self):
        return f"<Message(id='{self.message_id}', from='{self.from_msisdn}')>"
    
# E.164-like format: starts with '+', then only digits.
E164_REGEX = re.compile(r"^\+\d+$")
MAX_TEXT_LENGTH = 4096

class WebhookMessage(BaseModel):
    """
    Pydantic model for validating the incoming JSON body of POST /webhook.
    """
    message_id: str
    from_msisdn: str = Field(alias="from") # Request field is "from"
    to_msisdn: str = Field(alias="to")     # Request field is "to"
    ts: datetime # Use datetime for validation, will be converted back to string for storage
    text: Optional[str] = None

    # Use field_validator to enforce E.164-like format for 'from' and 'to'
    @field_validator('from_msisdn', 'to_msisdn')
    @classmethod
    def validate_msisdn(cls, v):
        if not v or not E164_REGEX.match(v):
            raise ValueError("must be in E.164-like format (e.g., +1234567890)")
        return v
    
    # Use field_validator to check the text length
    @field_validator('text')
    @classmethod
    def validate_text_length(cls, v):
        if v is not None and len(v) > MAX_TEXT_LENGTH:
            raise ValueError(f"Text length must be less than {MAX_TEXT_LENGTH}")
        return v

    # Use field_serializer to ensure the 'ts' is stored/returned as the required ISO-8601 UTC string with Z suffix
    @field_serializer('ts')
    def serialize_ts(self, dt: datetime, _info):
        # Format the datetime object to ISO-8601 with Z suffix (UTC)
        # Note: Pydantic automatically parses the 'Z' suffix, but we ensure output format is correct.
        return dt.isoformat().replace("+00:00", "Z")

    model_config = {
        # This tells Pydantic to look for the alias names in the incoming data.
        "populate_by_name": True,
        # For clarity and strictness, ensure the field validator modes are correct
        "validate_assignment": True, 
        "validate_default": True
    }
        
        
# --- Response Body for GET /messages ---

class MessageOut(BaseModel):
    """
    Schema for a single message object returned within the /messages 'data' list.
    It maps internal DB fields (from_msisdn) back to external API fields (from).
    """
    message_id: str
    # Map from_msisdn to 'from' and to_msisdn to 'to' for the response shape
    from_msisdn: str = Field(alias="from")
    to_msisdn: str = Field(alias="to")
    ts: str
    text: Optional[str] = None
    
    model_config = {
        # Allows Pydantic to map the DB object (Message) fields to the Pydantic model
        "populate_by_name": True,
        "from_attributes": True
    }

class MessagesResponse(BaseModel):
    """
    Schema for the complete response structure of GET /messages.
    """
    data: list[MessageOut]
    total: int # total rows matching filters, ignoring limit/offset
    limit: int
    offset: int
    
# --- Response Body for GET /stats ---
    
class SenderCount(BaseModel):
    """
    Schema for a single entry in the messages_per_sender list.
    """
    from_msisdn: str = Field(alias="from")
    count: int

    model_config = {
        "populate_by_name": True
    }

class StatsResponse(BaseModel):
    """
    Schema for the complete response structure of GET /stats.
    """
    total_messages: int
    senders_count: int
    messages_per_sender: list[SenderCount] # Top 10 senders, sorted by count desc
    first_message_ts: Optional[str] = None # null if no messages
    last_message_ts: Optional[str] = None # null if no messages