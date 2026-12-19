"""Single-owner account and durable opaque browser sessions."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
import secrets

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from script_engine.errors import EngineError
from .db import now


SESSION_COOKIE = 'script_session'
REMEMBER_SECONDS = 30 * 24 * 60 * 60
BROWSER_SECONDS = 12 * 60 * 60
ATTEMPT_WINDOW = timedelta(minutes=5)
MAX_FAILURES = 5


def fail(code):
    raise EngineError(code, 'Account request rejected.')


def validate(username, password):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{3,64}', username):
        fail('invalid_username')
    if not 12 <= len(password) <= 128 or not password.strip():
        fail('invalid_password')


def password_hash(password):
    return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3,
                    lanes=2, memory_cost=65536).derive_phc_encoded(password.encode('utf8'))


def verify(password, encoded):
    try:
        Argon2id.verify_phc_encoded(password.encode('utf8'), encoded)
        return True
    except (InvalidKey, ValueError):
        return False


def digest(token):
    return sha256(token.encode('utf8')).hexdigest()


def audit(connection, code):
    connection.execute('INSERT INTO auth_events(timestamp,code) VALUES(?,?)', (now(), code))


class Accounts:
    def __init__(self, database):
        self.db = database
        # Unknown usernames and absent accounts use an equivalent hash check.
        self.dummy_hash = password_hash(secrets.token_urlsafe(32))

    def status(self):
        with self.db.transaction() as c:
            return {
                'initialized': c.execute('SELECT 1 FROM owner_account').fetchone() is not None,
                'legacy_required': bool(c.execute('SELECT legacy_required FROM auth_state WHERE id=1').fetchone()[0]),
            }

    def setup(self, username, password, confirmation):
        validate(username, password)
        if password != confirmation:
            fail('password_mismatch')
        encoded = password_hash(password)
        with self.db.transaction(True) as c:
            if c.execute('SELECT 1 FROM owner_account').fetchone():
                fail('account_initialized')
            if c.execute('SELECT legacy_required FROM auth_state WHERE id=1').fetchone()[0]:
                fail('setup_unavailable')
            c.execute('INSERT INTO owner_account VALUES(1,?,?)', (username, encoded))
            c.execute('DELETE FROM sessions')
            audit(c, 'account_created')

    def attempt(self, connection, username, password):
        state = connection.execute('SELECT failures,window_start FROM auth_state WHERE id=1').fetchone()
        current = datetime.now(timezone.utc)
        start = datetime.fromisoformat(state['window_start']) if state['window_start'] else current
        failures = state['failures']
        if current - start >= ATTEMPT_WINDOW or state['window_start'] is None:
            start, failures = current, 0
        if failures >= MAX_FAILURES:
            return 'rate_limited'
        row = connection.execute('SELECT username,password_hash FROM owner_account').fetchone()
        matches = verify(password, row['password_hash'] if row else self.dummy_hash)
        if not row or not matches or (username is not None and username != row['username']):
            connection.execute('UPDATE auth_state SET failures=?,window_start=? WHERE id=1',
                               (failures+1, start.isoformat()))
            audit(connection, 'authentication_failed')
            return 'invalid_credentials'
        connection.execute('UPDATE auth_state SET failures=0,window_start=NULL WHERE id=1')
        return None

    def login(self, username, password, remember, previous=None):
        with self.db.transaction(True) as c:
            error = self.attempt(c, username, password)
            if not error:
                token = secrets.token_urlsafe(32)
                seconds = REMEMBER_SECONDS if remember else BROWSER_SECONDS
                expiry = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
                c.execute('DELETE FROM sessions WHERE expiry<=?', (now(),))
                if previous:
                    c.execute('DELETE FROM sessions WHERE digest=? AND kind=\'browser\'', (digest(previous),))
                c.execute('INSERT INTO sessions(digest,expiry,kind) VALUES(?,?,\'browser\')', (digest(token), expiry))
                audit(c, 'login_success')
        if error:
            fail(error)
        return token, seconds

    def check(self, token):
        if not token or len(token) > 256:
            fail('authentication_required')
        hashed = digest(token)
        with self.db.transaction() as c:
            if not c.execute("SELECT 1 FROM sessions WHERE digest=? AND expiry>? AND kind='browser'", (hashed, now())).fetchone():
                fail('authentication_required')
        return hashed

    def username(self):
        with self.db.transaction() as c:
            row = c.execute('SELECT username FROM owner_account').fetchone()
            if row is None:
                fail('setup_unavailable')
            return row['username']

    def change(self, actor, current_password, username, password, confirmation):
        if password is not None and password != confirmation:
            fail('password_mismatch')
        if username is None and password is None:
            fail('invalid_request')
        with self.db.transaction(True) as c:
            if not c.execute("SELECT 1 FROM sessions WHERE digest=? AND expiry>? AND kind='browser'", (actor, now())).fetchone():
                fail('authentication_required')
            error = self.attempt(c, None, current_password)
            if not error:
                row = c.execute('SELECT username,password_hash FROM owner_account').fetchone()
                name = username if username is not None else row['username']
                validate(name, password if password is not None else current_password)
                encoded = password_hash(password) if password is not None else row['password_hash']
                c.execute('UPDATE owner_account SET username=?,password_hash=? WHERE id=1', (name, encoded))
                c.execute('DELETE FROM sessions')
                audit(c, 'account_changed')
        if error:
            fail(error)

    def recover(self, username, password, confirmation):
        """Host-only recovery, called by the offline maintenance CLI."""
        validate(username, password)
        if password != confirmation:
            fail('password_mismatch')
        encoded = password_hash(password)
        with self.db.transaction(True) as c:
            c.execute('INSERT INTO owner_account VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET username=excluded.username,password_hash=excluded.password_hash', (username,encoded))
            c.execute('DELETE FROM sessions')
            c.execute('UPDATE auth_state SET failures=0,window_start=NULL WHERE id=1')
            audit(c, 'account_recovered')

    def revoke(self, actor):
        with self.db.transaction(True) as c:
            c.execute('DELETE FROM sessions WHERE digest=?', (actor,))
            audit(c, 'logout')
