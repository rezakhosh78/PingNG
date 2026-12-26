import os
from ..log import show
from ..tls import hello_bytes, record_end, sni_span

DECOY_BYTES = 1200
LINE_END = b"\r\n"
HEAD_END = LINE_END + LINE_END
PAD_HEADER = b"X-Pad: "
PAD_LETTER = b"a"
STUN_BINDING_REQUEST = bytes.fromhex("0001")
STUN_NO_ATTRIBUTES = bytes.fromhex("0000")
STUN_MAGIC_COOKIE = bytes.fromhex("2112a442")
STUN_TRANSACTION_ID_BYTES = 12
H2_PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
H2_EMPTY_SETTINGS = bytes.fromhex("000000040000000000")
MASQUE_PATH = "/.well-known/masque/udp/1.1.1.1/443/"
WEBSOCKET_HEADERS = b"Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
MASQUE_HEADERS = b"Connection: Upgrade\r\nUpgrade: connect-udp\r\nCapsule-Protocol: ?1\r\n"

def cut_or_filled(what, own_length, n):
    if n < own_length:
        return f"{what} len={n} (the first {n} of its {own_length} bytes)"
    if n > own_length:
        return f"{what} len={n} ({own_length} bytes + {n - own_length} zero bytes)"
    return f"{what} len={n}"

class Shape:
    label = ""

    def own(self, a):
        return b""

    def build(self, n, a):
        return (self.own(a) + bytes(n))[:n]

    def describe(self, decoy, a):
        own = self.own(a)
        return cut_or_filled(f"{show(own)} ({self.label})", len(own), len(decoy))

class Noise(Shape):
    def __init__(self, label, data):
        self.label, self.data = label, data

    def own(self, a):
        return self.data

class OwnBytes(Shape):
    label = "your --noise bytes"

    def own(self, a):
        return bytes.fromhex(a.decoy_hex)

class Junk(Shape):
    def build(self, n, a):
        return os.urandom(n)

    def describe(self, decoy, a):
        return f"random bytes len={len(decoy)}"

class OtherHello(Shape):
    def build(self, n, a):
        return (hello_bytes(a.sni) + bytes(n))[:n]

    def describe(self, decoy, a):
        if sni_span(decoy):
            return cut_or_filled(f"ClientHello sni={a.sni}", record_end(decoy), len(decoy))
        return f"ClientHello for {a.sni} len={len(decoy)} (its first {len(decoy)} bytes, which end before the SNI)"

class Request(Shape):
    def __init__(self, verb, path, headers=b""):
        self.verb, self.path, self.headers = verb, path, headers

    def build(self, n, a):
        head = f"{self.verb} {self.path} HTTP/1.1\r\nHost: {a.sni}\r\n".encode() + self.headers + PAD_HEADER
        return (head + PAD_LETTER * max(0, n - len(head) - len(HEAD_END)) + HEAD_END)[:n]

    def describe(self, decoy, a):
        n = len(decoy)
        if decoy.endswith(HEAD_END):
            request_line = decoy.split(LINE_END)[0].decode()
            filler = len(decoy.split(PAD_HEADER)[1]) - len(HEAD_END)
            return f"HTTP '{request_line}' host={a.sni} len={n} pad={filler}"
        return f"HTTP {self.verb} host={a.sni} len={n} (too short for the whole request: {decoy.decode()!r})"

class STUN(Shape):
    def __init__(self):
        self.data = STUN_BINDING_REQUEST + STUN_NO_ATTRIBUTES + STUN_MAGIC_COOKIE + os.urandom(STUN_TRANSACTION_ID_BYTES)

    def own(self, a):
        return self.data

    def describe(self, decoy, a):
        return cut_or_filled(f"STUN Binding Request txid={self.data[-STUN_TRANSACTION_ID_BYTES:].hex()}", len(self.data), len(decoy))

SSH = Noise("noise-ssh", b"SSH-2.0-OpenSSH_9.7p1\r\n")
SIP = Noise("noise-sip", b"SIP/2.0\r\n")
HTTP_ANSWER = Noise("noise-http", b"HTTP/1.1 200 OK\r\n\r\n")
H2_OPENING = Noise("noise-h2", H2_PREFACE + H2_EMPTY_SETTINGS)
SOCKS = Noise("noise-socks", b"\x05\x00")
APPDATA = Noise("noise-appdata", bytes.fromhex("17030300100102030405060708090a0b0c0d0e0f10"))
