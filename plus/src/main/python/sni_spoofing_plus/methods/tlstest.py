import os, re, socket, ssl, time
from ..log import BLOCKED, ERROR, PASS, clock, gap, say, start_clock
from ..net import CLOSED, CONNECTING, explain
from ..tls import make_hello, records_summary, sni_span
from .shapes import H2_EMPTY_SETTINGS, H2_PREFACE
from ..drop import show_kernel, show_last_send

RECV_BYTES = 16384
ANSWER_READ_BYTES = 65536
ANSWER_LIMIT = 2000000
UPLOAD_PIECE = 16384
SHOWN_STATUS = 40
LINE_END = b"\r\n"
HEAD_END = b"\r\n\r\n"

CHUNKED_END = re.compile(rb"(?:^|\r\n)0(?:;[^\r\n]*)?\r\n(?:[^\r\n]+\r\n)*\r\n$")
NO_BODY_STATUS = re.compile(rb"HTTP/\d\.\d (?:1\d\d|204|304)\b")
SERVER_CLOSES = re.compile(rb"(?im)^connection:[^\r\n]*\bclose\b")
H2_BIG_WINDOW = 0x7fffffff
H2_DEFAULT_WINDOW = 65535

def http_complete(response, until_close=False):
    head, separator, body = response.partition(HEAD_END)
    if not separator:
        return False
    if NO_BODY_STATUS.match(head):
        return True
    lines = head.lower().split(LINE_END)
    if any(line.startswith(b"transfer-encoding:") and b"chunked" in line for line in lines):
        return bool(CHUNKED_END.search(body))
    length = next((line.split(b":", 1)[1].strip() for line in lines if line.startswith(b"content-length:")), b"")
    if not length.isdigit():
        return not until_close
    return len(body) >= int(length)

H2 = "h2"
H2_FRAME_HEADER = 9
H2_DATA, H2_HEADERS, H2_RST_STREAM, H2_GOAWAY = 0, 1, 3, 7
H2_END_STREAM, H2_END_HEADERS, H2_PADDED, H2_PRIORITY = 1, 4, 8, 32
H2_PRIORITY_BYTES = 5
H2_STREAM = 1
H2_SETTINGS, H2_WINDOW_UPDATE = 4, 8
H2_INITIAL_WINDOW_SIZE = b"\x00\x04"
H2_GET, H2_HTTPS, H2_ROOT_PATH = b"\x82", b"\x87", b"\x84"
H2_PATH_NAME, H2_AUTHORITY_NAME, H2_USER_AGENT_NAME = b"\x04", b"\x01", b"\x0f\x2b"
H2_STATUS_OF = {0x88: "200", 0x89: "204", 0x8a: "206", 0x8b: "304", 0x8c: "400", 0x8d: "404", 0x8e: "500"}
H2_STATUS_NAMES = {kind + index for kind in (0x40, 0x00, 0x10) for index in range(8, 15)}
H2_TABLE_SIZE_UPDATE, H2_TABLE_SIZE_MASK, H2_TABLE_SIZE_LONG = 0x20, 0xe0, 0x1f
H2_HUFFMAN, H2_LENGTH_MASK = 0x80, 0x7f
H2_STATUS_DIGITS = 3

def h2_frame(kind, flags, stream, payload=b""):
    return len(payload).to_bytes(3, "big") + bytes([kind, flags]) + stream.to_bytes(4, "big") + payload

def h2_text(value):
    n = len(value)
    return (bytes([n]) if n < H2_LENGTH_MASK else bytes([H2_LENGTH_MASK]) + h2_rest(n - H2_LENGTH_MASK)) + value

def h2_rest(n):
    out = b""
    while n >= 128:
        out += bytes([n % 128 + 128])
        n //= 128
    return out + bytes([n])

def h2_request(host, path, agent):
    way = H2_ROOT_PATH if path == "/" else H2_PATH_NAME + h2_text(path.encode())
    block = H2_GET + H2_HTTPS + way + H2_AUTHORITY_NAME + h2_text(host.encode()) + H2_USER_AGENT_NAME + h2_text(agent.encode("latin1", "replace"))
    window = h2_frame(H2_SETTINGS, 0, 0, H2_INITIAL_WINDOW_SIZE + H2_BIG_WINDOW.to_bytes(4, "big")) + h2_frame(H2_WINDOW_UPDATE, 0, 0, (H2_BIG_WINDOW - H2_DEFAULT_WINDOW).to_bytes(4, "big"))
    return H2_PREFACE + window + h2_frame(H2_HEADERS, H2_END_STREAM | H2_END_HEADERS, H2_STREAM, block)

def h2_huffman_digits(data):
    bits = "".join(f"{byte:08b}" for byte in data)
    digits = ""
    while len(digits) < H2_STATUS_DIGITS and len(bits) >= 5:
        if int(bits[:5], 2) < 3:
            digits, bits = digits + str(int(bits[:5], 2)), bits[5:]
        elif len(bits) >= 6 and 0x19 <= int(bits[:6], 2) <= 0x1f:
            digits, bits = digits + str(int(bits[:6], 2) - 0x16), bits[6:]
        else:
            break
    return digits

def h2_status(block):
    while block and block[0] & H2_TABLE_SIZE_MASK == H2_TABLE_SIZE_UPDATE:
        long = block[0] & H2_TABLE_SIZE_LONG == H2_TABLE_SIZE_LONG
        block = block[1:]
        while long and block:
            long, block = block[0] >= 128, block[1:]
    if not block:
        return "?"
    if block[0] in H2_STATUS_OF:
        return H2_STATUS_OF[block[0]]
    if block[0] in H2_STATUS_NAMES and len(block) > 1:
        value = block[2:2 + (block[1] & H2_LENGTH_MASK)]
        digits = h2_huffman_digits(value) if block[1] & H2_HUFFMAN else value.decode("latin1")
        if len(digits) == H2_STATUS_DIGITS and digits.isdigit():
            return digits
    return "?"

def h2_frames(data):
    at = 0
    while len(data) >= at + H2_FRAME_HEADER:
        end = at + H2_FRAME_HEADER + int.from_bytes(data[at:at + 3], "big")
        if len(data) < end:
            break
        yield data[at + 3], data[at + 4], int.from_bytes(data[at + 5:at + 9], "big") & 0x7fffffff, data[at + H2_FRAME_HEADER:end]
        at = end

def h2_answer(data):
    status, body, ended, refused = "", 0, False, ""
    for kind, flags, stream, payload in h2_frames(data):
        if kind == H2_GOAWAY and not status and int.from_bytes(payload[4:8], "big"):
            refused = f"GOAWAY error {int.from_bytes(payload[4:8], 'big')}"
        if stream != H2_STREAM:
            continue
        if kind == H2_RST_STREAM:
            refused, ended = refused or f"RST_STREAM error {int.from_bytes(payload[:4], 'big')}", True
        if kind == H2_HEADERS and not status:
            skip = (1 if flags & H2_PADDED else 0) + (H2_PRIORITY_BYTES if flags & H2_PRIORITY else 0)
            status = h2_status(payload[skip:])
        if kind == H2_DATA:
            body += len(payload)
        if kind in (H2_HEADERS, H2_DATA) and flags & H2_END_STREAM:
            ended = True
    return status, body, ended, refused

class TlsTest:
    def __init__(self, method, a):
        self.method, self.a = method, a
        self.host = a.sni if method.white else a.test
        self.verify = not a.insecure and not method.white
        self.sock = None
        self.stage = CONNECTING

    def run(self):
        m, a = self.method, self.a
        start_clock(method=m.name)
        name = m.real_name(a.test, a)
        self.tls, self.incoming, self.outgoing, hello = make_hello(name, self.verify)
        span = sni_span(hello)
        started = time.time()
        say("BUILD", f"hello sni={name} len={len(hello)} sni_at={f'{span[0] + 1}..{span[1]}' if span else '?'}")
        try:
            result, detail = self.exchange(hello)
        except Exception as e:
            result, detail = explain(e, self.stage)
            if self.sock is not None:
                show_kernel(self.sock)
                detail += m.result_note(self.sock)
        finally:
            if self.sock is not None:
                self.sock.close()
        return (result, detail, time.time() - started)

    def exchange(self, hello):
        m, a = self.method, self.a
        gap()
        self.sock = m.connect(a.ip, a.port, a)
        start_clock()
        m.show_connected(self.sock, a.ip, a.port, a, 0.0)
        gap()
        self.stage = "while sending the ClientHello"
        m.send_first(self.sock, hello, a)
        self.stage = "right after the ClientHello"
        gap()
        self.handshake()
        self.stage = "after the TLS handshake"
        if not self.certificate_ok():
            return (ERROR, f"the server's certificate does not cover {a.test} (wrong IP for this name?); use --insecure to ignore")
        self.flush()
        outcome = None
        self.server_closed = False
        for number in range(1, a.requests + 1):
            gap()
            self.request(number)
            outcome = self.answer(number)
            if outcome[0] != PASS or self.server_closed:
                break
        return outcome

    def flush(self):
        data = self.outgoing.read()
        if data:
            at = clock()
            self.sock.sendall(data)
            show_last_send(self.sock, at, len(data), records_summary(data))

    def pump(self):
        self.flush()
        data = self.sock.recv(RECV_BYTES)
        if not data:
            raise ConnectionError(CLOSED)
        self.incoming.write(data)

    def handshake(self):
        while True:
            try:
                self.tls.do_handshake()
                return
            except ssl.SSLWantReadError:
                self.pump()

    def certificate_ok(self):
        m, a, tls = self.method, self.a, self.tls
        cert_names = [value.lower() for kind, value in (tls.getpeercert() or {}).get("subjectAltName", ())]
        low = self.host.lower()
        covered = any(n == low or (n.startswith("*.") and low.split(".", 1)[-1] == n[2:]) for n in cert_names)
        certificate = "not checked" if m.white else "not verified (--insecure)" if a.insecure else f"ok, covers {a.test}" if covered else f"chain valid, does NOT cover {a.test}"
        say("TLS", f"{tls.version()} {tls.cipher()[0]} cert={certificate}", at=clock())
        show_kernel(self.sock)
        return covered or not self.verify

    def write(self, data, shown=True):
        self.tls.write(data)
        sealed = self.outgoing.read()
        at = clock()
        self.sock.sendall(sealed)
        if shown:
            show_last_send(self.sock, at, len(sealed), records_summary(sealed))
        return len(sealed)

    def request(self, number=1):
        a = self.a
        last = number == a.requests
        self.h2 = self.tls.selected_alpn_protocol() == H2
        if self.h2:
            head = h2_request(self.host, a.path, a.useragent)
            say("HTTP", f"HTTP/2 preface, SETTINGS, HEADERS GET {a.path} authority {self.host}, {len(head)} bytes before encryption", at=clock())
            self.write(head)
            return
        body = os.urandom(a.upload * 1024)
        common = b" HTTP/1.1\r\nHost: " + self.host.encode() + b"\r\nUser-Agent: " + a.useragent.encode("latin1", "replace") + (b"\r\nConnection: close\r\n" if last else b"\r\nConnection: keep-alive\r\n")
        if not body:
            head = b"GET " + a.path.encode() + common + LINE_END
            say("HTTP", f"GET {a.path} HTTP/1.1, Host {self.host}, {len(head)} bytes before encryption", at=clock())
            self.write(head)
            return
        self.stage = f"while uploading {a.upload} KB (the handshake passed; a stall here looks like an upload throttle)"
        sent_at = time.time()
        head = b"POST " + a.path.encode() + common + f"Content-Type: application/octet-stream\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        say("HTTP", f"POST {a.path} HTTP/1.1, Host {self.host}, Content-Length {len(body)}, {len(head)} bytes before encryption", at=clock())
        self.write(head)
        body_at = clock()
        pieces = range(0, len(body), UPLOAD_PIECE)
        sealed = sum(self.write(body[k:k + UPLOAD_PIECE], False) for k in pieces)
        show_last_send(self.sock, body_at, sealed, "TLS application data, the POST body", call=f"{len(pieces)} x send(fd {self.sock.fileno()}) = {sealed} in all")
        say("HTTP", f"POST body {a.upload} KB sent in {time.time() - sent_at:.2f} s", at=clock())

    def answer(self, number=1):
        m, a = self.method, self.a
        answer = b""
        which = f"request {number} of {a.requests} on one connection" if a.requests > 1 else ""
        self.stage = "after the TLS handshake, before any answer" if number == 1 else f"at {which}, after {number - 1} answered"
        asked_at = time.time()
        stalled = ""
        closed = False
        try:
            while len(answer) < ANSWER_LIMIT:
                try:
                    data = self.tls.read(ANSWER_READ_BYTES)
                except ssl.SSLWantReadError:
                    self.pump()
                    continue
                if not data:
                    closed = True
                    break
                answer += data
                if self.h2:
                    status, body, ended, refused = h2_answer(answer)
                    if status:
                        self.stage = f"after {len(answer)} bytes of the answer"
                    if ended or refused:
                        break
                    continue
                if LINE_END in answer:
                    self.stage = f"after {len(answer)} bytes of the answer"
                if http_complete(answer, until_close=number == a.requests):
                    break
        except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
            closed = True
        except ConnectionError as e:
            if str(e) != CLOSED or not (h2_answer(answer)[0] if self.h2 else LINE_END in answer):
                raise
            closed = True
        except socket.timeout:
            if not (h2_answer(answer)[0] if self.h2 else LINE_END in answer):
                raise
            stalled = f"then nothing more for {int(self.sock.gettimeout())} s"
        if self.h2:
            code, body, ended, refused = h2_answer(answer)
            if refused and not code:
                return (ERROR, f"the server refused the HTTP/2 request inside TLS: {refused}")
            if not code:
                raise ConnectionError(CLOSED)
            status = f"HTTP/2 {code}"
            if refused:
                return (ERROR, f"{status}, then the server ended the HTTP/2 stream inside TLS: {refused}")
            cut_short = closed and not ended
        elif LINE_END not in answer:
            raise ConnectionError(CLOSED)
        else:
            status = answer.split(LINE_END)[0][:SHOWN_STATUS].decode("latin1")
            cut_short = closed and not http_complete(answer)
            self.server_closed = number < a.requests and not cut_short and bool(SERVER_CLOSES.search(answer.partition(HEAD_END)[0]) or status.startswith("HTTP/1.0"))
        if cut_short:
            say("HTTP", f"{status}, {len(answer)} bytes, then the connection closed before the end of the answer", at=clock())
            return (BLOCKED, f"{which + ': ' if which else ''}{status} and {len(answer)} bytes of the answer arrived, then the connection closed before the end of the answer")
        say("HTTP", f"{status}, {len(answer)} bytes{f', {stalled}' if stalled else ''}", at=clock())
        if stalled:
            return (BLOCKED, f"{which + ': ' if which else ''}{status} and {len(answer)} bytes of the answer arrived, {stalled}: looks like a throttle after the first packets")
        note = f"{a.sni} passes on this address: " if m.white else ""
        uploaded = f", after a {a.upload} KB upload" if a.upload else ""
        if self.server_closed:
            note += f"{number} of {a.requests} requests answered, then the server itself closed the connection (Connection: close), the last: "
        elif a.requests > 1 and number == a.requests:
            note += f"{number} of {a.requests} requests on one connection answered, the last: "
        return (PASS, f"{note}{status}, {len(answer)} bytes in {time.time() - asked_at:.2f} s{uploaded}{m.result_note(self.sock)}")
