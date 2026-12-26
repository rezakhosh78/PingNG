import socket, struct, ssl
from ..log import clock, gap, packet, say
from ..net import mksock
from ..tls import HANDSHAKE_RECORD, RECORD_HEADER, cut_drawing, fake_sni_decoy, grow_hello, hello_end, hello_bytes, host_decoy, kind, record_end, seen_as, small_hello, sni_span, tls_record_split
from ..drop import BYTES_RECEIVED, RESET_ON_CLOSE, show_send, swap_send, tcp_info
from .base import Method
from .shapes import APPDATA, DECOY_BYTES, H2_OPENING, HTTP_ANSWER, MASQUE_HEADERS, MASQUE_PATH, SIP, SOCKS, SSH, STUN, WEBSOCKET_HEADERS, Junk, OtherHello, OwnBytes, Request

FIRST_CONNECTION_TIMEOUT = 4
FIRST_ANSWER_BYTES = 4096
BYTES_AFTER_NAME = 16

class Spoof(Method):
    group = "spoof"

class SwapDecoy(Spoof):
    decoy = True

    def send_unchanged(self, s, data):
        say('NOTE', f"no SNI extension in the first {len(data)} bytes: no decoy, sent unchanged")
        Method.send(self, s, data, None)

    def send_shape(self, s, data, a, shape):
        n = min(len(data) - 1, a.bytes or len(shape.own(a)) or DECOY_BYTES)
        decoy = shape.build(n, a)
        limited = f" (--bytes {a.bytes} asked, 1 of the {len(data)} bytes is kept for the send after the swap)" if a.bytes > n else ""
        say('BUILD', f"decoy {shape.describe(decoy, a)}")
        say('CUTS', f"cut after byte {n}{limited}: decoy = bytes 1-{n}, then {len(data) - n} bytes in one send: {cut_drawing(data, [n])}")
        swap_send(s, data[:n], decoy, a, data[n:], what=seen_as(data[:n]) if sni_span(data[:n]) else f"{kind(data)} bytes 1-{n}")

class ShapeDecoy(SwapDecoy):
    def send(self, s, data, a):
        self.send_shape(s, data, a, self.shape)

class NoiseDecoy(ShapeDecoy):
    alias = "noise"

class StunDecoy(SwapDecoy):
    alias = "noise"

    def send(self, s, data, a):
        self.send_shape(s, data, a, STUN())

class OwnNoiseDecoy(NoiseDecoy):
    takes_noise = True

    def arguments(self, a):
        return ["--noise", a.noise_raw]

class SniDecoy(SwapDecoy):
    def send(self, s, data, a):
        span = sni_span(data)
        if not span:
            return self.send_unchanged(s, data)
        original = data[span[0]:span[1]].decode("latin1")
        decoy, how = fake_sni_decoy(data, span, a.sni)
        if decoy is None:
            if getattr(a, 'health_list', None):
                raise OSError("decoy does not fit the TLS hello")
            say('NOTE', f"no same-length ClientHello for {a.sni} ({how}): using hostname fallback")
            return NAME_FALLBACK.send(s, data, a)
        say("SNI BUILD", f"original={original} decoy={a.sni} status=ready strategy={self.name}", always=True)
        self.swap(s, data, a, span, decoy, how)

    def swap(self, s, data, a, span, decoy, how):
        name_end = span[1]
        say('BUILD', f"decoy ClientHello bytes 1-{name_end} sni={a.sni} len={name_end}", under=[how])
        say('CUTS', f"cut after byte {name_end} (end of the SNI): decoy = bytes 1-{name_end}, then {len(data) - name_end} bytes in one send: {cut_drawing(data, [name_end])}")
        swap_send(s, data[:name_end], decoy, a, data[name_end:])

class SniRecordDecoy(SniDecoy):
    def swap(self, s, data, a, span, decoy, how):
        name_end = span[1]
        end = record_end(data)
        whole = len(data) >= end >= hello_end(data)
        cut = name_end + BYTES_AFTER_NAME if name_end + BYTES_AFTER_NAME < end else (span[0] + name_end) // 2
        framed = tls_record_split(data, cut) if whole else None
        one_record = grow_hello(decoy + data[name_end:end], name_end, RECORD_HEADER) if framed else None
        if one_record is None:
            why = "its extensions do not end where their length field says" if whole else "it is not whole in one TLS record"
            say('NOTE', f"no one-record decoy for this ClientHello ({why}): continuing as spoof-sni")
            return super().swap(s, data, a, span, decoy, how)
        n = len(one_record)
        # Leave a matching final byte for the normal write when no tail exists.
        if len(framed) == n and framed[-1] == one_record[-1]:
            n -= 1
            one_record = one_record[:n]
        rest = f", then {len(framed) - n} bytes in one send" if len(framed) > n else ""
        original = data[span[0]:span[1]].decode("latin1")
        say("SNI BUILD", f"original={original} decoy={a.sni} status=ready strategy={self.name} framing=one-record", always=True)
        say('BUILD', f"decoy ClientHello sni={a.sni} len={n}, one TLS record", under=[how, f"a {RECORD_HEADER}-byte filler extension after the SNI extension"])
        say('FRAME', f"real ClientHello as 2 TLS records: bytes 1-{cut} and {cut + 1}-{n}")
        say('CUTS', f"TLS record cut after byte {cut} ({f'{BYTES_AFTER_NAME} bytes after the SNI' if cut > name_end else 'inside the SNI'}): {cut_drawing(data, [cut])}; decoy = bytes 1-{n}{rest}")
        swap_send(s, framed[:n], one_record, a, framed[n:])

class HelloDecoy(SniRecordDecoy):
    def send(self, s, data, a):
        if not sni_span(data):
            return self.send_unchanged(s, data)
        try:
            decoy = small_hello(a.sni, False)
        except (ssl.SSLError, ValueError, UnicodeError):
            return super().send(s, data, a)
        framed = tls_record_split(data, len(decoy))
        if framed is None:
            # Select the fallback before sending anything. Never retry a write.
            return super().send(s, data, a)
        n = len(decoy)
        records_end = record_end(data) + RECORD_HEADER
        span = sni_span(data)
        original = data[span[0]:span[1]].decode("latin1") if span else "unavailable"
        say("SNI BUILD", f"original={original} decoy={a.sni} status=ready strategy={self.name} framing=two-record", always=True)
        say('BUILD', f"decoy ClientHello sni={a.sni} len={n}")
        say('FRAME', f"real ClientHello as 2 TLS records: bytes 1-{n} and {n + 1}-{records_end}")
        say('CUTS', f"cut after byte {n}: decoy = TLS record 1 of 2, then {len(framed) - n} bytes in one send: {cut_drawing(data, [n])}")
        swap_send(s, framed[:n], decoy, a, framed[n:])

class NameDecoy(SwapDecoy):
    def send(self, s, data, a):
        span = sni_span(data)
        if not span:
            return self.send_unchanged(s, data)
        start, end = span
        decoy = host_decoy(end - start, a.sni)
        if decoy == a.sni.encode():
            origin = "the whitelisted name"
        elif decoy.endswith(b"." + a.sni.encode()):
            origin = f"a random subdomain of {a.sni}"
        else:
            origin = f"random letters, NOT a whitelisted name: {a.sni} has {len(a.sni)} bytes, the name {end - start}"
        say("SNI BUILD", f"original={data[start:end].decode('latin1')} decoy={decoy.decode('latin1')} status=ready strategy={self.name}", always=True)
        say('BUILD', f"decoy name={decoy.decode()} len={end - start}", under=[origin])
        say('CUTS', f"cuts after bytes {start} and {end}: {cut_drawing(data, [start, end])}; decoy = bytes {start + 1}-{end}, then {len(data) - end} bytes in one send")
        at = clock()
        s.sendall(data[:start])
        show_send(s, at, 0, start, f"{kind(data)} bytes 1-{start}, up to the SNI")
        swap_send(s, data[start:end], decoy, a, data[end:], start, f"SNI {data[start:end].decode('latin1')}")

NAME_FALLBACK = NameDecoy("spoof-name", "hostname fallback")

class PortDecoy(Spoof):
    whole = True
    on_second_hello = "sent unchanged, the method acts on the first connection only"

    def prepare(self, s, ip, port, a):
        hello = hello_bytes(a.sni, False)
        first = mksock()
        first.settimeout(FIRST_CONNECTION_TIMEOUT)
        first.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        first.bind(('', 0))
        local_port = first.getsockname()[1]
        fd = first.fileno()
        try:
            first.connect((ip, port))
            connected_at = sent_at = clock()
            first.sendall(hello)
            local, ttl, ack = first.getsockname(), first.getsockopt(socket.IPPROTO_IP, socket.IP_TTL), tcp_info(first, BYTES_RECEIVED) + 1
            try:
                answer = f"recv(fd {fd}) = {len(first.recv(FIRST_ANSWER_BYTES))}"
            except OSError as e:
                answer = f"recv(fd {fd}): {e}"
            first.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, RESET_ON_CLOSE)
        finally:
            first.close()
        closed_at = clock()
        say('TCP', f"first connection: bind(fd {fd}) = port {local_port}, connect(fd {fd}) = 0", at=connected_at)
        say('SEND', f"send(fd {fd}, {len(hello)}) = {len(hello)}", at=sent_at, packets=[packet(local, (ip, port), 0, len(hello), ttl, seen_as(hello), ack)])
        say('TCP', f"{answer}; setsockopt(fd {fd}, SO_LINGER, on, 0 s), close(fd {fd}): RST", at=closed_at)
        gap()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('', local_port))

    def connected_note(self, a):
        return ", SO_REUSEADDR, bind to the port of the first connection"

METHODS = [
    ShapeDecoy("spoof-get", f"sends a decoy HTTP GET for WHITELISTED_DOMAIN, padded to {DECOY_BYTES} bytes (--bytes)", shape=Request("GET", "/")),
    ShapeDecoy("spoof-post", f"sends a decoy HTTP POST for WHITELISTED_DOMAIN, padded to {DECOY_BYTES} bytes (--bytes)", shape=Request("POST", "/api")),
    ShapeDecoy("spoof-ws", f"sends a decoy WebSocket upgrade (GET, Upgrade: websocket) for WHITELISTED_DOMAIN, padded to {DECOY_BYTES} bytes (--bytes)", shape=Request("GET", "/", WEBSOCKET_HEADERS)),
    ShapeDecoy("spoof-masque", f"sends a decoy MASQUE request (GET, Upgrade: connect-udp) for WHITELISTED_DOMAIN, padded to {DECOY_BYTES} bytes (--bytes)", shape=Request("GET", MASQUE_PATH, MASQUE_HEADERS)),
    ShapeDecoy("spoof-tls", f"sends a decoy ClientHello for WHITELISTED_DOMAIN, cut to {DECOY_BYTES} bytes (--bytes)", shape=OtherHello()),
    SniDecoy("spoof-sni",
        "sends the ClientHello up to the SNI end, renamed to WHITELISTED_DOMAIN, as a decoy"),
    SniRecordDecoy("spoof-sni-record",
        f"sends the whole ClientHello renamed to WHITELISTED_DOMAIN as a decoy, the real one as two TLS records cut {BYTES_AFTER_NAME} bytes after the SNI"),
    HelloDecoy("spoof-ClientHello",
        "sends a small ClientHello for WHITELISTED_DOMAIN as a decoy, the real one as two TLS records, the first as long as the decoy"),
    NameDecoy("spoof-name",
        "sends a same-length decoy for the SNI name only: WHITELISTED_DOMAIN, a random subdomain or random letters"),
    PortDecoy("spoof-port", "sends a ClientHello for WHITELISTED_DOMAIN, resets, then reconnects from the same local port"),
    NoiseDecoy("noise-ssh", f"sends the decoy line {SSH.data.decode().strip()}", shape=SSH),
    NoiseDecoy("noise-sip", f"sends the decoy SIP line {SIP.data.decode().strip()}", shape=SIP),
    NoiseDecoy("noise-http", f"sends the decoy {HTTP_ANSWER.data.decode().strip()} with no headers", shape=HTTP_ANSWER),
    NoiseDecoy("noise-h2", "sends the decoy HTTP/2 preface PRI * HTTP/2.0 and an empty SETTINGS frame", shape=H2_OPENING),
    NoiseDecoy("noise-socks", f"sends the decoy SOCKS5 reply {SOCKS.data.hex(' ')}", shape=SOCKS),
    NoiseDecoy("noise-appdata", f"sends a decoy {len(APPDATA.data)}-byte TLS application data record", shape=APPDATA),
    StunDecoy("noise-stun", "sends a decoy STUN Binding Request"),
    NoiseDecoy("noise-junk", f"sends {DECOY_BYTES} random decoy bytes (--bytes)", shape=Junk()),
    OwnNoiseDecoy("noise-custom", "sends your --noise bytes as a decoy (--bytes cuts or zero-pads)", shape=OwnBytes()),
]
