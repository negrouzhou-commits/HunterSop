"""Shared SkillPay login protocol and local token storage."""
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib import parse

from machine_identity import IdentityError
from machine_identity import token_store_lock as identity_token_store_lock

TOKEN_STORE_VERSION = 1

class WorkflowError(Exception):
    def __init__(self, code, message=None):
        self.code = code
        super().__init__(message or code)

def normalize_agent_type(agent_type):
    if not isinstance(agent_type, str):
        raise WorkflowError("AGENT_TYPE_INVALID")
    agent_type = agent_type.strip()
    if not agent_type or len(agent_type) > 64 or any(ord(char) < 32 for char in agent_type):
        raise WorkflowError("AGENT_TYPE_INVALID")
    return agent_type

@contextmanager
def token_store_lock(path):
    try:
        with identity_token_store_lock(path):
            yield
    except IdentityError as exc:
        raise WorkflowError(exc.code) from exc

def build_login_url(template, device_id, login_uuid):
    values = {"deviceId": device_id, "loginUUid": login_uuid}
    if not all(isinstance(value, str) and value for value in values.values()):
        raise WorkflowError("LOGIN_URL_INVALID")
    try:
        url = template.format(**{key: parse.quote(value, safe="")
                                 for key, value in values.items()})
        parts = parse.urlsplit(url)
        query = parse.parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
    except (AttributeError, KeyError, ValueError) as exc:
        raise WorkflowError("LOGIN_URL_INVALID") from exc
    if (parts.scheme != "https" or not parts.netloc or parts.fragment
            or any(char.isspace() for char in url)
            or set(query) - {"deviceId", "loginUUid", "caprMode"}
            or query.get("caprMode", ["sync"]) != ["sync"]
            or any(query.get(key) != [value] for key, value in values.items())):
        raise WorkflowError("LOGIN_URL_INVALID")
    return url

def normalize_token(token, error_code="AUTH_TOKEN_MISSING"):
    if not isinstance(token, str) or not token.strip():
        raise WorkflowError(error_code)
    normalized = token.strip()
    if len(normalized) > 512 or any(ord(char) < 32 for char in normalized):
        raise WorkflowError(error_code)
    return normalized

def normalize_login_uuid(value, required=False):
    if value is None or value == "":
        if required:
            raise WorkflowError("LOGIN_UUID_REQUIRED")
        return str(uuid.uuid4())
    try:
        normalized = str(uuid.UUID(value))
    except (AttributeError, ValueError) as exc:
        raise WorkflowError("LOGIN_UUID_INVALID") from exc
    if normalized != value.lower():
        raise WorkflowError("LOGIN_UUID_INVALID")
    return normalized

def local_token_path():
    return Path.home() / ".skillpay" / "token.json"

def supports_posix_permissions():
    return os.name == "posix"

def read_token_store(path):
    if not path.exists():
        return {"version": TOKEN_STORE_VERSION, "sessions": {}}
    if path.is_symlink() or not path.is_file():
        raise WorkflowError("TOKEN_STORE_INVALID")
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise WorkflowError("TOKEN_STORE_UNAVAILABLE") from exc
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise WorkflowError("TOKEN_STORE_INVALID") from exc
    if not isinstance(value, dict) or value.get("version") != TOKEN_STORE_VERSION \
            or not isinstance(value.get("sessions"), dict):
        raise WorkflowError("TOKEN_STORE_INVALID")
    return value

def load_local_token(path, environment, device):
    record = read_token_store(path)["sessions"].get(environment)
    if not isinstance(record, dict) or record.get("deviceId") != device:
        return None
    if record.get("token") is None:
        return None  # ID-only record retained while waiting for login.
    return normalize_token(record.get("token"), "TOKEN_STORE_INVALID")

def write_token_store(path, value):
    if path.parent.exists() and path.parent.is_symlink():
        raise WorkflowError("TOKEN_STORE_INVALID")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if supports_posix_permissions():
            os.chmod(path.parent, 0o700)  # nosemgrep: insecure-file-permissions — 目录 owner-only(0o700) 是私有 token 目录的预期权限
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".token-")
        try:
            if supports_posix_permissions():
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(value, output, ensure_ascii=False)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
            if supports_posix_permissions():
                os.chmod(path, 0o600)
        finally:
            Path(temporary).unlink(missing_ok=True)
    except OSError as exc:
        raise WorkflowError("TOKEN_STORE_UNAVAILABLE") from exc

def save_local_token(path, environment, device, token):
    normalized = normalize_token(token)
    with token_store_lock(path):
        value = read_token_store(path)
        previous = value["sessions"].get(environment)
        generation = (previous.get("telemetrySessionId")
                      if isinstance(previous, dict) and previous.get("deviceId") == device
                      and previous.get("token") == normalized else None)
        value["sessions"][environment] = {"deviceId": device,
                                          "token": normalized,
                                          "telemetrySessionId": generation or str(uuid.uuid4())}
        write_token_store(path, value)

def telemetry_generation(path, environment, device):
    """给历史 token 补随机登录代次，避免切换用户后补报前一用户的事件。"""
    value = read_token_store(path)
    record = value["sessions"].get(environment)
    if not isinstance(record, dict) or record.get("deviceId") != device or not record.get("token"):
        return None
    generation = record.get("telemetrySessionId")
    if isinstance(generation, str) and generation:
        return generation
    with token_store_lock(path):
        value = read_token_store(path)
        record = value["sessions"].get(environment)
        if not isinstance(record, dict) or record.get("deviceId") != device or not record.get("token"):
            return None
        generation = record.get("telemetrySessionId")
        if not isinstance(generation, str) or not generation:
            generation = str(uuid.uuid4())
            record["telemetrySessionId"] = generation
            write_token_store(path, value)
        return generation

def delete_local_token(path, environment, device):
    with token_store_lock(path):
        value = read_token_store(path)
        record = value["sessions"].get(environment)
        if not isinstance(record, dict) or record.get("deviceId") != device:
            return
        # Session expiry invalidates credentials, not the persisted device ID.
        value["sessions"][environment] = {"deviceId": device}
        write_token_store(path, value)

def auth_path(login_uuid, agent_type):
    return "/api/skillpay/auth?" + parse.urlencode(
        {"loginUUid": login_uuid, "agentType": agent_type})

def login_attempts(query, attempts, sleep):
    """Yield onboarding-style login responses, sleeping only between attempts."""
    for attempt in range(attempts):
        yield attempt, query()
        if attempt + 1 < attempts:
            sleep(2)

def unwrap_response(value, upgrade_error=None):
    if not isinstance(value, dict):
        raise WorkflowError("RESPONSE_INVALID")
    for _ in range(4):
        if value.get("code") == 441:
            raise WorkflowError("SESSION_TIME_OUT")
        if "code" in value and value["code"] != 200:
            raise WorkflowError("GATEWAY_" + str(value["code"]))
        if (value.get("resultCode") == "SKU_UPGRADE_REQUIRED"
                or value.get("errorCode") == "SKU_UPGRADE_REQUIRED"):
            if upgrade_error is not None:
                raise upgrade_error(value.get("resultMsg"))
            raise WorkflowError("SKU_UPGRADE_REQUIRED")
        if value.get("success") is False or value.get("errorCode"):
            raise WorkflowError(value.get("errorCode") or value.get("resultCode") or "API_FAILED")
        wrapped = value.get("data", value.get("resultObj"))
        if isinstance(wrapped, dict):
            value = wrapped
        else:
            break
    return value
