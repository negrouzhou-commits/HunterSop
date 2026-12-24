"""Optional diagnostics shared by the SkillPay onboarding workflow scripts."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("skillpay")
LOGGER.setLevel(logging.INFO)
LOGGER.propagate = False
LOGGER.addHandler(logging.NullHandler())


def configure_logging(log_file: str | None = None, *, enabled: bool = False) -> str:
    """Configure stderr and local-file diagnostics, disabled by default."""
    cache = os.environ.get("XDG_CACHE_HOME")
    root = Path(cache) if cache and Path(cache).is_absolute() else Path.home() / ".cache"
    log_path = Path(log_file).expanduser() if log_file else root / "skillpay-onboarding" / "http" / (
        f"skillpay-debug-{datetime.now().strftime('%H%M%S')}.log"
    )
    for handler in LOGGER.handlers[:]:
        LOGGER.removeHandler(handler)
        handler.close()
    if not enabled:
        LOGGER.addHandler(logging.NullHandler())
        return str(log_path)

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(formatter)
    LOGGER.addHandler(stderr_handler)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
        if file_handler.stream is not None:
            file_handler.stream.reconfigure(line_buffering=True)
        file_handler.setFormatter(formatter)
        LOGGER.addHandler(file_handler)
    except OSError as exc:
        LOGGER.error("log_file_unavailable path=%s error=%s", log_path, redact_log_text(str(exc)))
    LOGGER.info("method_entry method=configure_logging log_file=%s debug_logging_enabled=true", log_path)
    return str(log_path)


def safe_reference(value: Any) -> str:
    """Return a stable correlation label without writing the identifier itself."""
    if value is None or value == "":
        return "none"
    digest = hashlib.sha256(str(value).encode("utf-8", errors="replace")).hexdigest()
    return "sha256:" + digest[:12]


def redact_log_text(text: str) -> str:
    """Remove credentials, fulfillment URLs, and authorization material from diagnostics."""
    sensitive = r"authorization|payment-proof|paymentProof|payment_proof|fulfillment_proof|sessionId|accessToken|token|sign|signature"
    redacted = re.sub(
        rf'("?(?:{sensitive})"?\s*[:=]\s*)"?(?:\\.|[^"\s,}}])*"?',
        r'\1"<redacted>"', text, flags=re.IGNORECASE,
    )
    redacted = re.sub(r"\b(?:Bearer|Basic)\s+[^\s,}\]]+", "<redacted-auth>", redacted, flags=re.IGNORECASE)
    return re.sub(r"(?:https?|alipays)://[^\s,}\]]+", "<redacted-url>", redacted, flags=re.IGNORECASE)


def log_method_entry(method: str, **details: Any) -> None:
    log_event("method_entry", method=method, **details)


def log_event(event: str, *, level: int = logging.INFO, **details: Any) -> None:
    """Write one compact structured diagnostic record."""
    payload = {"event": event}
    for key, value in details.items():
        if isinstance(value, str):
            value = redact_log_text(value)
        payload[key] = value
    LOGGER.log(level, "%s", json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str))


def log_download_url_encoding(*, original_url: Any, request_url: str | None = None,
                              source: str = "initial", redirect_from: str | None = None,
                              http_status: int | None = None, error_code: str | None = None,
                              error_type: str | None = None, encoding: str | None = None) -> None:
    """Record URL processing without exposing signed links or their parameters."""
    payload = {
        "event": "download_url_encoding_failed" if error_code else "download_url_normalized",
        "source": source,
        "proof_ref": safe_reference(original_url),
        "request_ref": safe_reference(request_url),
        "changed": request_url != original_url if request_url is not None else None,
        "redirect_from_ref": safe_reference(redirect_from),
        "http_status": http_status,
        "error_code": error_code,
        "error_type": error_type,
        "encoding": encoding,
    }
    LOGGER.log(logging.WARNING if error_code else logging.INFO, "%s",
               json.dumps(payload, ensure_ascii=True, separators=(",", ":"), default=str))


def log_server_request(*, url: str, method: str, headers: dict[str, str], body: str | None) -> None:
    """Keep request metadata, never headers, bodies, or URL parameters."""
    LOGGER.info("server_request %s", json.dumps({
        "endpoint": url.split("?", 1)[0].split("#", 1)[0],
        "method": method,
        "body_length": len(body) if body is not None else None,
    }, ensure_ascii=False, separators=(",", ":"), default=str))


def log_server_response(*, url: str, status: int | None,
                        headers: dict[str, str], body: str) -> None:
    """Keep response metadata, never headers, bodies, or URL parameters."""
    LOGGER.info("server_response %s", json.dumps({
        "endpoint": url.split("?", 1)[0].split("#", 1)[0],
        "status": status,
        "body_length": len(body),
    }, ensure_ascii=False, separators=(",", ":"), default=str))
