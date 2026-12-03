"""Logging with automatic masking of private data (phone numbers, e-mails, secrets)."""
import logging
import re
from collections import deque
from logging.handlers import RotatingFileHandler

from . import paths

_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-]{8,}\d)(?!\w)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SECRET_URL = re.compile(r"(secret|key|token|password)=[^&\s]+", re.I)


def redact(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _SECRET_URL.sub(r"\1=[hidden]", text)
    return _PHONE.sub("[phone]", text)


class _RedactFilter(logging.Filter):
    def filter(self, record):
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


class _RingHandler(logging.Handler):
    def __init__(self, maxlen=2000):
        super().__init__()
        self.buffer = deque(maxlen=maxlen)

    def emit(self, record):
        self.buffer.append((record.created, record.levelname, record.getMessage()))


_ring = _RingHandler()
_configured = False


def setup() -> logging.Logger:
    global _configured
    log = logging.getLogger("leadfinder")
    if _configured:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    try:
        fh = RotatingFileHandler(paths.logs_dir() / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError:
        pass
    log.addHandler(_ring)
    log.addFilter(_RedactFilter())
    _configured = True
    return log


def get() -> logging.Logger:
    return setup()


def recent(n=500):
    return list(_ring.buffer)[-n:]
