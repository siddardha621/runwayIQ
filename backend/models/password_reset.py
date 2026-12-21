import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from backend.models.database import Base


class PasswordReset(Base):
    __tablename__ = "password_resets"

    email = Column(
        String(150),
        ForeignKey("user_auth.email", ondelete="CASCADE"),
        primary_key=True,
    )
    code_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
