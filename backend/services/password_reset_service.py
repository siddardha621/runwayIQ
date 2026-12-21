import hashlib
import hmac
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.models.auth import UserAuth, hash_password
from backend.models.password_reset import PasswordReset

RESET_RESPONSE = "If an account exists for that email, a verification code has been sent."
RESET_CODE_LIFETIME = timedelta(minutes=15)
MAX_RESET_ATTEMPTS = 5


class PasswordResetConfigurationError(Exception):
    pass


class PasswordResetDeliveryError(Exception):
    pass


class InvalidPasswordResetError(Exception):
    pass


def _validate_recovery_configuration() -> None:
    if (
        len(settings.PASSWORD_RESET_SECRET) < 32
        or not settings.SMTP_HOST
        or not settings.SMTP_USERNAME
        or not settings.SMTP_PASSWORD
        or not settings.SMTP_FROM_EMAIL
        or not 1 <= settings.SMTP_PORT <= 65535
    ):
        raise PasswordResetConfigurationError(
            "Password recovery is not configured. Set the SMTP and PASSWORD_RESET_SECRET environment variables."
        )


def _hash_reset_code(email: str, code: str) -> str:
    return hmac.new(
        settings.PASSWORD_RESET_SECRET.encode("utf-8"),
        f"{email}:{code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def send_password_reset_email(email: str, code: str) -> None:
    message = EmailMessage()
    message["Subject"] = "Your RunwayIQ password reset code"
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = email
    message.set_content(
        f"Your RunwayIQ password reset code is {code}.\n\n"
        "It expires in 15 minutes and can be used once. "
        "If you did not request this, you can ignore this email."
    )

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise PasswordResetDeliveryError(
            "Could not send the password recovery email. Try again later."
        ) from exc


def request_password_reset(db: Session, email: str) -> str:
    _validate_recovery_configuration()
    normalized_email = email.strip().lower()
    if "@" not in normalized_email:
        normalized_email = f"{normalized_email}@gmail.com"

    auth_entry = db.query(UserAuth).filter(UserAuth.email == normalized_email).first()
    if not auth_entry:
        return RESET_RESPONSE

    now = datetime.utcnow()
    reset_record = (
        db.query(PasswordReset)
        .filter(PasswordReset.email == normalized_email)
        .first()
    )
    if reset_record and reset_record.created_at > now - RESET_CODE_LIFETIME:
        return RESET_RESPONSE

    code = f"{secrets.randbelow(100_000_000):08d}"
    if reset_record is None:
        reset_record = PasswordReset(email=normalized_email)
    reset_record.code_hash = _hash_reset_code(normalized_email, code)
    reset_record.created_at = now
    reset_record.expires_at = now + RESET_CODE_LIFETIME
    reset_record.attempts = 0
    db.add(reset_record)
    db.commit()

    try:
        send_password_reset_email(normalized_email, code)
    except PasswordResetDeliveryError:
        db.delete(reset_record)
        db.commit()
        raise

    return RESET_RESPONSE


def complete_password_reset(
    db: Session, email: str, code: str, new_password: str
) -> None:
    normalized_email = email.strip().lower()
    if "@" not in normalized_email:
        normalized_email = f"{normalized_email}@gmail.com"

    auth_entry = db.query(UserAuth).filter(UserAuth.email == normalized_email).first()
    reset_record = (
        db.query(PasswordReset)
        .filter(PasswordReset.email == normalized_email)
        .first()
    )
    if not auth_entry or not reset_record:
        raise InvalidPasswordResetError("Invalid or expired reset code.")

    now = datetime.utcnow()
    if reset_record.expires_at <= now or reset_record.attempts >= MAX_RESET_ATTEMPTS:
        db.delete(reset_record)
        db.commit()
        raise InvalidPasswordResetError("Invalid or expired reset code.")

    submitted_hash = _hash_reset_code(normalized_email, code)
    if not hmac.compare_digest(reset_record.code_hash, submitted_hash):
        reset_record.attempts += 1
        db.commit()
        raise InvalidPasswordResetError("Invalid or expired reset code.")

    auth_entry.password_hash = hash_password(new_password)
    db.delete(reset_record)
    db.commit()
