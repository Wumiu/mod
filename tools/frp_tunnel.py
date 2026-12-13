"""Sakura FRP TCP endpoint selection and a disposable, game-free loopback check."""
import ipaddress
import re
import secrets
import socket
import time

from tools.invite_code import format_endpoint, parse_endpoint

LISTEN = '127.0.0.1'
DEFAULT_PORT = 18773
_LABEL = re.compile(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?')
_ADDRESSES = re.compile(r'>>\s*([^<>\s]+)\s*<<')


def local_port(value):
    text = str(value).strip()
    if not re.fullmatch(r'[0-9]{1,5}', text) or not 1 <= int(text) <= 65535:
        raise ValueError('本地端口必须是 1 到 65535 之间的整数。')
    return int(text)


def public_address(text):
    """Accept one explicit TCP host:port only. Never retain launcher logs."""
    raw = str(text).strip()
    if raw.lower().startswith('tcp://'):
        raw = raw[6:]
    if not re.fullmatch(r'(?:\[[0-9a-fA-F:.]+\]|[^:/@\s#?]+):[0-9]{1,5}', raw):
        raise ValueError('请填写隧道的公网域名和端口，例如 example.org:17318。')
    host, port = parse_endpoint(raw)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if (len(host) > 253 or re.fullmatch(r'[0-9.]+', host)
                or not all(_LABEL.fullmatch(part) for part in host.split('.'))):
            raise ValueError('隧道域名格式有误。') from None
    else:
        if ip.is_unspecified or ip.is_multicast:
            raise ValueError('请填写可以连接的隧道地址。')
    return format_endpoint(host.lower(), port)


def extract_address(clipboard):
    """Prefer the recommended domain over the IP fallback in Sakura startup logs."""
    if not isinstance(clipboard, str) or not clipboard.strip() or len(clipboard) > 128 * 1024:
        raise ValueError('请复制一条 TCP 隧道的公网地址或启动成功信息。')
    matches = _ADDRESSES.findall(clipboard)
    if not matches:
        return public_address(clipboard)
    addresses = set()
    domains = set()
    for raw in matches:
        try:
            address = public_address(raw)
        except ValueError:
            continue
        addresses.add(address)
        try:
            ipaddress.ip_address(parse_endpoint(address)[0])
        except ValueError:
            domains.add(address)
    choices = domains or addresses
    if len(choices) != 1:
        raise ValueError('请只复制一条 TCP 隧道的域名和端口。')
    return next(iter(choices))


def check_tunnel(port, endpoint, timeout=6.0):
    """Test the entire route back to this machine, not just an open relay port.

    Send the random check value ONLY from our disposable loopback listener.
    A different service accepting the public connection receives no game data.
    """
    port = local_port(port)
    address = public_address(endpoint)
    host, remote_port = parse_endpoint(address)
    expected = secrets.token_bytes(32)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind((LISTEN, port))
            listener.listen(1)
        except OSError as exc:
            raise ValueError(f'无法监听 {LISTEN}:{port}。请关闭占用该端口的旧房间后再测试。') from exc
        start = time.monotonic()
        def remaining():
            left = timeout - (time.monotonic() - start)
            if left <= 0:
                raise socket.timeout('隧道回环超时')
            return left
        def receive(stream):
            data = bytearray()
            while len(data) < len(expected):
                stream.settimeout(remaining())
                part = stream.recv(len(expected) - len(data))
                if not part:
                    break
                data.extend(part)
            if not secrets.compare_digest(expected, data):
                raise ValueError('隧道未返回本次校验数据，请检查转发目标。')
        try:
            with socket.create_connection((host, remote_port), timeout=remaining()) as client:
                listener.settimeout(remaining())
                local, _ = listener.accept()
                with local:
                    local.settimeout(remaining())
                    local.sendall(expected)
                    receive(client)
                    client.sendall(expected)
                    receive(local)
        except OSError as exc:
            raise ValueError(f'未验证 {address} 回到 {LISTEN}:{port}。请确认本机 Sakura FRP 已启动对应 TCP 隧道且映射正确。') from exc
    return f'双向测试通过，{address} → {LISTEN}:{port}。现在可以启动主机。'
