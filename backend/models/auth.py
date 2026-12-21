import datetime
import hashlib
import hmac
import secrets
from sqlalchemy import Column, String, DateTime, ForeignKey
from backend.models.database import Base

PASSWORD_HASH_ITERATIONS = 600_000

def hash_password(password: str) -> str:
    """Hashes a password with a unique salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    derived_key = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_HASH_ITERATIONS
    )
    return (
        f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}"
        f"${salt.hex()}${derived_key.hex()}"
    )


def verify_password_hash(password: str, stored_hash: str) -> bool:
    """Verifies current PBKDF2 hashes and legacy SHA-256 hashes."""
    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            algorithm, iterations, salt_hex, digest_hex = stored_hash.split("$", 3)
            if algorithm != "pbkdf2_sha256" or int(iterations) < 100_000:
                return False
            derived_key = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                bytes.fromhex(salt_hex),
                int(iterations),
            )
            return hmac.compare_digest(derived_key.hex(), digest_hex)
        except (ValueError, TypeError):
            return False

    legacy_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    return hmac.compare_digest(stored_hash, legacy_hash)


class UserAuth(Base):
    __tablename__ = "user_auth"

    email = Column(String(150), primary_key=True, index=True)
    merchant_id = Column(String(50), ForeignKey("merchants.merchant_id"), nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(50), default="Merchant Administrator")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    def verify_password(self, password: str) -> bool:
        return verify_password_hash(password, self.password_hash)

    def needs_password_rehash(self) -> bool:
        try:
            algorithm, iterations, salt_hex, digest_hex = self.password_hash.split("$", 3)
            return (
                algorithm != "pbkdf2_sha256"
                or int(iterations) < PASSWORD_HASH_ITERATIONS
                or len(bytes.fromhex(salt_hex)) != 16
                or len(bytes.fromhex(digest_hex)) != 32
            )
        except (ValueError, TypeError):
            return True
