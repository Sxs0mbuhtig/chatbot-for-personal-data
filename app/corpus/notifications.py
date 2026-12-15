import logging
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("km_lexicon.notifications")

SMTP_HOST = "mail.donemedia.biz"
SMTP_PORT = 465  # Standard SSL port (or 587 for STARTTLS)
SMTP_USER = "daemon@donemedia.biz"  # Update with your operational sender address
SMTP_PASSWORD = "your_secure_smtp_password"  # Update with your actual credentials
ALERT_RECIPIENT = "admin@donemedia.biz"


def send_dead_letter_email(subject: str, body: str):
    """Dispatches an SSL/TLS encrypted email alert via mail.donemedia.biz."""
    msg = EmailMessage()
    msg.set_content(body)
    msg["Subject"] = f"[km_lexicon Dead-Letter Alert] {subject}"
    msg["From"] = SMTP_USER
    msg["To"] = ALERT_RECIPIENT

    try:
        # Using SMTP_SSL for port 465
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) as server:
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
        logger.info(
            f"[Alert] Dead-letter email successfully dispatched via {SMTP_HOST}"
        )
    except (smtplib.SMTPException, OSError) as e:
        logger.error(f"[Alert] Failed to dispatch email alert via {SMTP_HOST}: {e}")
