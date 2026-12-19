"""Owner credentials, encrypted provider secrets and outbound endpoint policy."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import hmac
import ipaddress
import os
import secrets
import socket

from cryptography.fernet import Fernet, InvalidToken
from script_engine.errors import EngineError, ErrorCode
from script_engine.providers import ProviderKind, _BASES
from script_engine.transport import HttpTransport
from .db import now


def secret_setting(name):
    value = os.environ.get(name)
    filename = os.environ.get(name + '_FILE')
    if value and filename:
        raise ValueError('Configure one secret source')
    return Path(filename).read_text(encoding='utf8').strip() if filename else value


@dataclass(frozen=True, repr=False)
class Config:
    directory: Path
    encryption_key: str
    owner_token: str | None = None
    input_roots: tuple[Path, ...] = ()
    output_roots: tuple[Path, ...] = ()
    allowed_endpoints: tuple[str, ...] = ()
    inference_enabled: bool = False
    integration_endpoints: tuple[str, ...] = ()
    sonarr_webhook_token: str | None = None
    radarr_webhook_token: str | None = None
    allow_local_setup: bool = False

    def __post_init__(self):
        Fernet(self.encryption_key.encode('ascii'))
        if self.owner_token is not None and (not 32 <= len(self.owner_token) <= 256 or not self.owner_token.isascii()):
            raise ValueError('Owner token must contain at least 32 ASCII characters')
        if self.encryption_key == self.owner_token:
            raise ValueError('Owner token and vault key must be independent')
        for token in (self.sonarr_webhook_token,self.radarr_webhook_token):
            if token is not None and (not 32<=len(token)<=256 or not token.isascii() or token in (self.owner_token,self.encryption_key)):
                raise ValueError('Webhook token must be an independent high-entropy secret')
        if self.sonarr_webhook_token and self.sonarr_webhook_token==self.radarr_webhook_token:
            raise ValueError('Webhook tokens must be independent')

    @classmethod
    def from_env(cls):
        def roots(name):
            return tuple(Path(value) for value in os.environ.get(name, '').split(os.pathsep) if value)
        key = secret_setting('SCRIPT_ENCRYPTION_KEY')
        token = secret_setting('SCRIPT_OWNER_TOKEN')
        if not key:
            if os.environ.get('SCRIPT_MANAGED_VAULT')!='1':
                raise ValueError('Vault key is required')
            from .db import Database
            directory=Database(Path(os.environ['SCRIPT_DATA_DIR'])).directory
            path=directory/'vault.key'
            if not path.exists():
                if (directory/'script.sqlite3').exists():
                    raise ValueError('Existing database requires its original vault key')
                try:
                    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                    with os.fdopen(fd,'wb') as f:
                        f.write(Fernet.generate_key());f.flush();os.fsync(f.fileno())
                except FileExistsError:
                    pass
            if path.is_symlink() or (os.name!='nt' and path.stat().st_mode&0o077):
                raise ValueError('Vault key must be private')
            key=path.read_text(encoding='ascii').strip()
        return cls(Path(os.environ.get('SCRIPT_DATA_DIR', Path.home() / '.script-data')), key, token,
                   roots('SCRIPT_INPUT_ROOTS'), roots('SCRIPT_OUTPUT_ROOTS'),
                   tuple(x.rstrip('/') for x in os.environ.get('SCRIPT_ALLOWED_ENDPOINTS', '').split(',') if x),
                   os.environ.get('SCRIPT_ALLOW_INFERENCE') == '1',
                   tuple(x.rstrip('/') for x in os.environ.get('SCRIPT_INTEGRATION_ENDPOINTS','').split(',') if x),
                   secret_setting('SCRIPT_SONARR_WEBHOOK_TOKEN'),secret_setting('SCRIPT_RADARR_WEBHOOK_TOKEN'),
                   os.environ.get('SCRIPT_ALLOW_LOCAL_SETUP')=='1')


class Vault:
    def __init__(self, database, key):
        self.db = database
        self.cipher = Fernet(key.encode('ascii'))

    def add(self, connection, provider_id, secret):
        if not 1 <= len(secret) <= 4000 or any(not 32 < ord(c) < 127 for c in secret):
            raise EngineError(ErrorCode.CONFIGURATION, 'Invalid credential format.')
        ref = uuid4().hex
        # Bind the encrypted plaintext to its opaque reference and provider.
        value = self.cipher.encrypt(f'{ref}:{provider_id}:{secret}'.encode('ascii'))
        connection.execute('INSERT INTO credentials VALUES (?,?,?)', (ref, provider_id, value))
        return ref

    def resolve(self, reference):
        with self.db.transaction() as connection:
            row = connection.execute('SELECT provider_id,ciphertext FROM credentials WHERE id=?', (reference,)).fetchone()
        if row is None:
            return None
        try:
            prefix = f'{reference}:{row[0]}:'
            plaintext = self.cipher.decrypt(row[1]).decode('ascii')
            if plaintext.startswith(prefix):
                return plaintext[len(prefix):]
        except (InvalidToken, UnicodeError):
            pass
        raise EngineError(ErrorCode.AUTHENTICATION, 'Credential cannot be decrypted.')


class Sessions:
    def __init__(self, database, owner_token):
        self.db = database
        self.owner_token = owner_token

    def digest(self,token):
        return hmac.new(self.owner_token.encode('utf8'),token.encode('utf8'),sha256).hexdigest()

    def create(self, token):
        if not self.owner_token or not hmac.compare_digest(token.encode('utf8'), self.owner_token.encode('utf8')):
            raise EngineError('authentication_required', 'Authentication required.')
        session = secrets.token_urlsafe(32)
        expiry = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
        with self.db.transaction(True) as connection:
            if connection.execute('SELECT 1 FROM owner_account').fetchone():
                raise EngineError('authentication_required', 'Authentication required.')
            connection.execute('DELETE FROM sessions WHERE expiry<=?', (now(),))
            connection.execute('INSERT INTO sessions(digest,expiry,kind) VALUES (?,?,?)', (self.digest(session), expiry,'legacy'))
        return {'token': session, 'expires_at': expiry}

    def check(self, token):
        if not self.owner_token:
            raise EngineError('authentication_required', 'Authentication required.')
        with self.db.transaction() as connection:
            row = connection.execute("SELECT 1 FROM sessions WHERE digest=? AND expiry>? AND kind='legacy' AND NOT EXISTS(SELECT 1 FROM owner_account)", (self.digest(token), now())).fetchone()
        if row is None:
            raise EngineError('authentication_required', 'Authentication required.')
        return self.digest(token)

    def revoke(self, digest):
        with self.db.transaction(True) as connection:
            connection.execute('DELETE FROM sessions WHERE digest=?', (digest,))


LOCAL_NETWORKS = tuple(ipaddress.ip_network(value) for value in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','fc00::/7'))


def local_address(address):
    return address is not None and (address.is_loopback or any(address in net for net in LOCAL_NETWORKS if address.version==net.version))


def validate_endpoint(config, allowed):
    endpoint = config.endpoint
    parsed = urlsplit(endpoint)
    if '%' in endpoint or '@' in endpoint or not parsed.hostname or not parsed.hostname.isascii():
        raise EngineError(ErrorCode.CONFIGURATION, 'Unsafe provider endpoint.')
    if config.kind not in (ProviderKind.CUSTOM, ProviderKind.OLLAMA):
        return
    default_ollama = config.kind == ProviderKind.OLLAMA and endpoint == _BASES[ProviderKind.OLLAMA]
    if endpoint not in allowed and not default_ollama:
        raise EngineError(ErrorCode.CONFIGURATION, 'Custom endpoint requires server authorization.')
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    local = local_address(address)
    if address is not None and not local and (not address.is_global or address.is_multicast or address.is_reserved):
        raise EngineError(ErrorCode.CONFIGURATION, 'Unsafe provider network address.')
    if config.kind == ProviderKind.OLLAMA and not local:
        raise EngineError(ErrorCode.CONFIGURATION, 'Ollama requires an explicitly trusted local IP.')
    if parsed.scheme == 'http' and (not local or config.credential_ref and not address.is_loopback):
        raise EngineError(ErrorCode.CONFIGURATION, 'Unsafe unencrypted provider endpoint.')


def guarded_transport(config, allowed):
    validate_endpoint(config, allowed)
    base = urlsplit(config.endpoint)
    try:
        literal = ipaddress.ip_address(base.hostname)
    except ValueError:
        literal = None
    local_allowed = local_address(literal) and config.kind in (ProviderKind.CUSTOM, ProviderKind.OLLAMA)

    def connect(address, timeout, source_address=None):
        host, port = address
        if host != base.hostname or port != (base.port or (443 if base.scheme == 'https' else 80)):
            raise EngineError(ErrorCode.CONFIGURATION, 'Unexpected outbound destination.')
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        for answer in answers:
            ip = ipaddress.ip_address(answer[4][0])
            if not ip.is_global and not (local_allowed and ip == literal):
                raise EngineError(ErrorCode.CONFIGURATION, 'Unsafe provider network address.')
            if ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_reserved and not (local_allowed and ip.is_loopback):
                raise EngineError(ErrorCode.CONFIGURATION, 'Unsafe provider network address.')
        # Connect directly to a validated sockaddr; TLS still verifies the original host.
        for family, kind, proto, _, sockaddr in answers:
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sockaddr)
                return sock
            except OSError:
                sock.close()
        raise OSError('Provider connection failed')

    return HttpTransport(connector=connect)
