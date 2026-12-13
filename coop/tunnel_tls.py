"""Pinned per-room TLS for the game's TCP tunnel. Only a host needs cryptography."""
import hashlib
import hmac
from pathlib import Path
import re
import select
import socket
import ssl
import tempfile
import threading
import time

PIN = re.compile(r'[0-9a-f]{64}')


def new_room():
    """Make an ephemeral certificate in memory. Only its SHA-256 goes into the invitation."""
    from datetime import datetime, timedelta, timezone
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError as exc:
        raise RuntimeError('FRP 房主需要 cryptography，请执行 python -m pip install -r requirements-friend.txt') from exc

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Blood Root co-op')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=2)).sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # load_cert_chain requires a pathname. Nothing is stored in the game folder.
    with tempfile.TemporaryDirectory(prefix='br-room-') as tmp:
        pem = Path(tmp) / 'room.pem'
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        context.load_cert_chain(str(pem))
    return context, cert.fingerprint(hashes.SHA256()).hex()


def connect(stream, pin):
    if not isinstance(pin, str) or not PIN.fullmatch(pin):
        raise ValueError('房间指纹格式错误，请重新粘贴完整 BR2 邀请码。')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # The relay's DNS name does not identify the room. Authenticate the exact
    # leaf certificate in the private invite BEFORE sending any game messages.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    secured = context.wrap_socket(stream)
    try:
        actual = hashlib.sha256(secured.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(pin, actual):
            raise ValueError('房间指纹不匹配。房主可能已重新开房，请索取新的 BR2 邀请码。')
        return RoomStream(secured)
    except Exception:
        secured.close()
        raise


class RoomStream:
    """Serialize access to one SSL object without making send wait for an idle reader."""
    def __init__(self, stream):
        self._socket = stream
        self._lock = threading.Lock()
        self._timeout = stream.gettimeout()
        self._socket.setblocking(False)

    def settimeout(self, seconds):
        self._timeout = seconds

    def setsockopt(self, *args):
        self._socket.setsockopt(*args)

    def shutdown(self, how):
        with self._lock:
            self._socket.shutdown(how)

    def close(self):
        with self._lock:
            self._socket.close()

    def _io(self, op, data, deadline):
        while True:
            with self._lock:
                try:
                    return op(data)
                except ssl.SSLWantReadError:
                    read = True
                except ssl.SSLWantWriteError:
                    read = False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout('FRP 连接超时')
            if read:
                select.select([self._socket], [], [], remaining)
            else:
                select.select([], [self._socket], [], remaining)

    def recv(self, size):
        return self._io(self._socket.recv, size, time.monotonic() + self._timeout)

    def sendall(self, payload):
        # The .25 s polling timeout is for reads. Preparation may legitimately
        # take several seconds for a large map on a 10 Mibit/s relay.
        deadline = time.monotonic() + max(15.0, self._timeout)
        view = memoryview(payload)
        while view:
            n = self._io(self._socket.send, view[:65536], deadline)
            if not n:
                raise ConnectionError('FRP 连接已关闭')
            view = view[n:]
