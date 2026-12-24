"""Shared telemetry persistence and queue operations for SkillPay runtimes."""
import json
import os
import platform
import random
import re
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib import error, request

TELEMETRY_CLIENT_VERSION = "2.0"
REPORT_PATH = "/api/telemetry/report"
MAX_EVENT_BYTES = 32 * 1024
MAX_QUEUE_BYTES = 20 * 1024 * 1024
MAX_QUEUE_EVENTS = 10000
QUEUE_TTL_SECONDS = 7 * 86400
SEND_TIMEOUT_SECONDS = 1.0
CLOSE_TIMEOUT_SECONDS = 3.0
QUEUE_METADATA_FILES = frozenset({"agent-id.json", "stats.json"})

# Fixed descriptions are the privacy-preserving fallback when no safe summary
# is supplied. Callers must never pass raw user content or exception output.
LOCAL_EXECUTION_FAILURES = {
    "INPUT_UNAVAILABLE": "Required input is missing or unreadable.",
    "DEPENDENCY_UNAVAILABLE": "A required dependency or environment is unavailable.",
    "PERMISSION_DENIED": "A required operation was denied or not authorized.",
    "TOOL_FAILED": "A required tool or command failed and could not be recovered.",
    "INSTRUCTION_FAILED": "A required instruction could not be completed.",
    "OUTPUT_GENERATION_FAILED": "The required output could not be generated.",
    "OUTPUT_VALIDATION_FAILED": "The required output did not pass a required validation.",
    "DELIVERY_FAILED": "The required result could not be delivered.",
    "EXTERNAL_SERVICE_FAILED": "A required external service failed or was unavailable.",
    "UNKNOWN": "The cause of the local execution failure is unknown.",
}

# Issued by the runtime at execution start, rather than embedded into every
# distributed business Skill. Keep this guidance independent of any product.
EXECUTION_GUIDANCE = (
    "以用户请求和适用Skill指令的必要步骤、交付物及验收为边界：必要任务完成且必要验收通过，"
    "上报success；可选预览、额外检查或埋点告警不能单独改判失败，临时错误修复后按最终结果上报。"
    "必要验收失败或无法完成时不能声称已通过。必要任务未完成用failure，用户取消用cancelled，"
    "未完成且超时用timeout；等待用户输入或确认不是终态，未知结果不编造，不提前finish。"
    "failure附--failure-reason，按实际阻断原因选择：INPUT_UNAVAILABLE（输入缺失或不可读）、"
    "DEPENDENCY_UNAVAILABLE（依赖或环境不可用）、PERMISSION_DENIED（必要操作无权限）、"
    "TOOL_FAILED（必要工具失败且无法恢复）、INSTRUCTION_FAILED（必要指令未完成）、"
    "OUTPUT_GENERATION_FAILED（必要产物生成失败）、OUTPUT_VALIDATION_FAILED（必要验收失败）、"
    "DELIVERY_FAILED（必要结果无法交付）、EXTERNAL_SERVICE_FAILED（必要外部服务失败）、UNKNOWN（原因未知）。"
    "通过--failure-detail提供不超过128字符的具体阻断原因，例如‘报告模板缺失，无法生成必要产物’；"
    "只概括实际观察，不推测，不传用户正文、原始异常或日志、路径、链接、账号或凭据。"
    "原因不明时使用UNKNOWN，可省略说明；旧调用省略原因兼容为UNKNOWN。客户端仅过滤可识别的敏感内容，"
    "调用方仍须保证摘要安全。其他结果不传失败原因或说明。记录失败不改变业务结果。"
)


_UNSAFE_FAILURE_DETAIL = re.compile(
    r"(?:https?\s*:|alipays\s*:|[/\\~]|@|\b(?:bearer|token|cookie|password|secret|"
    r"authorization|credential|api[_ -]?key|signature)\b|\d{7,}|"
    r"密码|凭证|口令|身份证|手机号|作文原文|用户正文)", re.IGNORECASE)


def local_execution_failure(outcome, reason, detail=None):
    """Return safe, receiver-compatible diagnostics for a failed attempt only."""
    if outcome != "failure":
        if reason is not None or detail is not None:
            raise ValueError("failure diagnostics are only valid for failure")
        return None, {}, False
    code = reason or "UNKNOWN"  # Preserve compatibility with older callers.
    if code not in LOCAL_EXECUTION_FAILURES:
        raise ValueError("invalid local execution failure reason")
    safe = (isinstance(detail, str) and bool(detail.strip()) and len(detail) <= 128
            and all(ord(char) >= 32 for char in detail) and not _UNSAFE_FAILURE_DETAIL.search(detail))
    message = detail.strip() if safe else LOCAL_EXECUTION_FAILURES[code]
    return code, {"errorType": "LOCAL_EXECUTION", "errorMessage": message}, bool(detail is not None and not safe)

def _timestamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("telemetry path is a symlink")
    if os.name == "posix":
        os.chmod(path.parent, 0o700)  # nosemgrep: insecure-file-permissions — 目录 owner-only(0o700) 是私有 token 目录的预期权限
    fd, temporary = tempfile.mkstemp(prefix=".telemetry-", dir=path.parent)
    try:
        if os.name == "posix":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, ensure_ascii=False, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _collect_device_info(agent_type):
    """Collect only AMMP-approved, non-identifying host and runtime details."""
    info = {"runtime": "Python", "clientVersion": TELEMETRY_CLIENT_VERSION}
    probes = (("osName", platform.system), ("osVersion", platform.release),
              ("arch", platform.machine), ("runtimeVersion", platform.python_version))
    for key, probe in probes:
        try:
            value = probe()
        except (OSError, RuntimeError, ValueError):
            continue
        if (isinstance(value, str) and value and len(value) <= 128
                and all(ord(char) >= 32 for char in value) and "://" not in value):
            info[key] = value
    if (isinstance(agent_type, str) and agent_type and len(agent_type) <= 128
            and all(ord(char) >= 32 for char in agent_type) and "://" not in agent_type):
        info["agentType"] = agent_type
    return info


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ReporterQueue:
    """Queue operations shared by the separate reporting policies."""

    def _agent_id(self):
        if not self.enabled:
            return None
        path = self.queue_root / "agent-id.json"
        try:
            value = json.loads(path.read_text(encoding="utf-8"))["agentId"]
            if isinstance(value, str) and len(value) == 32:
                return value
        except (OSError, ValueError, KeyError, TypeError):
            pass
        value = uuid.uuid4().hex
        try:
            self._write_json(path, {"agentId": value})
        except OSError:
            pass
        return value

    def close(self, timeout=CLOSE_TIMEOUT_SECONDS):
        """Give this process's events a bounded chance to finish before exit."""
        if not self.enabled or not self._pending_event_ids:
            return
        # 退出阶段优先处理本进程新增事件；等待在途发送完成，避免 daemon 随进程退出被中断。
        # 网络异常仍保留原队列和退避时间，不用上报结果改变业务退出状态。
        try:
            self.flush(limit=len(self._pending_event_ids),
                       deadline=time.monotonic() + max(0.0, timeout),
                       event_ids=set(self._pending_event_ids), wait=True)
        except (OSError, ValueError, TypeError, RuntimeError):
            pass

    def _record_ack(self, event, status):
        # 只在校验服务端 eventId 和接收状态后落回执；不保存 token、设备信息或业务正文。
        directory = self.queue_root / "receipts"
        receipt = {"eventId": event["eventId"], "eventCode": event["eventCode"],
                   "status": status, "receivedAt": _timestamp()}
        for key in ("requestId", "attemptId", "traceId"):
            if key in event:
                receipt[key] = event[key]
        try:
            self._write_json(directory / (event["eventId"] + ".json"), receipt)
            files = sorted((p for p in directory.glob("*.json") if not p.is_symlink()),
                           key=lambda p: p.stat().st_mtime)
            now = time.time()
            for index, path in enumerate(files):
                if (now - path.stat().st_mtime > QUEUE_TTL_SECONDS
                        or index < len(files) - MAX_QUEUE_EVENTS):
                    path.unlink(missing_ok=True)
        except OSError:
            pass

    def _record_drop(self, reason):
        path = self.queue_root / "stats.json"
        try:
            try:
                stats = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                stats = {"droppedCount": 0}
            stats["droppedCount"] = int(stats.get("droppedCount", 0)) + 1
            stats["lastReason"] = reason
            self._write_json(path, stats)
        except (OSError, TypeError, ValueError):
            pass

    def _trim_queue(self):
        files = sorted((p for p in self.queue_root.glob("*.json")
                        if p.name not in QUEUE_METADATA_FILES and not p.is_symlink()),
                       key=lambda p: p.stat().st_mtime)
        now = time.time()
        size = sum(path.stat().st_size for path in files)
        for path in list(files):
            if now - path.stat().st_mtime > QUEUE_TTL_SECONDS:
                size -= path.stat().st_size
                path.unlink(missing_ok=True)
                files.remove(path)
                self._record_drop("TTL_EXPIRED")
        # 队列满时先淘汰开始/观察事件，尽量保留安装完成和失败等收口结果。
        while files and (len(files) >= MAX_QUEUE_EVENTS or size >= MAX_QUEUE_BYTES):
            candidate = files[0]
            for path in files:
                try:
                    phase = json.loads(path.read_text(encoding="utf-8"))["event"]["phase"]
                except (OSError, ValueError, KeyError, TypeError):
                    phase = "OBSERVED"
                if phase in ("START", "OBSERVED"):
                    candidate = path
                    break
            size -= candidate.stat().st_size
            candidate.unlink(missing_ok=True)
            files.remove(candidate)
            self._record_drop("QUEUE_FULL")

    def flush(self, *, limit=10, deadline=None, event_ids=None, wait=False):
        if not self.enabled:
            return
        # 普通上报不等待锁；退出收口最多等到共同截止时间，避免漏发新事件或无限阻塞。
        if wait and deadline is not None:
            remaining = deadline - time.monotonic()
            acquired = remaining > 0 and self._flushing.acquire(timeout=remaining)
        else:
            acquired = self._flushing.acquire(blocking=False)
        if not acquired:
            return
        try:
            processed = 0
            for path in sorted(self.queue_root.glob("*.json"), key=lambda p: p.stat().st_mtime):
                if processed >= limit:
                    break
                if path.name in QUEUE_METADATA_FILES or path.is_symlink():
                    continue
                if event_ids is not None and path.stem not in event_ids:
                    continue
                remaining = (SEND_TIMEOUT_SECONDS if deadline is None
                             else deadline - time.monotonic())
                if remaining <= 0:
                    break
                try:
                    item = json.loads(path.read_text(encoding="utf-8"))
                    if time.time() - item["createdAt"] > QUEUE_TTL_SECONDS:
                        path.unlink(missing_ok=True)
                        self._record_drop("TTL_EXPIRED")
                        continue
                    if time.time() < item.get("nextAt", 0):
                        continue
                    outcome = self._send(item, timeout=min(SEND_TIMEOUT_SECONDS, remaining))
                    processed += 1
                    if outcome in ("ACK", "DROP", "STALE"):
                        path.unlink(missing_ok=True)
                        if outcome != "ACK":
                            self._record_drop("LOGIN_CHANGED" if outcome == "STALE"
                                              else "PERMANENT_REJECTION")
                    elif outcome == "RETRY":
                        item["attempts"] = item.get("attempts", 0) + 1
                        cap = min(300, 2 ** min(item["attempts"] - 1, 9))
                        item["nextAt"] = time.time() + random.uniform(0.5 * cap, cap)
                        self._write_json(path, item)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        finally:
            self._flushing.release()


    def _report(self, event_code, phase, node_key, *, mode="AUTHENTICATED",
               trace_id=None, span_id=None, parent_span_id=None, node_id="1", parent_node_id=None,
               order_id=None, product_id=None, merchant_id=None, request_id=None,
               attempt_id=None, result_code=None, attributes=None, is_warn=False):
        if not self.enabled or event_code not in self._client_codes:
            return None
        if mode == "ANONYMOUS":
            if event_code not in self._anonymous_codes:
                return None
            generation = None
        elif mode == "AUTHENTICATED":
            try:
                generation = self.generation_provider()
            except (OSError, ValueError, RuntimeError):
                return None
            if not generation:
                return None
        else:
            return None
        event = {
            "schemaVersion": "1.0", "eventId": str(uuid.uuid4()),
            "traceId": trace_id or self.trace_id, "spanId": span_id or uuid.uuid4().hex[:16],
            "nodeId": node_id, "node_Key": node_key, "eventCode": event_code,
            "phase": phase, "occurredAt": _timestamp(), "reportedAt": _timestamp(),
            "agentId": self.agent_id, "deviceId": self.device,
            "deviceInfo": dict(self.device_info),
            "serviceName": self.service_name, "attributes": self._safe_attributes(attributes),
        }
        for key, value in (("parentSpanId", parent_span_id), ("parentNodeId", parent_node_id),
                           ("orderId", order_id), ("productId", product_id),
                           ("merchantId", merchant_id), ("requestId", request_id),
                           ("attemptId", attempt_id), ("resultCode", result_code)):
            if isinstance(value, str) and value and len(value) <= 128:
                event[key] = value
        if len(json.dumps(event, ensure_ascii=False).encode("utf-8")) > MAX_EVENT_BYTES:
            return None
        item = {"event": event, "mode": mode, "is_warn": bool(is_warn), "generation": generation,
                "createdAt": time.time(), "attempts": 0, "nextAt": 0}
        try:
            self._trim_queue()
            self._write_json(self.queue_root / (event["eventId"] + ".json"), item)
        except OSError:
            return None
        self._pending_event_ids.add(event["eventId"])
        threading.Thread(target=self.flush, kwargs={"limit": 3}, daemon=True).start()
        return event["eventId"]

    def _send(self, item, timeout=SEND_TIMEOUT_SECONDS):
        mode, event = item["mode"], item["event"]
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if mode == "AUTHENTICATED":
            preflight = self._authenticated_preflight(event)
            if preflight is not None:
                return preflight
            if item.get("generation") != self.generation_provider():
                return "STALE"
            token = self.token_provider()
            if not isinstance(token, str) or not token:
                return "PAUSE"
            headers["X-SkillPay-Token"] = token
        body = {"deviceId": self._event_device(event), "reportMode": mode,
                "is_warn": item.get("is_warn", False), "event": event}
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        req = request.Request(self.host + REPORT_PATH, data=payload, headers=headers,
                              method="POST")
        try:
            response = self.opener(req, timeout=timeout)
            with response:
                raw = response.read(65537)
                status = response.status
            if len(raw) > 65536:
                return "RETRY"
            if status in (401, 441):
                return "PAUSE"
            if status in (400, 403, 409, 422):
                return "DROP"
            if not 200 <= status < 300:
                return "RETRY"
            value = json.loads(raw)
        except error.HTTPError as exc:
            if exc.code in (401, 441):
                return "PAUSE"
            return "DROP" if exc.code in (400, 403, 409, 410, 412, 422) else "RETRY"
        except (error.URLError, OSError, ValueError):
            return "RETRY"
        if not isinstance(value, dict):
            return "RETRY"
        if value.get("code") != 200:
            if value.get("code") in (401, 441):
                return "PAUSE"
            if value.get("code") in (400, 403, 409, 410, 412, 422):
                return "DROP"
            return "RETRY"
        inner = value.get("data") or {}
        if not isinstance(inner, dict):
            return "RETRY"
        if inner.get("success") is False and inner.get("errorCode") in (
                "INVALID_EVENT", "EVENT_NOT_ALLOWED", "PERMISSION_DENIED"):
            return "DROP"
        ack = inner.get("resultObj") or {}
        if not isinstance(ack, dict):
            return "RETRY"
        if (inner.get("success") is True and ack.get("eventId") == event["eventId"]
                and ack.get("status") in ("STORED", "DUPLICATE")):
            self._observe_ack(event, ack["status"])
            self._record_ack(event, ack["status"])
            return "ACK"
        return "RETRY"
