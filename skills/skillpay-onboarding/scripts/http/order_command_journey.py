"""Best-effort ORD restoration telemetry, including the pre-login entry (no credentials)."""
from __future__ import annotations

import uuid

from journey_context import JourneyStore, attributes

STARTED = 'ORDER_FULFILLMENT_STARTED'
LINKED = 'ORDER_FULFILLMENT_LINKED'
FAILED = 'ORDER_FULFILLMENT_FAILED'
INSTALL_STARTED = 'ORDER_INSTALL_STARTED'
COMPLETED = 'ORDER_INSTALL_COMPLETED'
NODE = 'ORDER.FULFILLMENT'


class OrderCommandJourney:
    def __init__(self, reporter, client, state):
        self.reporter, self.client, self.state = reporter, client, state
        self.store, self.context = None, {}
        self.key = 'order-command:' + str(state.get('orderId', ''))

    def begin(self):
        # 第一阶段：以设备、环境和订单持久化待完成链路；登录恢复和失败重试沿用ID，成功后的新调用另建样本。
        if self.context:
            return
        def begin(old):
            if old.get('active'):
                return old
            return {'fulfillmentAttemptId': uuid.uuid4().hex, 'active': True, 'started': False}
        try:
            namespace = self.client.device + ':' + self.client.environment + ':order-command'
            self.store = JourneyStore(self.reporter.queue_root, namespace)
            self.context = self.store.update(self.key, begin)
        except Exception:  # noqa: BLE001
            self.store = None
            self.context = begin({})
        # 第二阶段：业务请求之前记录起点；此时商品和用户可能未知，绝不从口令推测或自行填充UID。
        if not self.context.get('started'):
            queued = self.emit(STARTED, 'START')
            if queued:
                self.save(started=True)

    def save(self, **changes):
        self.context.update(changes)
        if self.store is not None:
            try:
                current = dict(self.context)
                self.store.update(self.key, lambda old: dict(old, **changes)
                    if old.get('fulfillmentAttemptId') == current.get('fulfillmentAttemptId') else old)
            except Exception:  # noqa: BLE001
                self.store = None

    def emit(self, code, phase, *, product=None, install=None, number=None, result_code=None, error=None):
        try:
            context = dict(self.context)
            if install:
                context.update(installAttemptId=install, attemptNumber=number or 1)
            # 起点固定匿名，避免旧token失效并重新登录时，登录代次隔离丢弃已入队的分母；身份由后续关联回填。
            authenticated = code != STARTED and isinstance(self.client.token, str) and self.client.token.strip()
            mode = 'AUTHENTICATED' if authenticated else 'ANONYMOUS'
            from telemetry_client import (
                RESPONSE_EVENTS,
                error_attributes,
                response_attributes,
            )
            diagnostics = response_attributes(self.client) if code in RESPONSE_EVENTS else {}
            if error is not None:
                diagnostics.update(error_attributes(error))
            event_attributes = attributes(context, **diagnostics)
            if code == COMPLETED:
                event_attributes['installVerified'] = True
            return self.reporter.report(code, phase, NODE, mode=mode, order_id=self.state.get('orderId'),
                product_id=product, attempt_id=install, result_code=result_code, is_warn=phase == 'FAILURE',
                attributes=event_attributes)
        except Exception:  # noqa: BLE001
            return None

    def linked(self):
        # 商品只能来自服务端按原订单返回的履约结果；缺失时保留起点，不能补造成功关联。
        product = self.state.get('productId')
        if isinstance(product, str) and product:
            self.emit(LINKED, 'SUCCESS', product=product)

    def completed(self):
        # 仅在调用方确认实际安装和入口验证通过后调用；匿名结果独立采集，不放开既有安装事件的匿名权限。
        product = self.state.get('productId')
        if isinstance(product, str) and product:
            self.emit(COMPLETED, 'SUCCESS', product=product, install=self.state.get('telemetryInstallAttemptId'),
                      number=self.state.get('telemetryInstallAttemptNumber', 1))
        self.save(active=False)

    def installing(self):
        product = self.state.get('productId')
        if isinstance(product, str) and product:
            self.emit(INSTALL_STARTED, 'START', product=product, install=self.state.get('telemetryInstallAttemptId'),
                      number=self.state.get('telemetryInstallAttemptNumber', 1))

    def failed(self, error):
        self.emit(FAILED, 'FAILURE', product=self.state.get('productId'), result_code=getattr(error, 'code', type(error).__name__), error=error)
