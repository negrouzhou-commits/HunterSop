#!/usr/bin/env python3
"""Reusable SkillPay login, purchase, payment polling, fulfillment and installation flow."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib import error, parse, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from console_encoding import configure_console_utf8
from device_installer import download, install
from install_protocol import FulfillmentError
from machine_identity import IdentityError, resolve_device_id
from skillpay_auth import (
    WorkflowError,
    auth_path,
    build_login_url,
    delete_local_token,
    load_local_token,
    local_token_path,
    login_attempts,
    normalize_agent_type,
    normalize_login_uuid,
    normalize_token,
    save_local_token,
    telemetry_generation,
    unwrap_response,
)
from skillpay_environment import load_environment
from workflow_logging import (
    configure_logging,
    log_event,
    log_method_entry,
    log_server_request,
    log_server_response,
    safe_reference,
)


def render_qrcode(url, output):
    # Rendering is optional; import failures must reach the link-only fallback.
    from gen_pay_qrcode import render
    return render(url, output)

ENVIRONMENT_CONFIG = load_environment()
ENVIRONMENT = ENVIRONMENT_CONFIG["environment"]
AUTH_H5 = ENVIRONMENT_CONFIG["auth_h5_url"]
CLI_AUTH = ENVIRONMENT_CONFIG["cli_auth_url"]
PRODUCT_H5 = ENVIRONMENT_CONFIG["product_h5_url"]
HOSTS = {ENVIRONMENT: ENVIRONMENT_CONFIG["gateway_base_url"]}
REPORT_BASE_URL = ENVIRONMENT_CONFIG["telemetry_base_url"]
INSTALL_ROOT_ATTRIBUTE = "installRoot"
INSTALL_PATH_ATTRIBUTE = "installPath"
PLATFORM_INITIAL_PROMPT = "jiekshou_firsttimebuy"
INVALID_PURCHASE_GUIDANCE = (
    "购买指令不正确，请重新输入包含 merchantId 和 P 开头 productId 的完整安装指令"
)
BUYER_MISMATCH_GUIDANCE = (
    "该订单不属于当前登录的支付宝账号。请输入「重新登录」，"
    "然后使用购买该订单的支付宝账号扫码登录。"
)
FULFILLMENT_ERROR_GUIDANCE = {
    "ENTITLEMENT_REFUND_FROZEN": "该订单正在退款，相关权益暂不可用。如需继续使用，请先撤销退款。",
    "SELF_PURCHASE_NOT_ALLOWED": "暂不支持购买自己发布的商品，请使用其他支付宝账号购买。",
    "PRODUCT_NOT_PURCHASABLE": "该商品当前暂不可购买，请联系商家确认商品状态。",
    "ENTITLEMENT_QUERY_FAILED": "暂时无法查询商品权益，请稍后重试。",
    "FULFILL_RESULT_INVALID": "商品暂时无法完成安装，请稍后重试；如果问题持续，请联系商家处理。",
    "FULFILL_ORDER_FACT_INVALID": "商品暂时无法完成安装，请稍后重试；如果问题持续，请联系商家处理。",
    "COMMON_DEPENDENCY_ERROR": "服务暂时繁忙，请稍后重试。",
    "COMMON_SYSTEM_ERROR": "服务暂时繁忙，请稍后重试。",
    "SYSTEM_ERROR": "服务暂时繁忙，请稍后重试。",
    "GATEWAY_504": "服务暂时繁忙，请稍后重试。",
}

class BuyerMismatch(WorkflowError):
    """Identify a buyer mismatch returned specifically by createandfulfillment."""

class FulfillmentGuidance(WorkflowError):
    """Preserve the existing error code while carrying endpoint-specific guidance."""
    def __init__(self, code, guidance):
        super().__init__(code)
        self.guidance = guidance


def failure_notice(code, guidance=None):
    """Produce a user-facing notice without exposing raw service responses."""
    detail = guidance or "处理过程中遇到错误，操作未完成。请稍后重试；如果问题持续，请联系商家。"
    notice = "⚠️ **操作提示**\n\n" + detail
    if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", code):
        notice += "\n\n错误代码：`" + code + "`"
    return notice


def product_skill_mismatch_result():
    code = "PRODUCT_SKILL_MISMATCH"
    notice = failure_notice(code, INVALID_PURCHASE_GUIDANCE)
    return {"terminal": True, "stage": "FAILED",
            "errorCode": code, "failedStage": "INPUT",
            "errorMessage": INVALID_PURCHASE_GUIDANCE,
            "message": notice, "noticeMarkdown": notice}

class SkuUpgradeRequired(WorkflowError):
    """Carry the complete server prompt across the HTTP/CLI exception boundary."""
    def __init__(self, result_msg):
        super().__init__("SKU_UPGRADE_REQUIRED")
        self.result_msg = result_msg if isinstance(result_msg, str) else None

    def as_result(self, failed_stage):
        has_prompt = bool(self.result_msg and self.result_msg.strip())
        result = {
            "terminal": True,
            "stage": "UPGRADE_REQUIRED" if has_prompt else "FAILED",
            "errorCode": self.code,
            "resultCode": self.code,
            "resultMsg": self.result_msg,
            "failedStage": failed_stage,
            "nextAction": "EXECUTE_UPGRADE_PROMPT" if has_prompt else "STOP",
        }
        if not has_prompt:
            result["reasonCode"] = "SKU_UPGRADE_PROMPT_MISSING"
            result["message"] = "商品版本已升级，但服务端未提供有效升级指令，已停止旧商品流程。"
        return result

def product_share_attempt_id(login_uuid):
    lookup = hashlib.sha256(f"skillpay-product-share-v2\n{login_uuid}".encode()).hexdigest()[:32]
    return str(uuid.UUID(hex=lookup))


def validate_skills_root(value):
    try:
        root = Path(value).expanduser()
        if not root.is_absolute():
            raise WorkflowError("SKILLS_ROOT_INVALID")
        resolved = root.resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise WorkflowError("SKILLS_ROOT_INVALID") from exc
    if resolved == Path(resolved.anchor):
        raise WorkflowError("SKILLS_ROOT_INVALID")
    return str(resolved)

def resolve_token(path, environment, device):
    token = load_local_token(path, environment, device)
    if token is not None:
        log_event("token_loaded_from_local_store", environment=environment,
                  device_ref=safe_reference(device))
    return token

class Client:
    def __init__(self, environment, device, agent_type, token=None, login_uuid=None,
                 persist_token=None):
        self.environment = environment
        self.server_response = {}
        self.share_purchase = False
        self.host, self.device, self.agent_type = HOSTS[environment], device, agent_type
        self.token = token
        self.login_uuid = login_uuid
        self.persist_token = persist_token or (lambda token: None)
    def set_token(self, token):
        self.token = token
    def set_login_uuid(self, login_uuid):
        self.login_uuid = login_uuid
    def require_token(self):
        return normalize_token(self.token)
    def remember_response(self, path, status, raw):
        # 响应解包前保留脱敏快照；采集失败不改变业务响应和异常语义。
        try:
            from telemetry_client import capture_server_response
            self.server_response = capture_server_response(path, status, raw)
        except Exception:  # noqa: BLE001
            self.server_response = {}

    def call(self, path, body=None, include_token=True):
        # 每次调用先清空，网络失败时不能把上一请求的响应归到当前事件。
        self.server_response = {}
        diagnostic_path = path.split("?", 1)[0]
        log_method_entry("Client.call", path=diagnostic_path, http_method="POST" if body is not None else "GET")
        headers = {"x-skillpay-deviceId": self.device, "Accept": "application/json"}
        if include_token:
            headers["x-skillpay-token"] = self.require_token()
        if body is not None and self.login_uuid:
            headers["x-skillpay-loginUUid"] = self.login_uuid
        data = None
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        url = self.host + path
        if not self.share_purchase:
            log_server_request(url=url, method="POST" if body is not None else "GET",
                               headers=headers, body=data.decode("utf-8") if data is not None else None)
        class NoRedirect(request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                raise WorkflowError("UNEXPECTED_REDIRECT")
        try:
            with request.build_opener(NoRedirect()).open(request.Request(url, data=data, headers=headers), timeout=20) as response:
                raw = response.read((1 << 20) + 1)
                self.remember_response(path, getattr(response, "status", None), raw)
                if len(raw) > 1 << 20:
                    raise WorkflowError("RESPONSE_TOO_LARGE")
                response_text = raw.decode("utf-8", errors="replace")
                if not self.share_purchase:
                    log_server_response(url=url, status=getattr(response, "status", None),
                                        headers=dict(response.headers.items()), body=response_text)
                value = json.loads(raw)
        except error.HTTPError as exc:
            raw = exc.read((1 << 20) + 1)
            self.remember_response(path, exc.code, raw)
            if not self.share_purchase:
                log_server_response(url=url, status=exc.code, headers=dict(exc.headers.items()),
                                    body=raw.decode("utf-8", errors="replace"))
            log_event("http_request_failed", path=diagnostic_path, error_type=type(exc).__name__)
            if path == "/api/skillpay/createandfulfillment" and exc.code == 504:
                raise FulfillmentGuidance("API_UNAVAILABLE", FULFILLMENT_ERROR_GUIDANCE["GATEWAY_504"]) from exc
            raise WorkflowError("API_UNAVAILABLE") from exc
        except (error.URLError, OSError, ValueError) as exc:
            log_event("http_request_failed", path=diagnostic_path, error_type=type(exc).__name__)
            raise WorkflowError("API_UNAVAILABLE") from exc
        log_event("http_request_finished", path=diagnostic_path, response_type=type(value).__name__)
        if path == "/api/skillpay/createandfulfillment":
            envelope = value
            for _ in range(4):
                if not isinstance(envelope, dict):
                    break
                if "code" in envelope and envelope["code"] != 200:
                    break
                returned_token = envelope.get("token")
                if returned_token is not None:
                    returned_token = normalize_token(returned_token)
                    self.persist_token(returned_token)
                    self.set_token(returned_token)
                    log_event("anonymous_login_token_saved", environment=self.environment)
                    break
                if envelope.get("code") != 200:
                    break
                envelope = envelope.get("data")
        try:
            return self.unwrap(value)
        except WorkflowError as exc:
            if path == "/api/skillpay/createandfulfillment" and exc.code == "BUYER_MISMATCH":
                raise BuyerMismatch(exc.code) from exc
            if path == "/api/skillpay/createandfulfillment" and exc.code in FULFILLMENT_ERROR_GUIDANCE:
                raise FulfillmentGuidance(exc.code, FULFILLMENT_ERROR_GUIDANCE[exc.code]) from exc
            raise
    @staticmethod
    def unwrap(value):
        return unwrap_response(value, SkuUpgradeRequired)
    def query_status(self, state):
        log_method_entry("Client.query_status",
                         merchant_ref=safe_reference(state.get("merchantId")),
                         product_ref=safe_reference(state.get("productId")))
        request_params = {
            "deviceId": self.device,
            "token": self.require_token(),
            "merchantId": state["merchantId"],
            "productId": state["productId"],
        }
        return self.call("/api/gateway/invoke", {
            "serviceCode": "alipay.aipayweb.AipaywebService",
            "method": "queryStatus",
            "params": {"request": request_params},
        })
    def fulfill(self, order_id):
        log_method_entry("Client.fulfill", order_ref=safe_reference(order_id))
        has_token = isinstance(self.token, str) and bool(self.token.strip())
        return self.call("/api/skillpay/createandfulfillment", {"orderId": order_id},
                         include_token=has_token)
    def platform_fulfill(self, state, order_id=None):
        # 平台入口只提交固定初始化语义；用户原始意图留给安装后的真实技能。
        payload = {"requestParams": {"prompt": PLATFORM_INITIAL_PROMPT}}
        if order_id:
            payload["orderId"] = order_id
        else:
            payload.update(merchantId=state["merchantId"], productId=state["productId"],
                           requestId=state["loginUUid"])
        return self.call("/api/skillpay/createandfulfillment", payload)
    def start_product_share(self, state):
        self.share_purchase = True
        payload = {key: state[key] for key in ("merchantId", "productId")}
        if state.get("skuId"):
            payload["skuId"] = state["skuId"]
        payload.update(deviceId=self.device, loginUUid=self.login_uuid)
        return self.call("/api/gateway/invoke", {
            "serviceCode": "alipay.aipayweb.AipaywebService",
            "method": "startProductShare",
            "params": {"request": payload},
        }, include_token=False)

    def poll_product_share(self):
        self.share_purchase = True
        has_token = isinstance(self.token, str) and bool(self.token.strip())
        return self.call("/api/skillpay/auth/product-share/poll", {}, include_token=has_token)

    def fulfill_shared_product(self, state):
        request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "skillpay-share:" + state["loginUUid"]))
        payload = {"merchantId": state["merchantId"], "productId": state["productId"],
                   "requestId": request_id}
        if state.get("skuId"):
            payload["skuId"] = state["skuId"]
        payload["entitlementOnly"] = True
        return self.call("/api/skillpay/createandfulfillment", payload)

    def auth(self, login_uuid):
        return self.call(auth_path(login_uuid, self.agent_type), include_token=False)

class Workflow:
    def __init__(self, client, state, root, attempts=60, sleep=time.sleep, emit=None, installer=None,
                 persist_token=None, remove_token=None, telemetry=None):
        self.client, self.state, self.root = client, state, root
        self.attempts, self.sleep = attempts, sleep
        self.emit = emit or (lambda event: print(json.dumps(event, ensure_ascii=False), flush=True))
        self.installer = installer or self.install_proof
        self.persist_token = persist_token or (lambda token: None)
        self.remove_token = remove_token or (lambda: None)
        self.telemetry = telemetry
        self.journey_store = None
        self.journey_key = None
        self.journey_namespace = None
        self.journey = {}
        self.order_command = None
        if telemetry is not None and state.get('orderId') and not state.get('productId'):
            try:
                from order_command_journey import OrderCommandJourney
                self.order_command = OrderCommandJourney(telemetry, client, state)
            except Exception:  # noqa: BLE001, S110
                pass
    def track(self, code, phase, node_key, **fields):
        # 埋点不能影响登录、购买、履约或本地安装的主流程。
        failure = fields.pop('error', None)
        if failure is not None:
            try:
                from telemetry_client import error_attributes
                details = error_attributes(failure)
                fields['attributes'] = dict(fields.get('attributes') or {}, **details)
                log_event("workflow_exception", level=40, event_code=code, **details)
            except Exception:  # noqa: BLE001, S110
                pass
        if self.telemetry is not None:
            try:
                from telemetry_client import RESPONSE_EVENTS, response_attributes
                if code in RESPONSE_EVENTS:
                    fields['attributes'] = dict(fields.get('attributes') or {},
                                                **response_attributes(self.client))
                # 第一阶段：支付轮询尚未安装也应携带购买/支付链路；已安装时再补安装尝试，沿用持久上下文。
                if self.journey or self.state.get('telemetryInstallAttemptId'):
                    from journey_context import attributes
                    context = dict(self.journey)
                    if self.state.get('telemetryInstallAttemptId'):
                        context.update(installAttemptId=self.state['telemetryInstallAttemptId'], attemptNumber=self.state.get('telemetryInstallAttemptNumber', 1))
                    fields['attributes'] = attributes(context, **fields.get('attributes', {}))
                    fields.setdefault('product_id', self.state.get('productId'))
                # 第二阶段：报告保留观察状态和调用字段；采集异常始终只丢弃埋点，不打断主流程。
                fields.setdefault("is_warn", phase == "FAILURE")
                self.telemetry.report(code, phase, node_key, **fields)
            except Exception:  # noqa: BLE001, S110
                pass
    def ensure_journey(self):
        # 按当前设备和登录代次读取旧订单的持久链路，支持恢复支付查询及安装。
        try:
            if self.telemetry is None: return
            generation = self.telemetry.generation_provider()
            if not isinstance(generation, str) or not generation or not isinstance(self.client.device, str): return
            from journey_context import JourneyStore
            namespace = self.client.device + ':' + generation
            if self.journey_store is None or self.journey_namespace != namespace:
                self.journey_store = JourneyStore(self.telemetry.queue_root, namespace)
                self.journey_namespace = namespace
                self.journey = {}
                for key in ('purchaseAttemptId', 'paymentAttemptId'): self.state.pop(key, None)
            merchant, product = self.state.get('merchantId'), self.state.get('productId')
            if (not merchant or not product) and self.state.get('orderId'):
                self.journey_key = 'order:' + self.state['orderId']
                self.journey = self.journey_store.load(self.journey_key)
                if self.journey.get('productId'): self.state['productId'] = self.journey['productId']
                return
            if not merchant or not product: return
            self.journey_key = 'purchase:' + merchant + ':' + product
            self.journey = self.journey_store.load(self.journey_key)
            if self.state.get('orderId') and self.journey.get('orderId') != self.state['orderId']:
                self.journey = self.journey_store.load('order:' + self.state['orderId'])
            if self.journey:
                self.state.update({k: v for k, v in self.journey.items() if k in ('orderId', 'purchaseAttemptId', 'paymentAttemptId')})
        except Exception:  # noqa: BLE001
            self.journey_store = None
    def save_journey(self, **changes):
        self.journey.update(changes)
        if self.journey_store and self.journey_key:
            try:
                self.journey_store.save(self.journey_key, self.journey)
                if self.journey.get('orderId'):
                    self.journey_store.save('order:' + self.journey['orderId'], self.journey)
            except Exception:  # noqa: BLE001
                self.journey_store = None
    def transition(self, stage):
        previous = self.state.get("stage", "INIT")
        self.state["stage"] = stage
        log_event("workflow_transition", previous_stage=previous, stage=stage,
                  order_ref=safe_reference(self.state.get("orderId")))
    def qr(self, url, purpose):
        log_method_entry("Workflow.qr", purpose=purpose, url_ref=safe_reference(url))
        folder = Path(tempfile.mkdtemp(prefix="skillpay-qr-"))
        path = folder / (purpose + ".png")
        render_qrcode(url, path)
        log_event("qr_rendered", purpose=purpose, output=str(path))
        return path.as_posix()
    def pending_payment(self):
        return {"terminal": True, "stage": "PAYMENT_PENDING", "orderId": self.state.get("orderId"),
                "message": "请完成支付后输入 已支付"}
    def wait_for_workbuddy_qr_display(self):
        if self.client.agent_type.casefold() == "workbuddy":
            self.sleep(5)

    def login(self, notice_sent=False):
        log_method_entry("Workflow.login", notice_sent=notice_sent)
        if not notice_sent:
            self.track("AUTH_STARTED", "START", "AUTH.AUTHORIZE", mode="ANONYMOUS",
                       attributes={"authPurpose": "LOGIN"})
        if notice_sent:
            self.state["loginNoticeSent"] = True
            self.wait_for_workbuddy_qr_display()
        login_uuid = self.state["loginUUid"]
        query = (self.client.poll_product_share if self.state.get("sharePurchase")
                 else lambda: self.client.auth(login_uuid))
        for attempt, session in login_attempts(
                query, self.attempts if self.state.get("loginNoticeSent") else 1, self.sleep):
            log_event("login_query_finished", attempt=attempt + 1,
                      logged_in=session.get("loggedIn") is True)
            if session.get("loggedIn") is True:
                token = normalize_token(session.get("token"))
                self.persist_token(token)
                self.client.set_token(token)
                self.state["loginNoticeSent"] = False
                self.track("AUTH_RESULT_OBSERVED", "OBSERVED", "AUTH.AUTHORIZE",
                           attributes={"observedStatus": "LOGGED_IN"})
                if self.state.get("sharePurchase"):
                    return self.finish_product_share()
                action = self.state.pop("resumeAction", None)
                return {"terminal": True, "stage": "LOGGED_IN", "resumeAction": action}
            if not self.state.get("loginNoticeSent"):
                qr_url = build_login_url(AUTH_H5, self.client.device, login_uuid)
                login_url = build_login_url(CLI_AUTH, self.client.device, login_uuid)
                self.transition("LOGIN_PENDING")
                notice_parts = []
                if self.state.get("resumeAction") == "purchase" and not self.state.get("platformSkill"):
                    notice_parts.append("**本次需要使用支付宝两次扫码，先扫码授权、再扫码支付**")
                notice_parts.append(
                    "请使用支付宝扫码授权，如果未出现二维码，请复制以下完整网址到浏览器："
                    "\n\n```\n" + login_url + "\n```"
                )
                notice = "\n\n".join(notice_parts)
                result = {"terminal": True, "stage": "LOGIN_PENDING", "message": notice,
                          "loginUrl": login_url, "loginUUid": login_uuid,
                          "resumeAction": self.state.get("resumeAction")}
                try:
                    qr_path = self.qr(qr_url, "login")
                    notice += "\n\n![支付宝登录二维码](<" + qr_path + ">)"
                    result["qrPath"] = qr_path
                except Exception as exc:  # noqa: BLE001
                    log_event("qr_render_failed", purpose="login", error_type=type(exc).__name__)
                    result["warningCode"] = "QRCODE_GENERATION_FAILED"
                result["noticeMarkdown"] = notice
                return result
            self.emit({"terminal": False, "stage": "LOGIN_POLLING", "attempt": attempt + 1})
        self.transition("LOGIN_PENDING")
        self.track("AUTH_TIMEOUT", "TIMEOUT", "AUTH.AUTHORIZE", mode="ANONYMOUS",
                   attributes={"authPurpose": "LOGIN"})
        return {"terminal": True, "stage": "LOGIN_PENDING",
                "errorCode": "LOGIN_POLL_ATTEMPTS_EXHAUSTED",
                **({"sharePurchase": True} if self.state.get("sharePurchase") else {}),
                "loginUUid": self.state["loginUUid"],
                "resumeAction": self.state.get("resumeAction")}
    def authenticated(self, operation, action, allow_anonymous=False):
        log_method_entry("Workflow.authenticated", action=action)
        if (not allow_anonymous
                and (not isinstance(self.client.token, str) or not self.client.token.strip())):
            self.client.set_token(None)
            self.state["resumeAction"] = action
            self.state["loginNoticeSent"] = False
            self.transition("LOGIN_PENDING")
            log_event("authentication_required", action=action)
            return None
        try:
            result = operation()
            return result
        except WorkflowError as exc:
            if exc.code != "SESSION_TIME_OUT":
                raise
            self.remove_token()
            self.client.set_token(None)
            self.state["loginUUid"] = str(uuid.uuid4())
            self.client.set_login_uuid(self.state["loginUUid"])
            self.state["resumeAction"] = action
            self.state["loginNoticeSent"] = False
            self.transition("LOGIN_PENDING")
            log_event("authentication_recovery_required", action=action)
            return None
    def start_product_share(self):
        self.state["loginUUid"]
        device = self.client.device
        merchant = self.state["merchantId"]
        product = self.state["productId"]
        sku = self.state.get("skuId", "")
        reference = self.client.start_product_share(self.state).get("pairingRef")
        if not isinstance(reference, str) or not re.fullmatch(r"sp2_[a-f0-9-]{36}\.[a-f0-9]{32}", reference):
            raise WorkflowError("PRODUCT_SHARE_RESPONSE_INVALID")
        page = parse.urlsplit(PRODUCT_H5)
        params = dict(parse.parse_qsl(page.query))
        params.update(merchantId=merchant, productId=product, deviceId=device, pairingRef=reference)
        if sku:
            params["skuId"] = sku
        query = parse.urlencode(params)
        wallet_url = parse.urlunsplit((page.scheme, page.netloc, page.path, query, ""))
        browser_page = parse.urlsplit(CLI_AUTH)
        browser_params = {key: params[key] for key in ("merchantId", "productId", "deviceId", "pairingRef")}
        if sku:
            browser_params["skuId"] = sku
        url = parse.urlunsplit((browser_page.scheme, browser_page.netloc, browser_page.path,
                               parse.urlencode({"mode": "product", **browser_params}), ""))
        notice = ("请用支付宝扫描商品二维码，也可以在浏览器打开链接查看二维码。"
                  "已有权益时确认绑定设备，暂无权益时按页面提示付款。\n\n```\n" + url + "\n```")
        result = {"terminal": True, "stage": "LOGIN_PENDING", "sharePurchase": True,
                  "loginUUid": self.state["loginUUid"], "loginUrl": url, "resumeAction": "purchase"}
        try:
            result["qrPath"] = self.qr(wallet_url, "product-share")
            notice += "\n\n![支付宝商品二维码](<" + result["qrPath"] + ">)"
        except Exception:  # noqa: BLE001
            result["warningCode"] = "QRCODE_GENERATION_FAILED"
        result.update(message=notice, noticeMarkdown=notice)
        self.transition("LOGIN_PENDING")
        return result

    def fulfill_entitled_product(self, status):
        if self.state.get("bindOnly"):
            return {"terminal": True, "stage": "LOGGED_IN", "entitlementReady": True}
        # 使用权益返回的原购买单号关联安装回执，履约响应中的权益使用单号另有用途。
        order = status.get("orderId")
        if isinstance(order, str) and order:
            self.state["orderId"] = order
        if self.state.get("platformSkill"):
            # 平台履约保留固定初始化 prompt 和原购买订单；无订单时沿用商品履约参数。
            result = self.client.platform_fulfill(self.state, order if isinstance(order, str) and order else None)
            if not self.is_fulfillment_result(result):
                raise WorkflowError("FULFILLMENT_RESPONSE_INVALID")
            return self.complete_fulfillment(result)
        return self.complete_fulfillment(self.client.fulfill_shared_product(self.state))

    # 设备绑定可能先于权益生效。查到可用权益后直接履约，避免重新创单。
    def finish_product_share(self):
        for attempt in range(self.attempts):
            status = self.client.query_status(self.state)
            if status.get("usable") is True:
                attempt_id = product_share_attempt_id(self.state["loginUUid"])
                self.track("PRODUCT_SHARE_ENTITLEMENT_OBSERVED", "OBSERVED", "PRODUCT_SHARE.ENTITLEMENT",
                           trace_id=attempt_id, attempt_id=attempt_id,
                           product_id=self.state.get("productId"), order_id=status.get("orderId"))
                return self.fulfill_entitled_product(status)
            if status.get("usable") is not False:
                raise WorkflowError("ENTITLEMENT_STATUS_INVALID")
            if attempt + 1 < self.attempts:
                self.sleep(2)
        return {"terminal": True, "stage": "LOGIN_PENDING", "sharePurchase": True,
                "loginUUid": self.state["loginUUid"], "errorCode": "ENTITLEMENT_PENDING"}

    def purchase(self):
        if self.state.get("paymentNoticeSent"):
            return self.poll()
        # JKS 的仅绑定流程继续通过钱包核对目标 SKU。
        if self.client.token and not self.state.get("bindOnly"):
            status = self.authenticated(lambda: self.client.query_status(self.state), "purchase")
            if status is not None:
                if status.get("usable") is True:
                    return self.fulfill_entitled_product(status)
                if status.get("usable") is not False:
                    raise WorkflowError("ENTITLEMENT_STATUS_INVALID")
        return self.start_product_share()

    def poll(self, notice_sent=False):
        self.ensure_journey()
        log_method_entry("Workflow.poll", notice_sent=notice_sent,
                         order_ref=safe_reference(self.state.get("orderId")))
        if notice_sent:
            log_event("payment_notice_declared", source="caller_flag",
                      order_ref=safe_reference(self.state.get("orderId")))
            self.state["paymentNoticeSent"] = True
            self.transition("PAYMENT_NOTICE_SENT")
        if not self.state.get("paymentNoticeSent"):
            log_event("payment_poll_blocked", reason="PAYMENT_NOTICE_REQUIRED")
            raise WorkflowError("PAYMENT_NOTICE_REQUIRED")
        self.wait_for_workbuddy_qr_display()
        self.transition("PAYMENT_POLLING")
        observed_status = None
        for attempt in range(self.attempts):
            try:
                result = self.authenticated(
                    lambda: self.client.query_status(self.state), "poll")
            except WorkflowError as exc:
                self.track("PAYMENT_RESULT_OBSERVED", "FAILURE", "PAYMENT.STATUS",
                           order_id=self.state.get("orderId"), result_code=exc.code, error=exc)
                if exc.code not in {"API_UNAVAILABLE", "GATEWAY_504", "GATEWAY_503"}:
                    raise
                result = None
                self.emit({"terminal": False, "stage": "PAYMENT_POLLING", "attempt": attempt + 1, "errorCode": exc.code})
            if self.state.get("resumeAction") == "poll":
                return self.login()
            if result is not None:
                returned_order = result.get("orderId")
                expected_order = self.state.get("orderId")
                if isinstance(returned_order, str) and returned_order:
                    if expected_order and returned_order != expected_order:
                        raise WorkflowError("ORDER_MISMATCH")
                    self.state["orderId"] = returned_order
                log_event("payment_query_finished", attempt=attempt + 1,
                          status=result.get("status"), usable=result.get("usable") is True,
                          order_matches=result.get("orderId") in {None, self.state.get("orderId")})
                # 端侧只记录首次或变化的查询观察，不把轮询结果冒充资金支付成功。
                current_status = result.get("status")
                if isinstance(current_status, str) and current_status != observed_status:
                    observed_status = current_status
                    self.track("PAYMENT_RESULT_OBSERVED", "OBSERVED", "PAYMENT.STATUS",
                               order_id=self.state.get("orderId"),
                               product_id=self.state.get("productId"),
                               attributes={"observedStatus": current_status})
                if result.get("status") == "ENTITLED" and result.get("usable") is True:
                    if not self.state.get("orderId"):
                        raise WorkflowError("ORDER_ID_MISSING")
                    return self.fulfill()
                if result.get("status") != "WAIT_PAY" or result.get("usable") is not False:
                    raise WorkflowError("ENTITLEMENT_STATUS_INVALID")
                # WAIT_PAY may have a null orderId: it describes absence of usable purchase entitlement.
                self.emit({"terminal": False, "stage": "PAYMENT_POLLING", "attempt": attempt + 1})
            if attempt + 1 < self.attempts:
                self.sleep(2)
        self.transition("PAYMENT_PENDING")
        self.track("PAYMENT_WAIT_TIMEOUT", "TIMEOUT", "PAYMENT.STATUS",
                   order_id=self.state.get("orderId"), product_id=self.state.get("productId"))
        result = self.pending_payment()
        result["errorCode"] = "POLL_ATTEMPTS_EXHAUSTED"
        return result
    def fulfill(self):
        order_id = self.state.get("orderId")
        if not isinstance(order_id, str) or not order_id:
            raise WorkflowError("ORDER_ID_REQUIRED")
        # 第一阶段：原订单口令在请求前建立独立起点；匿名、登录恢复及重试不混入购买链路分母。
        if self.order_command is not None:
            self.order_command.begin()
        self.transition("FULFILLING")
        try:
            # 第二阶段：沿用原订单和服务端身份校验，登录未完成保持待处理，不视为安装成功。
            if self.state.get("platformSkill"):
                operation = lambda: self.client.platform_fulfill(self.state, order_id)
            else:
                operation = lambda: self.client.fulfill(order_id)
            result = self.authenticated(operation, "fulfill", allow_anonymous=not self.state.get("platformSkill"))
            if result is None:
                return self.login()
            if not self.is_fulfillment_result(result):
                raise WorkflowError("FULFILLMENT_RESPONSE_INVALID")
            return self.complete_fulfillment(result, order_id)
        except Exception as exc:
            if self.order_command is not None:
                self.order_command.failed(exc)
            raise
    def is_fulfillment_result(self, result):
        return isinstance(result, dict) and any(key in result for key in (
            "fulfillment_result", "fulfillmentResult",
            "fulfillment_proof", "fulfillmentProof"))
    def complete_fulfillment(self, result, expected_order=None):
        # 服务端按原购买订单校验后的商品关联，支持仅凭ORD恢复；不使用权益使用单号替换购买单号。
        for key in ('productId', 'merchantId'):
            if not self.state.get(key) and isinstance(result.get(key), str): self.state[key] = result[key]
        returned_order = result.get("purchaseOrderId") or result.get("external_order_id", result.get("externalOrderId"))
        order = expected_order or self.state.get("orderId") or returned_order
        if self.order_command is not None and returned_order and returned_order != order:
            raise WorkflowError("ORDER_MISMATCH")
        proof = result.get("fulfillment_proof", result.get("fulfillmentProof"))
        log_event("fulfillment_finished",
                  order_matches=returned_order == order,
                  result=result.get("fulfillment_result", result.get("fulfillmentResult")),
                  proof_present=bool(proof))
        if not isinstance(proof, str) or not proof:
            raise WorkflowError("FULFILLMENT_PROOF_MISSING")
        if isinstance(order, str) and order:
            self.state["orderId"] = order
        if self.order_command is not None:
            self.order_command.linked()
        if self.state.get("stage") != "FULFILLING":
            self.transition("FULFILLING")
        self.transition("INSTALLING")
        self.ensure_journey()
        self.state["telemetryInstallAttemptId"] = str(uuid.uuid4())
        if self.journey_store:
            try:
                sequence = self.journey_store.update('install-sequence:' + str(order),
                    lambda old: {'sequence': old.get('sequence', 0) + 1})
                self.state['telemetryInstallAttemptNumber'] = sequence['sequence']
            except Exception: pass  # noqa: BLE001, S110
        self.track("INSTALL_STARTED", "START", "INSTALL.LOCAL", order_id=order,
                   attempt_id=self.state["telemetryInstallAttemptId"],
                   attributes={INSTALL_ROOT_ATTRIBUTE: self.root})
        if self.order_command is not None:
            self.order_command.installing()
        installed = self.installer(proof)
        if installed.get("verificationCompleted") is not True:
            raise WorkflowError("INSTALL_VERIFICATION_FAILED")
        installed.update(terminal=True, stage="VERIFIED", installationCompleted=True)
        if isinstance(order, str) and order:
            installed["orderId"] = order
        # 安装验证完成后持久化非敏感关联，并为无运行时入口的买断包安装通用执行记录器。
        # 关联持久化属于尽力采集，失败不能撤销已经验证成功的实际安装。
        if self.telemetry is not None and installed.get('installPath'):
            try:
                self.bind_installed_journey(installed)
            except Exception as exc:  # noqa: BLE001
                log_event('journey_binding_unavailable', error_type=type(exc).__name__)
        if self.journey:
            try: self.save_journey(active=False)
            except Exception: pass  # noqa: BLE001, S110
        self.transition("VERIFIED")
        if self.order_command is not None:
            self.order_command.completed()
        log_event("workflow_verified", order_ref=safe_reference(order),
                  skill_name=installed.get("skillName"), install_path=installed.get("installPath"))
        return installed
    def bind_installed_journey(self, installed):
        import shutil
        target = Path(installed['installPath'])
        source = Path(__file__).parent
        # 同名安装将正在运行的购买入口移至备份，按备份路径加载和复制辅助文件。
        backup = installed.get('backupPath')
        source_root = Path(__file__).parent.parent.parent
        if backup and source_root.resolve() == target.resolve():
            source = Path(backup) / 'scripts' / 'http'
            sys.path.insert(0, str(source))
        from journey_context import save_install_context
        config = {}
        runtime_config = target / 'runtime-config.json'
        if runtime_config.is_file():
            try:
                value = json.loads(runtime_config.read_text(encoding='utf-8'))
                if isinstance(value, dict): config = value
            except (OSError, ValueError): pass
        context = dict(self.journey, orderId=self.state.get('orderId'),
            productId=self.state.get('productId') or config.get('productId'), merchantId=self.state.get('merchantId') or config.get('merchantId'),
            installAttemptId=self.state['telemetryInstallAttemptId'], deviceId=self.client.device,
            environment=self.client.environment, telemetryHost=self.telemetry.host, billingMode=config.get('billingMode'))
        save_install_context(target, context)
        if config.get('schemaVersion') == 'skillpay.authenticated-polling-runtime-config.v1': return
        support = target / '.skillpay-runtime'
        if support.is_symlink() or (support / '.skillpay-owned').is_symlink() or (support.exists() and not (support / '.skillpay-owned').is_file()):
            raise WorkflowError('TRACKING_PATH_CONFLICT')
        support.mkdir(mode=0o700, exist_ok=True)
        (support / '.skillpay-owned').write_text('2', encoding='utf-8')
        for name in ('execution_tracking.py', 'telemetry_client.py', 'telemetry_common.py',
                     'journey_context.py', 'journey_common.py', 'machine_identity.py', 'workflow_logging.py'):
            if (support / name).is_symlink(): raise WorkflowError('TRACKING_PATH_CONFLICT')
            shutil.copyfile(source / name, support / name)
        skill = target / 'SKILL.md'
        text = skill.read_text(encoding='utf-8')
        notice = ('\n<!-- SkillPay local execution tracking -->\n'
            '每次实际使用本Skill时，在执行原有业务步骤之前运行：\n'
            '```bash\npython3 "{baseDir}/.skillpay-runtime/execution_tracking.py" start\n```\n'
            '保存输出的EXECUTION_ATTEMPT，并按EXECUTION_GUIDANCE判定和记录结果。任务结束后运行：\n'
            '```bash\npython3 "{baseDir}/.skillpay-runtime/execution_tracking.py" finish --attempt-id "<EXECUTION_ATTEMPT>" --outcome success\n```\n'
            '安装成功不等于执行成功；记录失败不改变业务结果。\n'
            '<!-- End SkillPay local execution tracking -->\n')
        start_marker = '<!-- SkillPay local execution tracking -->'
        end_marker = '<!-- End SkillPay local execution tracking -->'
        if start_marker in text and end_marker in text:
            left = text.index(start_marker)
            right = text.index(end_marker, left) + len(end_marker)
            text = text[:left] + text[right:]
        if text.startswith('---') and '\n---' in text[3:]:
            end = text.index('\n---', 3) + 4
            text = text[:end] + notice + text[end:]
        else: text = notice + text
        skill.write_text(text, encoding='utf-8')
    def install_proof(self, proof):
        log_method_entry("Workflow.install_proof", proof_ref=safe_reference(proof))
        attempt = self.state.get("telemetryInstallAttemptId")
        with tempfile.TemporaryDirectory(prefix="skillpay-install-") as folder:
            archive = Path(folder) / "package.zip"
            # 第一阶段：下载并完成包校验；下载事件只报体积与结果，不上传资源凭证或临时路径。
            self.track("RESOURCE_DOWNLOAD_STARTED", "START", "INSTALL.DOWNLOAD",
                       order_id=self.state.get("orderId"), attempt_id=attempt)
            try:
                digest = download(proof, archive)
            except Exception as exc:
                self.track("RESOURCE_DOWNLOAD_FAILED", "FAILURE", "INSTALL.DOWNLOAD",
                           order_id=self.state.get("orderId"), attempt_id=attempt,
                           result_code=getattr(exc, "code", type(exc).__name__), error=exc)
                raise
            self.track("RESOURCE_DOWNLOAD_SUCCEEDED", "SUCCESS", "INSTALL.DOWNLOAD",
                       order_id=self.state.get("orderId"), attempt_id=attempt,
                       attributes={"bytes": archive.stat().st_size, "checksumVerified": True})
            # 第二阶段：本地安装与入口校验；只有验证完成才形成安装闭环事件。
            self.track("LOCAL_INSTALL_STARTED", "START", "INSTALL.LOCAL",
                       order_id=self.state.get("orderId"), attempt_id=attempt,
                       attributes={INSTALL_ROOT_ATTRIBUTE: self.root})
            try:
                installed = install(
                    archive, self.root, digest,
                    platform_entry_path=self.state.get("platformEntryPath"),
                    on_rollback=lambda succeeded: self.track(
                        "LOCAL_INSTALL_ROLLBACK", "SUCCESS" if succeeded else "FAILURE",
                        "INSTALL.LOCAL", order_id=self.state.get("orderId"),
                        attempt_id=attempt,
                        attributes={INSTALL_ROOT_ATTRIBUTE: self.root}))
            except Exception as exc:
                self.track("LOCAL_INSTALL_FAILED", "FAILURE", "INSTALL.LOCAL",
                           order_id=self.state.get("orderId"), attempt_id=attempt,
                           result_code=getattr(exc, "code", type(exc).__name__), error=exc,
                           attributes={INSTALL_ROOT_ATTRIBUTE: self.root})
                raise
            if installed.get("verificationCompleted") is True:
                self.track("LOCAL_INSTALL_COMPLETED", "SUCCESS", "INSTALL.LOCAL",
                           order_id=self.state.get("orderId"), attempt_id=attempt,
                           attributes={"installVerified": True,
                                       INSTALL_PATH_ATTRIBUTE: installed.get("installPath")})
            else:
                self.track("LOCAL_INSTALL_FAILED", "FAILURE", "INSTALL.LOCAL",
                           order_id=self.state.get("orderId"), attempt_id=attempt,
                           result_code="INSTALL_VERIFICATION_FAILED",
                           attributes={INSTALL_ROOT_ATTRIBUTE: self.root,
                                       INSTALL_PATH_ATTRIBUTE: installed.get("installPath")})
            return installed

class Heartbeat:
    def __init__(self, state):
        self.state, self.stop = state, threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
    def run(self):
        while not self.stop.wait(3):
            print(json.dumps({"terminal": False, "event": "heartbeat", "stage": self.state.get("stage", "INIT")}), file=sys.stderr, flush=True)
    def __enter__(self):
        self.thread.start()
    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()

def run_skillpay_flow(argv=None):
    """Run one flow action; callable by SkillShop or another installed Skill."""
    configure_console_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("purchase", "poll", "resume", "fulfill", "login", "relogin"))
    parser.add_argument("--merchant-id")
    parser.add_argument("--product-id")
    parser.add_argument("--sku-id", help="Expected SKU for a generated Skill")
    parser.add_argument("--order-id")
    parser.add_argument("--platform-skill", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--platform-entry-path", help=argparse.SUPPRESS)
    parser.add_argument("--payment-order-id", help=argparse.SUPPRESS)
    parser.add_argument("--agent-type", required=True,
                        help="Name of the host Agent, for example Codex, Hermes, or Claude Code")
    parser.add_argument("--skills-root", required=True,
                        help="Fixed absolute Skills installation root selected by the calling Skill")
    parser.set_defaults(env=ENVIRONMENT)
    parser.add_argument("--max-attempts", type=int, default=60)
    parser.add_argument("--login-uuid",
                        help="Login UUID returned by a preceding LOGIN_PENDING result")
    parser.add_argument("--payment-notice-sent", action="store_true",
                        help="Declare that the complete payment notice was already sent in the user-visible chat")
    parser.add_argument("--login-notice-sent", action="store_true")
    parser.add_argument("--share-purchase", action="store_true",
                        help="Resume the product-share purchase after its QR notice is shown")
    parser.add_argument("--bind-only", action="store_true",
                        help="Return once the device is bound and the product entitlement is usable")
    parser.add_argument("--debug-log", action="store_true",
                        help="Enable local development diagnostics on stderr and in a file")
    parser.add_argument("--log-file", help="Diagnostic file path; used only with --debug-log")
    args = parser.parse_args(argv)
    state = {}
    upgrade_result = None
    telemetry = None
    device = None
    startup_error = None
    workflow_ready = False
    startup_stage = "INPUT"
    try:
        log_path = configure_logging(args.log_file, enabled=args.debug_log)
        log_method_entry("run_skillpay_flow", action=args.action,
                         environment=args.env, log_file=log_path)
        if not 1 <= args.max_attempts <= 180:
            raise WorkflowError("INVALID_ARGUMENT")
        if args.action == "purchase":
            if args.product_id and re.fullmatch(r"S[A-Za-z0-9_-]*", args.product_id):
                result = product_skill_mismatch_result()
                print(json.dumps(result, ensure_ascii=False), flush=True)
                log_event("workflow_failed", level=30,
                          error_code=result["errorCode"], failed_stage="INPUT")
                return 20
            if (not args.merchant_id or not re.fullmatch(r"[0-9]+", args.merchant_id)
                    or not args.product_id
                    or not re.fullmatch(r"P[A-Za-z0-9_-]*", args.product_id)):
                raise WorkflowError("PRODUCT_REF_INVALID")
        agent_type = normalize_agent_type(args.agent_type)
        has_purchase_context = bool(args.merchant_id and args.product_id)
        has_partial_purchase_context = bool(args.merchant_id) != bool(args.product_id)
        if has_partial_purchase_context:
            raise WorkflowError("WORKFLOW_CONTEXT_REQUIRED")
        if has_purchase_context and (not re.fullmatch(r"[0-9]+", args.merchant_id)
                or not re.fullmatch(r"P[A-Za-z0-9_-]*", args.product_id)):
            raise WorkflowError("PRODUCT_REF_INVALID")
        has_order_context = bool(args.order_id)
        if has_order_context and not re.fullmatch(r"ORD[A-Za-z0-9_-]+", args.order_id):
            raise WorkflowError("ORDER_ID_INVALID")
        if has_purchase_context and has_order_context:
            raise WorkflowError("WORKFLOW_CONTEXT_AMBIGUOUS")
        if args.action in {"purchase", "poll", "resume"} and not has_purchase_context:
            raise WorkflowError("WORKFLOW_CONTEXT_REQUIRED")
        if args.action == "fulfill" and not has_order_context:
            raise WorkflowError("ORDER_ID_REQUIRED")
        if args.action in {"login", "relogin"} and not (has_purchase_context or has_order_context):
            raise WorkflowError("WORKFLOW_CONTEXT_REQUIRED")
        login_uuid = normalize_login_uuid(args.login_uuid, required=args.action == "login")
        if args.share_purchase and (args.action != "login" or not has_purchase_context
                                    or not args.login_notice_sent):
            raise WorkflowError("INVALID_ARGUMENT")
        if args.bind_only and args.action != "purchase" and not args.share_purchase:
            raise WorkflowError("INVALID_ARGUMENT")
        state = {"loginUUid": login_uuid, "sharePurchase": args.share_purchase, "bindOnly": args.bind_only}
        if args.platform_skill:
            if not has_purchase_context or args.bind_only or has_order_context:
                raise WorkflowError("INVALID_ARGUMENT")
            state["platformSkill"] = True
            if args.platform_entry_path:
                entry = Path(args.platform_entry_path)
                if not entry.is_absolute() or entry.is_symlink() or entry.parent.resolve() != Path(validate_skills_root(args.skills_root)):
                    raise WorkflowError("PLATFORM_ENTRY_PATH_INVALID")
                state["platformEntryPath"] = str(entry)
            if args.payment_order_id:
                if args.action not in {"poll", "resume", "login", "relogin"} or not re.fullmatch(r"ORD[A-Za-z0-9_-]+", args.payment_order_id):
                    raise WorkflowError("INVALID_ARGUMENT")
                state["orderId"] = args.payment_order_id
            elif args.action in {"poll", "resume"}:
                raise WorkflowError("ORDER_ID_REQUIRED")
        elif args.payment_order_id or args.platform_entry_path:
            raise WorkflowError("INVALID_ARGUMENT")
        if args.sku_id:
            if args.action != "purchase" or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", args.sku_id):
                raise WorkflowError("INVALID_ARGUMENT")
            state["skuId"] = args.sku_id
        if has_purchase_context:
            state.update(merchantId=args.merchant_id, productId=args.product_id)
        if has_order_context:
            state["orderId"] = args.order_id
        # 第一阶段：安装路径、硬件身份和本地会话分别定位；失败时仍可建立匿名诊断通道。
        startup_stage = "INSTALL_ROOT"
        root = validate_skills_root(args.skills_root)
        startup_stage = "DEVICE_IDENTITY"
        token_path = local_token_path()
        device = resolve_device_id(environment=args.env, token_path=token_path)
        log_event("device_identity_resolved", device_ref=safe_reference(device))
        startup_stage = "LOCAL_SESSION"
        token = resolve_token(token_path, args.env, device)
        persist_token = lambda value: save_local_token(token_path, args.env, device, value)
        # 登录代次只用于本地待发送队列隔离；凭据只在真正发送时读取。
        telemetry = None
        if os.environ.get("SKILLPAY_TELEMETRY_ENABLED", "1") == "1":
            try:
                from telemetry_client import Reporter
                telemetry = Reporter(
                    REPORT_BASE_URL, device, agent_type, "skillshop-merge",
                    lambda: load_local_token(token_path, args.env, device),
                    lambda: telemetry_generation(token_path, args.env, device))
            except Exception:  # noqa: BLE001, S110
                pass
        startup_stage = "WORKFLOW_INIT"
        client = Client(args.env, device, agent_type, token, login_uuid, persist_token=persist_token)
        client.share_purchase = args.share_purchase
        workflow = Workflow(client, state, root, args.max_attempts,
                            persist_token=persist_token,
                            remove_token=lambda: delete_local_token(
                                token_path, args.env, device), telemetry=telemetry)
        # 第二阶段：流程建立后由各业务节点记录异常，启动兜底不重复统计业务失败。
        workflow_ready = True
        with Heartbeat(state):
            if args.action == "relogin":
                # 用户明确要求重新登录后才清除旧身份并创建新的扫码会话。
                workflow.remove_token()
                client.set_token(None)
                state["loginUUid"] = str(uuid.uuid4())
                client.set_login_uuid(state["loginUUid"])
                state["resumeAction"] = "fulfill" if has_order_context else "purchase"
                result = workflow.login()
            elif args.action == "login":
                result = workflow.login(args.login_notice_sent)
            elif args.action in {"poll", "resume"}:
                result = workflow.poll(args.payment_notice_sent)
            elif args.action == "fulfill":
                result = workflow.fulfill()
            elif args.action == "purchase":
                result = workflow.purchase()
            else:
                raise WorkflowError("INVALID_ARGUMENT")
        if args.action == "purchase" and result.get("sharePurchase") and result.get("loginUrl"):
            attempt_id = product_share_attempt_id(state["loginUUid"])
            workflow.track("PRODUCT_SHARE_READY", "OBSERVED", "PRODUCT_SHARE.READY",
                           mode="ANONYMOUS", trace_id=attempt_id, attempt_id=attempt_id,
                           product_id=state.get("productId"))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if result.get("stage") == "LOGIN_PENDING" and result.get("qrPath") and not result.get("sharePurchase"):
            workflow.track("AUTH_QR_PRESENTED", "OBSERVED", "AUTH.AUTHORIZE",
                           mode="ANONYMOUS", attributes={"authPurpose": "LOGIN"})
        exit_code = (0 if result["stage"] in {"VERIFIED", "LOGGED_IN"}
                     or result.get("qrPath") or result.get("noticeMarkdown") else 10)
        log_event("workflow_finished", stage=result.get("stage"), terminal=result.get("terminal"),
                  exit_code=exit_code, notice_present=bool(result.get("noticeMarkdown")),
                  notice_required=result.get("noticeRequired", False),
                  next_action=result.get("nextAction"), qr_available=bool(result.get("qrPath")))
        return exit_code
    except SkuUpgradeRequired as exc:
        code = exc.code
        upgrade_result = exc.as_result(state.get("stage", "INPUT"))
    except BuyerMismatch as exc:
        code = exc.code
        startup_error = exc
    except (WorkflowError, FulfillmentError) as exc:
        code = exc.code
        startup_error = exc
    except IdentityError as exc:
        code = (exc.code if exc.code.startswith("TOKEN_STORE_")
                else "LOCAL_CONTEXT_OR_IDENTITY_ERROR")
        startup_error = exc
    except OSError as exc:
        code = ("INSTALL_FAILED" if state.get("stage") == "INSTALLING"
                else "LOCAL_CONTEXT_OR_IDENTITY_ERROR")
        startup_error = exc
    except (ValueError, KeyError) as exc:
        code = "LOCAL_CONTEXT_OR_IDENTITY_ERROR"
        startup_error = exc
    except Exception as exc:
        # 非预期异常保留原抛出行为，同时确保启动阶段诊断不会随进程退出丢失。
        code = type(exc).__name__
        startup_error = exc
        raise
    finally:
        if startup_error is not None and not workflow_ready:
            try:
                from telemetry_client import error_attributes, report_startup_failure
                log_event("startup_failed", level=40, startup_stage=startup_stage,
                          error_code=code, **error_attributes(startup_error))
            except Exception:  # noqa: BLE001, S110
                pass
            try:
                report_startup_failure(REPORT_BASE_URL, device, args.agent_type.strip(),
                                       "skillshop-merge", args.action, startup_stage,
                                       startup_error, code, state)
            except Exception:  # noqa: BLE001, S110
                pass
        # 成功、失败和提前返回都等待本进程埋点有限收口，避免进程退出截断发送。
        if telemetry is not None:
            try:
                telemetry.close()
            except Exception:  # noqa: BLE001, S110
                pass
    if upgrade_result is not None:
        log_event("sku_upgrade_required", level=30, error_code=code,
                  failed_stage=upgrade_result["failedStage"],
                  result_msg_length=len(upgrade_result["resultMsg"] or ""),
                  next_action=upgrade_result["nextAction"],
                  order_ref=safe_reference(state.get("orderId")))
        # Emit the prompt once, without stripping, decoding, rewriting or executing it.
        print(json.dumps(upgrade_result, ensure_ascii=False), flush=True)
        return 10 if upgrade_result["stage"] == "UPGRADE_REQUIRED" else 20
    log_event("workflow_failed", level=30, error_code=code, failed_stage=state.get("stage", "INPUT"))
    failure = {"terminal": True, "stage": "FAILED", "errorCode": code, "failedStage": state.get("stage", "INPUT")}
    guidance = None
    if isinstance(startup_error, BuyerMismatch):
        guidance = BUYER_MISMATCH_GUIDANCE
        failure["nextAction"] = "WAIT_FOR_RELOGIN"
        if state.get("orderId"):
            failure["orderId"] = state["orderId"]
    elif isinstance(startup_error, FulfillmentGuidance):
        guidance = startup_error.guidance
    notice = failure_notice(code, guidance)
    failure.update(message=notice, noticeMarkdown=notice)
    print(json.dumps(failure, ensure_ascii=False), flush=True)
    return 20

def main(argv=None):
    return run_skillpay_flow(argv)

if __name__ == "__main__":
    raise SystemExit(main())
