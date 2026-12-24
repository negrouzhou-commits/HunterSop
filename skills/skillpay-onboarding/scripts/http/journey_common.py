"""Common persistent journey context for JKS and onboarding."""
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from telemetry_common import _atomic_json

VERSION = 2
CONTEXT_FILE = '.skillpay-journey.json'

class JourneyStoreBase:
    def __init__(self, root, namespace):
        root = Path(root)
        self.path = root / 'journeys.sqlite3'
        self.namespace = hashlib.sha256(namespace.encode()).hexdigest()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if root.is_symlink() or self.path.is_symlink():
            raise OSError('unsafe journey store')
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS contexts (namespace TEXT, key TEXT, payload TEXT, PRIMARY KEY(namespace,key))')
        if os.name == 'posix': os.chmod(self.path, 0o600)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=2)
        try:
            with connection: yield connection
        finally: connection.close()

    def load(self, key):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM contexts WHERE namespace=? AND key=?', (self.namespace, key)).fetchone()
        return json.loads(row[0]) if row else {}

    def _update(self, db, key, change):
        row = db.execute('SELECT payload FROM contexts WHERE namespace=? AND key=?', (self.namespace, key)).fetchone()
        value = change(json.loads(row[0]) if row else {})
        db.execute('INSERT OR REPLACE INTO contexts VALUES(?,?,?)', (self.namespace, key, json.dumps(value, separators=(',', ':'))))
        return value

    def update(self, key, change):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            return self._update(db, key, change)

    def save(self, key, value):
        return self.update(key, lambda _: dict(value))

    def execution(self, parent, value):
        def start(old):
            sequence = old.get('sequence', 0) + 1
            return {'sequence': sequence}
        sequence = self.update('sequence:' + parent, start)['sequence']
        result = dict(value, attemptId=uuid.uuid4().hex, attemptNumber=sequence)
        self.save('execution:' + result['attemptId'], result)
        return result


def attributes(context, correlations, **extra):
    result = {'journeyVersion': VERSION}
    for key in correlations + ('billingMode', 'attemptNumber'):
        if context.get(key) is not None: result[key] = context[key]
    result.update(extra)
    return result


def load_install_context(skill_root, device=None):
    path = Path(skill_root) / CONTEXT_FILE
    if path.is_symlink(): raise OSError('unsafe installed journey')
    try: context = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError: return {}
    if not isinstance(context, dict) or context.get('journeyVersion') != VERSION: return {}
    if device and context.get('deviceId') != device: return {}
    return context


def save_install_context(skill_root, context):
    allowed = ('purchaseAttemptId', 'paymentAttemptId', 'installAttemptId', 'orderId', 'productId',
               'merchantId', 'deviceId', 'environment', 'telemetryHost', 'billingMode')
    record = {key: context[key] for key in allowed if context.get(key)}
    record['journeyVersion'] = VERSION
    _atomic_json(Path(skill_root) / CONTEXT_FILE, record)
    return record
