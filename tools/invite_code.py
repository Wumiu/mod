"""One-click co-op invite token codec and local/VPN address discovery.

Eliminates manual ipconfig / separate IP + port + join-code copy-paste for both
LAN, virtual-LAN (Tailscale / ZeroTier / Radmin VPN), and FRP/public tunnels.
"""
import ipaddress
import re
import socket
from urllib.parse import urlparse

PREFIX = 'BR1:'
_CODE_CHARS = r'[A-Za-z0-9_=-]'
_CODE = _CODE_CHARS + '{8,256}'
_TOKEN_CODE = f'({_CODE})(?!{_CODE_CHARS})'
_TOKEN_RE = re.compile(r'BR1:([^\s#]+)#' + _TOKEN_CODE)
_TUNNEL_TOKEN_RE = re.compile(r'BR2:([^\s#]+)#([0-9a-f]{64})\.' + _TOKEN_CODE)
_COLON_TOKEN_RE = re.compile(r'BR1:(\[[^\]]+\]|[^:\s]+):(\d{1,5}):' + _TOKEN_CODE)
_URI_TOKEN_RE = re.compile(r'(?i:br1://)([^\s/]+)/' + _TOKEN_CODE)


def parse_endpoint(text, default_port=18773):
    """Parse 'host', 'host:port', '[ipv6]:port', or 'tcp://host:port' into (host, port)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('地址不能为空。')
    raw = text.strip()
    if '://' in raw:
        parsed = urlparse(raw)
        host = parsed.hostname
        port = parsed.port if parsed.port is not None else default_port
        if not host:
            raise ValueError('无法解析隧道地址：' + raw)
    elif raw.startswith('['):
        end = raw.find(']')
        if end <= 1:
            raise ValueError('IPv6 地址格式错误：' + raw)
        host = raw[1:end]
        rest = raw[end + 1:]
        if rest.startswith(':'):
            if not rest[1:].isdigit():
                raise ValueError('端口必须是 1 至 65535 的整数。')
            port = int(rest[1:])
        elif not rest:
            port = int(default_port)
        else:
            raise ValueError('地址格式错误：' + raw)
    elif raw.count(':') == 1:
        host_part, port_part = raw.rsplit(':', 1)
        host = host_part.strip()
        if not port_part.strip().isdigit():
            raise ValueError('端口必须是 1 至 65535 的整数。')
        port = int(port_part.strip())
    else:
        host = raw
        port = int(default_port)
    host = host.strip()
    if not host or any(ch.isspace() for ch in host):
        raise ValueError('主机地址包含非法空白字符。')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('端口必须在 1 至 65535 之间。')
    return host, port


def format_endpoint(host, port):
    host = str(host).strip()
    port = int(port)
    if ':' in host and not host.startswith('['):
        return f'[{host}]:{port}'
    return f'{host}:{port}'


def format_invite(host_or_endpoint, port, join_code):
    """Encode host/endpoint, port, and join_code into a single copyable token."""
    host, resolved_port = parse_endpoint(str(host_or_endpoint), default_port=int(port))
    code = str(join_code).strip()
    if not re.fullmatch(_CODE, code):
        raise ValueError('邀请码中的加入码须为 8 至 256 位，可使用英文字母、数字、下划线、连字符和等号。')
    return f'{PREFIX}{format_endpoint(host, resolved_port)}#{code}'


def format_tunnel_invite(endpoint, code, pin):
    """Bind the publicly advertised endpoint to this room's certificate."""
    from tools.frp_tunnel import public_address
    if not isinstance(pin, str) or not re.fullmatch('[0-9a-f]{64}', pin):
        raise ValueError('请先启动联机，等房间就绪后复制邀请码。')
    if not isinstance(code, str) or not re.fullmatch(_CODE, code):
        raise ValueError('加入码无效，请重新开房。')
    return f'BR2:{public_address(endpoint)}#{pin}.{code}'


def parse_invite(text, default_port=18773):
    """Extract {'host', 'port', 'join_code'} from an invite string or chat snippet."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('剪贴板或输入内容为空，未找到邀请码。')
    raw = text.strip()
    if 'BR2:' in raw:
        from tools.frp_tunnel import public_address
        matches = _TUNNEL_TOKEN_RE.findall(raw)
        if len(matches) != 1 or raw.count('BR2:') != 1:
            raise ValueError('请仅粘贴一个完整的 BR2 邀请码。')
        endpoint, pin, code = matches[0]
        host, port = parse_endpoint(public_address(endpoint))
        return {'host': host, 'port': port, 'join_code': code, 'tls_pin': pin}
    match = _TOKEN_RE.search(raw)
    if match:
        host, port = parse_endpoint(match.group(1), default_port=default_port)
        return {'host': host, 'port': port, 'join_code': match.group(2)}
    match_colon = _COLON_TOKEN_RE.search(raw)
    if match_colon:
        host, port = parse_endpoint(f'{match_colon.group(1)}:{match_colon.group(2)}', default_port=default_port)
        return {'host': host, 'port': port, 'join_code': match_colon.group(3)}
    match_uri = _URI_TOKEN_RE.search(raw)
    if match_uri:
        host, port = parse_endpoint(match_uri.group(1), default_port=default_port)
        return {'host': host, 'port': port, 'join_code': match_uri.group(2)}
    parts = [p for p in re.split(r'[\s,;|]+', raw) if p]
    if len(parts) == 2:
        host, port = parse_endpoint(parts[0], default_port=default_port)
        code = parts[1].strip()
        if re.fullmatch(_CODE, code):
            return {'host': host, 'port': port, 'join_code': code}
    raise ValueError('未识别到邀请码（格式示例：BR1:192.168.1.20:18773#加入码）。')


def classify_ipv4(ip_text):
    """Return (priority, label_suffix) for one local IPv4 address; None if unusable."""
    try:
        addr = ipaddress.IPv4Address(ip_text)
    except ipaddress.AddressValueError:
        return None
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return None
    first, second = int(ip_text.split('.')[0]), int(ip_text.split('.')[1])
    # Radmin VPN uses 26.0.0.0/8
    if first == 26:
        return (0, 'Radmin 异地组网')
    # Tailscale / CGNAT uses 100.64.0.0/10
    if first == 100 and 64 <= second <= 127:
        return (1, 'Tailscale 异地组网')
    # Standard LAN / ZeroTier ranges:
    if first == 192 and second == 168:
        return (2, '局域网 / ZeroTier')
    if first == 10:
        return (3, '局域网 / 组网')
    if first == 172 and 16 <= second <= 31:
        # 172.17..31 is frequently WSL/Hyper-V/Docker; rank after 192.168/10
        return (5, '虚拟网卡 / 局域网')
    if addr.is_global:
        return (4, '公网直连 IP')
    return (6, '本机网络')


def detect_local_addresses():
    """Return ordered list of {'ip': str, 'label': str} for Host UI selection."""
    seen = set()
    primary_ip = None
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(('10.255.255.255', 1))
            primary_ip = probe.getsockname()[0]
        finally:
            probe.close()
    except OSError:
        primary_ip = None

    candidates = []
    if primary_ip:
        seen.add(primary_ip)
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip = info[4][0]
            if ip:
                seen.add(ip)
    except OSError:
        pass

    for ip in seen:
        classified = classify_ipv4(ip)
        if classified is None:
            continue
        prio, tag = classified
        # Boost virtual-LAN gaming adapters (Radmin/Tailscale) first, then primary default-route LAN IP.
        if ip == primary_ip and prio >= 2:
            prio = 2
            tag = tag + '·默认'
        candidates.append((prio, ip, f'{ip}（{tag}）'))

    candidates.sort(key=lambda item: (item[0], item[1]))
    rows = [{'ip': ip, 'label': label} for _, ip, label in candidates]
    if not rows:
        rows.append({'ip': '127.0.0.1', 'label': '127.0.0.1（仅本机测试）'})
    return rows
