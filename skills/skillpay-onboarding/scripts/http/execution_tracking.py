#!/usr/bin/env python3
"""Report actual local execution without recording user content or credentials."""
import argparse
import json
import sys
import uuid
from pathlib import Path

from journey_context import JourneyStore, attributes, load_install_context
from machine_identity import IdentityError, resolve_device_id
from telemetry_client import Reporter
from telemetry_common import (
    EXECUTION_GUIDANCE,
    LOCAL_EXECUTION_FAILURES,
    local_execution_failure,
)

TRUSTED_TELEMETRY_HOSTS = {'pre': 'https://aigw-pre.antgroup-inc.cn', 'prod': 'https://aigw.alipay.com'}

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('start', 'finish'))
    parser.add_argument('--attempt-id')
    parser.add_argument('--outcome', choices=('success', 'failure', 'cancelled', 'timeout'))
    parser.add_argument('--failure-reason', choices=tuple(LOCAL_EXECUTION_FAILURES))
    parser.add_argument('--failure-detail')
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    context = load_install_context(root)
    if not context: raise ValueError('installation correlation unavailable')
    environment = context['environment']
    host = TRUSTED_TELEMETRY_HOSTS.get(environment)
    if not host or context.get('telemetryHost') != host: raise ValueError('untrusted telemetry destination')
    token_path = Path.home() / '.skillpay' / 'token.json'
    device = resolve_device_id(environment=environment, token_path=token_path)
    if context.get('deviceId') != device:
        raise ValueError('installation device mismatch')
    def session():
        if token_path.is_symlink(): raise OSError('unsafe token store')
        record = json.loads(token_path.read_text())['sessions'].get(environment, {})
        if record.get('deviceId') != device or not record.get('token'): return {}
        return record
    reporter = Reporter(host, device, 'Agent', 'skillshop-merge',
                        lambda: session().get('token'), lambda: session().get('telemetrySessionId'))
    store = JourneyStore(reporter.queue_root, device + ':' + str(session().get('telemetrySessionId')))
    try:
        if args.action == 'start':
            context = dict(context, intentId=uuid.uuid4().hex)
            attempt = store.execution(context['installAttemptId'], context)
            reporter.trace_id = context['purchaseAttemptId'] if context.get('purchaseAttemptId') else context['intentId']
            fields = {'order_id': context.get('orderId'), 'product_id': context.get('productId'), 'attributes': attributes(attempt)}
            reporter.report('SKILL_ENTRY_HIT', 'START', 'FULFILLMENT.ENTRY', **fields)
            reporter.report('LOCAL_EXECUTION_STARTED', 'START', 'FULFILLMENT.LOCAL_EXECUTE', attempt_id=attempt['attemptId'], **fields)
            print('EXECUTION_ATTEMPT: ' + attempt['attemptId'])
            print('EXECUTION_GUIDANCE: ' + EXECUTION_GUIDANCE)
        else:
            if not args.attempt_id or not args.outcome: raise ValueError('attempt and outcome required')
            result_code, failure_attributes, omitted = local_execution_failure(
                args.outcome, args.failure_reason, args.failure_detail)
            if omitted: print('EXECUTION_FAILURE_DETAIL_OMITTED', file=sys.stderr)
            attempt = store.load('execution:' + uuid.UUID(args.attempt_id).hex)
            if not attempt: raise ValueError('unknown execution attempt')
            def finish(old):
                if old.get('outcome') and old['outcome'] != args.outcome:
                    raise ValueError('conflicting execution outcome')
                if old.get('failureReason') and result_code and old['failureReason'] != result_code:
                    raise ValueError('conflicting execution failure reason')
                return dict(old, outcome=args.outcome, **({'failureReason': result_code} if result_code else {}))
            attempt = store.update('execution:' + attempt['attemptId'], finish)
            code, phase = {'success': ('LOCAL_EXECUTION_SUCCEEDED', 'SUCCESS'), 'failure': ('LOCAL_EXECUTION_FAILED', 'FAILURE'),
                           'cancelled': ('LOCAL_EXECUTION_CANCELLED', 'CANCELLED'), 'timeout': ('LOCAL_EXECUTION_TIMEOUT', 'TIMEOUT')}[args.outcome]
            reporter.report(code, phase, 'FULFILLMENT.LOCAL_EXECUTE', attempt_id=attempt['attemptId'],
                            order_id=attempt.get('orderId'), product_id=attempt.get('productId'),
                            result_code=result_code, attributes=attributes(attempt, **failure_attributes))
            print('EXECUTION_RESULT_NOTED: ' + attempt['attemptId'])
    finally: reporter.close()

if __name__ == '__main__':
    try: main()
    except (IdentityError, OSError, ValueError, KeyError, RuntimeError) as exc:
        print('TRACKING_UNAVAILABLE: ' + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
