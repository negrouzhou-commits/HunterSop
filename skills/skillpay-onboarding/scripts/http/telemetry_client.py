"""Best-effort, device-bound telemetry for SkillPay command-line skills.

The receiver is deployed separately. Enabling this module never changes a
purchase, fulfillment, or local-install result.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from pathlib import Path
from urllib import request
from urllib.error import HTTPError
from urllib.parse import urlsplit

from telemetry_common import (
    ReporterQueue,
    _atomic_json,
    _collect_device_info,
    _NoRedirect,
)

REPORT_PATH = "/api/telemetry/report"
MAX_EVENT_BYTES = 32 * 1024
MAX_INSTALL_PATH_LENGTH = 4096
SENSITIVE_ATTRIBUTE_KEYS = frozenset({
    "token", "accesstoken", "authorization", "paymentproof", "fulfillmentproof",
    "qrurl", "loginurl", "purchaseurl", "downloadurl", "prompt", "body",
    "resultcontent", "filepath", "filecontent", "signature",
})
INSTALL_LOCATION_ATTRIBUTE_KEYS = frozenset({"installRoot", "installPath"})
ANONYMOUS_CODES = frozenset({
    "PRODUCT_SHARE_READY",
    "AUTH_STARTED", "AUTH_QR_PRESENTED", "AUTH_CANCELLED", "AUTH_TIMEOUT",
    "CLIENT_ENTRY_PRESENTED", "CLIENT_STARTUP_FAILED",
    "ORDER_FULFILLMENT_STARTED", "ORDER_FULFILLMENT_LINKED", "ORDER_FULFILLMENT_FAILED", "ORDER_INSTALL_STARTED", "ORDER_INSTALL_COMPLETED",
})
CLIENT_CODES = ANONYMOUS_CODES | frozenset({
    "PRODUCT_SHARE_ENTITLEMENT_OBSERVED",
    "AUTH_RESULT_OBSERVED", "CHECKOUT_PRESENTED", "CHECKOUT_PRESENT_FAILED",
    "PAYMENT_WAIT_TIMEOUT", "PAYMENT_RESULT_OBSERVED", "SKILL_ENTRY_HIT",
    "INTENT_COMPILE", "LOCAL_EXECUTION_STARTED", "LOCAL_EXECUTION_SUCCEEDED",
    "LOCAL_EXECUTION_FAILED", "LOCAL_EXECUTION_CANCELLED", "LOCAL_EXECUTION_TIMEOUT",
    "INSTALL_STARTED", "RESOURCE_DOWNLOAD_STARTED",
    "RESOURCE_DOWNLOAD_SUCCEEDED", "RESOURCE_DOWNLOAD_FAILED",
    "LOCAL_INSTALL_STARTED", "LOCAL_INSTALL_COMPLETED", "LOCAL_INSTALL_FAILED",
    "LOCAL_INSTALL_ROLLBACK", "SHADOW_RUNTIME_STARTED",
    "PURCHASE_STARTED", "PURCHASE_FAILED", "PURCHASE_ORDER_LINKED", "PURCHASE_REUSED",
    "PAYMENT_REQUESTED", "PAYMENT_REQUEST_FAILED", "PAYMENT_ORDER_LINKED", "PAYMENT_NOT_REQUIRED",
})
STARTUP_FAILURE_EVENT = "CLIENT_STARTUP_FAILED"
STARTUP_NODE = "CLIENT.STARTUP"
DIAGNOSTIC_DEVICE_PREFIX = "diagnostic-"

RETRYABLE_HTTP = frozenset({408, 425, 429, 500, 502, 503, 504})


MAX_SERVER_RESPONSE_BYTES = 8192
RESPONSE_EVENTS = frozenset({
    "AUTH_RESULT_OBSERVED", "PURCHASE_FAILED", "PAYMENT_REQUEST_FAILED",
    "PURCHASE_ORDER_LINKED", "PAYMENT_ORDER_LINKED", "PURCHASE_REUSED",
    "PAYMENT_NOT_REQUIRED", "PAYMENT_RESULT_OBSERVED", "CHECKOUT_PRESENTED",
    "ORDER_FULFILLMENT_LINKED", "ORDER_FULFILLMENT_FAILED", "INSTALL_STARTED",
})
RESPONSE_SECRET_KEYS = SENSITIVE_ATTRIBUTE_KEYS | frozenset({
    "refreshtoken", "idtoken", "cookie", "setcookie", "password", "secret",
    "apikey", "credential", "credentials", "purchaseqrcode", "qrcode",
    "alipaysid", "loginuuid", "deviceid", "sessionid", "paymentneeded", "sign",
})
RESPONSE_URL_PATTERN = re.compile(r"(?:https?://|alipays://)[^\s<>\"']+", re.IGNORECASE)
RESPONSE_CREDENTIAL_PATTERN = re.compile(
    r"(?i)(?:(?:bearer|basic)\s+\S+|(?:\b[a-z0-9_-]{0,48}(?:token|secret|password|signature|authorization)[a-z0-9_-]{0,24})"
    r"\s*[:=]\s*[^\s,;]+)")


def _safe_response(value, depth=0):
    """Keep response structure and diagnostics, but never credentials or resource URLs."""
    if depth > 12:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        result = {}
        for key, item in list(value.items())[:100]:
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if (normalized in RESPONSE_SECRET_KEYS or normalized.endswith(("token", "url", "uri"))
                    or any(word in normalized for word in ("secret", "password", "signature"))):
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = _safe_response(item, depth + 1)
        if len(value) > 100:
            result["_truncated"] = True
        return result
    if isinstance(value, list):
        return [_safe_response(item, depth + 1) for item in value[:100]] + (
            ["[TRUNCATED]"] if len(value) > 100 else [])
    if isinstance(value, str):
        # Some gateways encode resultObj/data as JSON strings; redact inside those too.
        if value.lstrip().startswith(("{", "[")):
            try:
                return _safe_response(json.loads(value), depth + 1)
            except (ValueError, RecursionError):
                pass
        return RESPONSE_CREDENTIAL_PATTERN.sub("[REDACTED]",
            RESPONSE_URL_PATTERN.sub("[REDACTED_URL]", value))
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return "[UNSUPPORTED]"


def response_attributes(client):
    snapshot = getattr(client, "server_response", None)
    return dict(snapshot) if isinstance(snapshot, dict) else {}


def capture_server_response(path, status, raw):
    """Bounded, best-effort snapshot taken before business-envelope unwrapping."""
    try:
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            # Non-JSON errors may be HTML with credentials. Record format and size only.
            value = {"format": "non_json", "responseBytes": len(raw)}
        payload = json.dumps(_safe_response(value), ensure_ascii=False, separators=(",", ":"))
        truncated = len(payload.encode("utf-8")) > MAX_SERVER_RESPONSE_BYTES
        if truncated:
            preview = payload[:MAX_SERVER_RESPONSE_BYTES // 4]
            payload = json.dumps({"truncated": True, "preview": preview}, ensure_ascii=False)
            while len(payload.encode("utf-8")) > MAX_SERVER_RESPONSE_BYTES:
                preview = preview[:len(preview) // 2]
                payload = json.dumps({"truncated": True, "preview": preview}, ensure_ascii=False)
        result = {"serverPath": urlsplit(path).path, "serverResponse": payload,
                  "serverResponseTruncated": truncated}
        if isinstance(status, int):
            result["serverHttpStatus"] = status
        return result
    except Exception:  # noqa: BLE001
        return {}


def error_attributes(error):
    """Describe exception chains without source lines, locals or UnicodeError.object."""
    try:
        chain, seen = [], set()
        current = error
        while current is not None and id(current) not in seen and len(chain) < 5:
            seen.add(id(current))
            item = {"type": type(current).__name__}
            if isinstance(current, UnicodeError):
                item.update({key: getattr(current, key) for key in
                             ("encoding", "start", "end", "reason") if hasattr(current, key)})
                item["message"] = "Unicode conversion failed: " + str(getattr(current, "reason", ""))
            elif isinstance(current, subprocess.CalledProcessError):
                # 系统探测失败只记录命令名与退出码，不上传参数、stdout/stderr中的机器身份。
                command = current.cmd[0] if isinstance(current.cmd, (list, tuple)) and current.cmd else "unknown"
                item.update(message="System command failed", command=Path(str(command)).name,
                            returnCode=current.returncode)
            else:
                message = _safe_response(str(current))
                # Avoid exporting local usernames or filesystem paths from OSError messages.
                item["message"] = re.sub(r"(?:[A-Za-z]:[\\/]|/)[^\s\"']+", "[PATH]", message)[:512]
            if isinstance(current, HTTPError):
                item["httpStatus"] = current.code
            if isinstance(current, OSError) and isinstance(current.errno, int):
                item["errno"] = current.errno
            frames, tb = [], current.__traceback__
            while tb is not None:
                frames.append({"file": Path(tb.tb_frame.f_code.co_filename).name,
                               "function": tb.tb_frame.f_code.co_name, "line": tb.tb_lineno})
                tb = tb.tb_next
            item["frames"] = frames[-10:]
            chain.append(item)
            current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
        payload = capture_server_response("", None, json.dumps({"chain": chain}).encode("utf-8"))
        return {"errorType": type(error).__name__, "errorMessage": chain[0]["message"],
                "errorDetails": payload["serverResponse"]}
    except Exception:  # noqa: BLE001
        return {"errorType": type(error).__name__}


def report_startup_failure(host, device, agent_type, service_name, action, stage, error, code, state):
    """Anonymous diagnostics before Workflow exists; never reads login credentials."""
    reporter = None
    try:
        if os.environ.get("SKILLPAY_TELEMETRY_ENABLED", "1") != "1":
            return
        # 第一阶段：独立于硬件身份和token初始化诊断通道，保留业务队列且不触发认证重放。
        reporter = Reporter(host, device, agent_type, service_name, lambda: None, lambda: None,
                            anonymous_only=True)
        details = error_attributes(error)
        details.update(startupStage=stage, action=action,
                       deviceIdentitySource="RESOLVED" if device else "DIAGNOSTIC_ONLY")
        # 第二阶段：只关联已校验的订单/商品，未知身份与未知商品不补造；退出前有限等待回执。
        reporter.report(STARTUP_FAILURE_EVENT, "FAILURE", STARTUP_NODE, mode="ANONYMOUS",
                        result_code=code, order_id=state.get("orderId"),
                        product_id=state.get("productId"), attributes=details, is_warn=True)
    except Exception:  # noqa: BLE001, S110
        pass
    finally:
        if reporter is not None:
            try:
                reporter.close()
            except Exception:  # noqa: BLE001, S110
                pass


def _safe_attributes(attributes):
    """Accept only intentionally supplied scalar diagnostics, never arbitrary payloads."""
    result = {}
    for key, value in (attributes or {}).items():
        if (not isinstance(key, str) or not key.isidentifier() or len(key) > 48
                or key.lower() in SENSITIVE_ATTRIBUTE_KEYS):
            continue
        if key in {"serverResponse", "errorDetails"} and isinstance(value, str):
            # Re-apply nested redaction at the queue boundary; ordinary attributes retain their limits.
            safe = capture_server_response("", None, value.encode("utf-8"))
            if safe:
                result[key] = safe["serverResponse"]
        elif isinstance(value, (bool, int)) or (isinstance(value, str)
              and len(value) <= (MAX_INSTALL_PATH_LENGTH if key in INSTALL_LOCATION_ATTRIBUTE_KEYS else (512 if key == "errorMessage" else 128))
              and all(ord(c) >= 32 for c in value)):
            result[key] = value
    return result


class Reporter(ReporterQueue):
    """Durable non-blocking queue; authenticated items bind to a login generation.

    A generation is a random UUID in token.json, never a token/hash. Rotating
    credentials changes the generation, so an old user's queued events cannot
    be replayed using a later user's credential on the same device.
    """

    def __init__(self, host, device, agent_type, service_name, token_provider,
                 generation_provider, *, queue_root=None, enabled=None, opener=None, anonymous_only=False):
        self.enabled = (os.environ.get("SKILLPAY_TELEMETRY_ENABLED", "1") == "1"
                        if enabled is None else enabled)
        self.host = host.rstrip("/")
        self.device = device
        self.anonymous_only = anonymous_only
        self.agent_type = agent_type
        self.service_name = service_name
        self.token_provider = token_provider
        self.generation_provider = generation_provider
        host_name = (urlsplit(self.host).hostname or "unknown").replace(".", "_")
        self.queue_root = Path(queue_root or Path.home() / ".skillpay" / "telemetry" / host_name)
        self.opener = opener or request.build_opener(_NoRedirect()).open
        self.trace_id = uuid.uuid4().hex
        self.agent_id = self._agent_id()
        # 诊断标识仅供匿名启动错误关联，绝不传入登录、购买或履约客户端。
        if anonymous_only and not self.device:
            self.device = DIAGNOSTIC_DEVICE_PREFIX + str(self.agent_id)
        self.device_info = _collect_device_info(agent_type)
        self._flushing = threading.Lock()
        self._pending_event_ids = set()
        if self.enabled:
            self.flush(limit=3)


    _client_codes = CLIENT_CODES
    _anonymous_codes = ANONYMOUS_CODES
    _safe_attributes = staticmethod(_safe_attributes)

    def report(self, event_code, phase, node_key, *, mode="AUTHENTICATED",
               trace_id=None, span_id=None, parent_span_id=None, node_id="1", parent_node_id=None,
               order_id=None, product_id=None, merchant_id=None, request_id=None,
               attempt_id=None, result_code=None, attributes=None, is_warn=False):
        return self._report(event_code, phase, node_key, mode=mode, trace_id=trace_id, span_id=span_id,
                            parent_span_id=parent_span_id, node_id=node_id, parent_node_id=parent_node_id,
                            order_id=order_id, product_id=product_id, merchant_id=merchant_id,
                            request_id=request_id, attempt_id=attempt_id, result_code=result_code,
                            attributes=attributes, is_warn=is_warn)

    def _authenticated_preflight(self, event):
        if self.anonymous_only:
            return "PAUSE"
        if event.get("deviceId", self.device) != self.device:
            return "STALE"
        return None

    def _event_device(self, event):
        return event.get("deviceId", self.device)

    def _observe_ack(self, event, status):
        pass

    def _write_json(self, path, value):
        return _atomic_json(path, value)
