import errno, socket, ssl
from .log import BLOCKED, ERROR, die, settings

REACH_TIMEOUT = 6
CONNECTING = "while connecting"
CLOSED = "closed"
NO_ROUTE = (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN)
REFUSED_BY_SYSTEM = (errno.EACCES, errno.EPERM)
SHOWN_CERT_ERROR = 60
SHOWN_TLS_ERROR = 30
SHOWN_OTHER_ERROR = 160

class DecoyReached(OSError):
    pass

def mksock(kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_INET, kind)
    if settings.iface:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, settings.iface.encode())
    return s

def explain(e, stage):
    if isinstance(e, DecoyReached):
        return (ERROR, str(e))
    if isinstance(e, ConnectionResetError):
        return (BLOCKED, f"connection reset {stage}")
    if isinstance(e, ConnectionRefusedError):
        return (ERROR, "connection refused: nothing is listening on that port")
    if isinstance(e, socket.timeout):
        wrong_iface = f"; or {settings.iface} is not the interface that reaches this address" if settings.iface else ""
        return (BLOCKED, f"timeout {stage}" + (f" (IP blocked, port closed, or this source port is in the firewall's block cache{wrong_iface})" if stage == CONNECTING else ""))
    if isinstance(e, ssl.SSLCertVerificationError):
        return (ERROR, f"certificate check failed: {(getattr(e, 'verify_message', '') or str(e))[:SHOWN_CERT_ERROR]}; use --insecure for a lab server")
    if isinstance(e, ssl.SSLError):
        return (BLOCKED, f"non-TLS reply {stage}: a forged page from the firewall, or a decoy reached the server ({(e.reason or '?')[:SHOWN_TLS_ERROR]})")
    if isinstance(e, ConnectionError):
        return (BLOCKED, f"connection closed by the other side {stage}")
    if isinstance(e, OSError) and e.errno in NO_ROUTE:
        return (ERROR, "no route to the server; is the network up?")
    if isinstance(e, OSError) and e.errno in REFUSED_BY_SYSTEM:
        return (ERROR, f"the system refused the operation ({e.strerror}); a local firewall or sandbox may forbid it")
    return (ERROR, f"{type(e).__name__}: {(getattr(e, 'strerror', None) or str(e))[:SHOWN_OTHER_ERROR]}")

def check_reach(ip, port):
    try:
        s = mksock()
        s.settimeout(REACH_TIMEOUT)
        try:
            s.connect((ip, port))
        finally:
            s.close()
    except OSError as e:
        die(f"cannot connect to {ip}:{port}: {explain(e, CONNECTING)[1]}", "no method can help when the server itself cannot be reached: check --ip and --port, or try another address of the same server or CDN")
