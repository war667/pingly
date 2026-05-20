import logging
from dataclasses import dataclass
from typing import Optional

from .config import Config

log = logging.getLogger("pingly.twilio")


@dataclass
class SendResult:
    success: bool
    sid: Optional[str] = None
    error: Optional[str] = None
    dry_run: bool = False


def send_sms(
    cfg: Config,
    to_number: str,
    body: str,
    force_dry_run: bool = False,
) -> SendResult:
    """
    Send an SMS via Twilio, or do a dry-run.

    Dry-run when: force_dry_run=True OR ENABLE_LIVE_SENDS != 'true'.
    """
    dry_run = force_dry_run or not cfg.enable_live_sends

    if dry_run:
        log.info("[DRY-RUN] would send to %s: %r", to_number, body)
        return SendResult(success=True, sid=None, dry_run=True)

    if not (cfg.twilio_account_sid and cfg.twilio_auth_token and cfg.twilio_from_number):
        return SendResult(
            success=False,
            error="Twilio credentials are missing (TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM_NUMBER).",
        )

    try:
        from twilio.rest import Client
        from twilio.base.exceptions import TwilioRestException
    except ImportError as e:
        return SendResult(success=False, error=f"twilio package not installed: {e}")

    try:
        client = Client(cfg.twilio_account_sid, cfg.twilio_auth_token)
        msg = client.messages.create(
            body=body,
            from_=cfg.twilio_from_number,
            to=to_number,
        )
        log.info("Sent to %s (sid=%s)", to_number, msg.sid)
        return SendResult(success=True, sid=msg.sid)
    except TwilioRestException as e:
        log.error("Twilio error sending to %s: %s", to_number, e)
        return SendResult(success=False, error=f"Twilio error: {e.msg or str(e)}")
    except Exception as e:
        log.exception("Unexpected error sending to %s", to_number)
        return SendResult(success=False, error=f"Unexpected error: {e}")
