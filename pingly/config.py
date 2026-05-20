import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


@dataclass(frozen=True)
class Config:
    twilio_account_sid: str
    twilio_auth_token: str
    twilio_from_number: str
    enable_live_sends: bool
    db_path: str
    flask_host: str
    flask_port: int
    auth_username: str
    auth_password_hash: str


def load_config() -> Config:
    return Config(
        twilio_account_sid=os.environ.get("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=os.environ.get("TWILIO_AUTH_TOKEN", ""),
        twilio_from_number=os.environ.get("TWILIO_FROM_NUMBER", ""),
        enable_live_sends=os.environ.get("ENABLE_LIVE_SENDS", "").lower() == "true",
        db_path=os.environ.get("PINGLY_DB", "pingly.db"),
        flask_host=os.environ.get("FLASK_HOST", "0.0.0.0"),
        flask_port=int(os.environ.get("FLASK_PORT", "5000")),
        auth_username=os.environ.get("PINGLY_USERNAME", "admin"),
        auth_password_hash=os.environ.get("PINGLY_PASSWORD_HASH", ""),
    )
