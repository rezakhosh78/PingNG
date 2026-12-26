import collections, ipaddress, re, time
from .base import CONNECT_TIMEOUT, Method
from .tlstest import HEAD_END, LINE_END, SHOWN_STATUS
from ..log import BLOCKED, FAIL, PASS, clock, gap, say, start_clock
from ..net import CLOSED, explain, mksock
from ..tls import seen_as
from ..drop import show_send

READ_BYTES = 65536
LONGEST_HEAD = 65536
LONGEST_CHUNK_LINE = 4096
SHOWN_REQUEST = 90
SHOWN_REQUEST_IN_NOTE = 60
REFUSING_STATUS = "45"
TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
REQUEST_LINE = re.compile(rb"(" + TOKEN + rb")[ \t]+([^ \t]+)[ \t]+(HTTP/\d\.\d)[ \t]*")
START_OF_REQUEST_LINE = re.compile(TOKEN + rb"([ \t][^\r\n]*)?")
STATUS_LINE = re.compile(rb"(HTTP/\d\.\d)[ \t]+(\d\d\d)([ \t].*)?")
BARE_LINE_END = re.compile(rb"(?<!\r)\n|\r(?!\n|\Z)")
CHUNK_SIZE = re.compile(rb"[0-9A-Fa-f]{1,15}")
LINE_BREAK = re.compile(rb"[\r\n]")
BLANKS = b" \t"
LF = b"\n"
HOST_SPELLING = b"hOsT"
CHUNKED = b"chunked"
SWITCHING_PROTOCOLS = 101
NO_BODY_STATUS = (204, 304)
OLD_HTTP = b"HTTP/1.0"

class CannotFollow(OSError):
    pass

def header_name(line):
    name, colon, value = line.partition(b":")
    return name.strip(BLANKS).lower() if colon else b""

def is_host_header(line):
    return header_name(line) == b"host"

def header_values(lines, name):
    return [line.partition(b":")[2].strip(BLANKS) for line in lines[1:] if header_name(line) == name]

def listed(lines, name):
    return [word.strip(BLANKS).lower() for value in header_values(lines, name) for word in value.split(b",")]

def request_summary(data):
    data = re.sub(rb"(?<!\r)\n", LINE_END, data)
    lead = "an empty line, then " if data.startswith(LINE_END) else ""
    head, head_end, body = data[len(LINE_END) if lead else 0:].partition(HEAD_END)
    lines = head.split(LINE_END)
    request_line = lead + repr(lines[0].decode("latin1")[:SHOWN_REQUEST])
    if not head_end:
        return f"{request_line} (the request head is not complete)"
    host = next((line.decode("latin1")[:SHOWN_REQUEST] for line in lines[1:] if is_host_header(line)), "")
    return f"{request_line}, {host!r}" if host else f"{request_line}, no Host header"

class Messages:
    def __init__(self):
        self.held = b""
        self.step = self.head
        self.left = 0
        self.then = None
        self.over = False
        self.checked = 0

    def lost(self, why):
        return CannotFollow(why)

    def feed(self, data):
        if self.over:
            return data
        buf = self.held + data
        out = []
        at = 0
        while at < len(buf) and not self.over:
            end = self.step(buf, at, out)
            if end is None:
                break
            at = end
        self.held = buf[at:]
        return b"".join(out)

    def head(self, buf, at, out):
        if buf.startswith(LINE_END, at):
            self.checked = 0
            out.append(LINE_END)
            return at + len(LINE_END)
        known = max(self.checked - len(HEAD_END), 0)
        end = buf.find(HEAD_END, at + known)
        if end < 0:
            self.partial_head(buf[at:], known)
            self.checked = len(buf) - at
            return None
        self.partial_head(buf[at:end + len(LINE_END)], known)
        self.checked = 0
        out.append(self.new_head(buf[at:end].split(LINE_END)))
        return end + len(HEAD_END)

    def partial_head(self, part, known=0):
        if len(part) > LONGEST_HEAD:
            raise self.lost(f"the head is longer than {LONGEST_HEAD} bytes")
        if BARE_LINE_END.search(part, known):
            raise self.lost("a line of the head ends in a bare CR or LF, not in CRLF")

    def new_head(self, lines):
        return LINE_END.join(lines) + HEAD_END

    def length(self, lengths):
        if len(lengths) > 1 or any(not value.isdigit() for value in lengths):
            raise self.lost("its Content-Length is not one whole number, so the end of its body cannot be found")
        return int(lengths.pop()) if lengths else 0

    def count(self, size, then):
        self.left, self.then = size, then
        if size:
            self.step = self.counted
        else:
            then()

    def counted(self, buf, at, out):
        end = min(len(buf), at + self.left)
        out.append(buf[at:end])
        self.left -= end - at
        if not self.left:
            self.then()
        return end

    def chunked(self):
        self.step = self.chunk_size

    def chunk_size(self, buf, at, out):
        end = buf.find(LINE_END, at)
        if end < 0:
            if len(buf) - at > LONGEST_CHUNK_LINE:
                raise self.lost(f"a chunk size line of its body is longer than {LONGEST_CHUNK_LINE} bytes")
            return None
        digits = buf[at:end].split(b";")[0].strip(BLANKS)
        if not CHUNK_SIZE.fullmatch(digits):
            raise self.lost(f"its chunked body has the chunk size line {buf[at:end][:SHOWN_STATUS].decode('latin1')!r}, which is not a hex number")
        out.append(buf[at:end + len(LINE_END)])
        if int(digits, 16):
            self.count(int(digits, 16), self.chunk_data_done)
        else:
            self.step = self.trailers
        return end + len(LINE_END)

    def chunk_data_done(self):
        self.step = self.chunk_end

    def chunk_end(self, buf, at, out):
        if len(buf) - at < len(LINE_END):
            return None
        if not buf.startswith(LINE_END, at):
            raise self.lost("a chunk of its body is not followed by CRLF")
        out.append(LINE_END)
        self.step = self.chunk_size
        return at + len(LINE_END)

    def trailers(self, buf, at, out):
        end = buf.find(HEAD_END, at)
        if buf.startswith(LINE_END, at):
            end = at - len(LINE_END)
        elif end < 0 and len(buf) - at > LONGEST_HEAD:
            raise self.lost(f"the trailer after its chunked body is longer than {LONGEST_HEAD} bytes")
        elif end < 0:
            return None
        out.append(buf[at:end + len(HEAD_END)])
        self.message_end()
        return end + len(HEAD_END)

    def until_close(self, buf, at, out):
        out.append(buf[at:])
        return len(buf)

    def message_end(self):
        self.step = self.head

class Answers(Messages):
    def __init__(self, asked):
        super().__init__()
        self.asked = asked
        self.switched = ""

    def lost(self, why):
        return CannotFollow(f"cannot follow the server's answers ({why})")

    def new_head(self, lines):
        match = STATUS_LINE.fullmatch(lines[0])
        status = lines[0].decode("latin1")[:SHOWN_STATUS]
        if not match:
            raise self.lost(f"{status!r} is not an HTTP status line")
        version, code = match[1], int(match[2])
        interim = code // 100 == 1 and code != SWITCHING_PROTOCOLS
        method = self.asked.popleft() if self.asked and not interim else b""
        if code == SWITCHING_PROTOCOLS or (method == b"CONNECT" and code // 100 == 2):
            self.switched = status
            self.over = True
        elif interim:
            self.message_end()
        else:
            self.final(lines, version, status)
            codings = listed(lines, b"transfer-encoding")
            lengths = set(header_values(lines, b"content-length"))
            if method == b"HEAD" or code in NO_BODY_STATUS:
                self.message_end()
            elif codings[-1:] == [CHUNKED]:
                self.chunked()
            elif codings or not lengths:
                self.without_length()
            else:
                self.count(self.length(lengths), self.message_end)
        return super().new_head(lines)

    def final(self, lines, version, status):
        pass

    def without_length(self):
        self.step = self.until_close

class FirstAnswer(Answers):
    def __init__(self, white):
        super().__init__(collections.deque([b"GET"]))
        self.white = white
        self.status = ""

    def lost(self, why):
        return OSError(f"the answer to the request for {self.white} cannot be followed ({why}), so the place where it ends is not known")

    def closing(self, why):
        return OSError(f"the answer to the request for {self.white} {why} ({self.status}); host-white needs a server that keeps it open")

    def final(self, lines, version, status):
        self.status = status
        connection = listed(lines, b"connection")
        if b"close" in connection:
            raise self.closing("says Connection: close")
        if version == OLD_HTTP and b"keep-alive" not in connection:
            raise self.closing("is HTTP/1.0 without keep-alive")

    def without_length(self):
        raise self.closing("has no length, so it ends only when the server closes")

    def message_end(self):
        super().message_end()
        self.over = bool(self.status)

def white_request(s, white):
    request = f"GET / HTTP/1.1\r\nHost: {white}\r\nUser-Agent: curl/8.5\r\nAccept: */*\r\n\r\n".encode()
    at = clock()
    s.sendall(request)
    show_send(s, at, 0, len(request), seen_as(request))
    answer = FirstAnswer(white)
    read = 0
    while not answer.over:
        try:
            data = s.recv(READ_BYTES)
        except TimeoutError:
            raise OSError(f"the server sent nothing {'more ' if read else ''}for {s.gettimeout():.0f} s {'during its answer to' if read else 'after'} the request for {white}")
        if not data:
            raise OSError(f"the server closed the connection {'during its answer to' if read else 'without answering'} the request for {white}; host-white needs a server that keeps it open")
        read += len(data)
        answer.feed(data)
    if not answer.status:
        raise OSError(f"the server answered {answer.switched!r} to the request for {white}, which ends HTTP on this connection")
    say('HTTP', f"{answer.status}, {read} bytes read and dropped", at=clock())
    return len(request)

class HeadRewriter(Messages):
    def __init__(self):
        super().__init__()
        self.request = ""
        self.asked = collections.deque()
        self.answers = Answers(self.asked)

    def lost(self, why):
        return CannotFollow(f"cannot rewrite the request {self.request!r}: {why}")

    def partial_head(self, part, known=0):
        first_break = LINE_BREAK.search(part)
        self.request = part[:first_break.start() if first_break else len(part)].decode("latin1")[:SHOWN_REQUEST_IN_NOTE]
        super().partial_head(part, known)
        cut = part.find(LINE_END)
        line, line_end = (part[:cut], LINE_END) if cut >= 0 else (part, b"")
        fits = REQUEST_LINE.fullmatch(line) if line_end else not line.rstrip(b"\r") or START_OF_REQUEST_LINE.fullmatch(line.rstrip(b"\r"))
        if not fits:
            raise self.lost("it does not start with an HTTP request line (METHOD target HTTP/1.x)")

    def new_head(self, lines):
        method, target, version = REQUEST_LINE.fullmatch(lines[0]).groups()
        codings = listed(lines, b"transfer-encoding")
        lengths = set(header_values(lines, b"content-length"))
        if codings and (lengths or codings[-1] != CHUNKED):
            raise self.lost("its Transfer-Encoding does not end in chunked, or comes with a Content-Length, so the end of its body cannot be found")
        if codings:
            self.chunked()
        else:
            self.count(self.length(lengths), self.message_end)
        if not self.answers.over:
            self.asked.append(method)
        return super().new_head(self.rewritten(lines, method, target, version))

    def rewritten(self, lines, method, target, version):
        return lines

    def host(self, lines):
        found = [k for k, line in enumerate(lines) if k and is_host_header(line)]
        if not found:
            return None, b""
        at = found[0]
        value = lines[at].partition(b":")[2].strip(BLANKS)
        folded = lines[at][:1] in (b" ", b"\t") or lines[at + 1:at + 2] and lines[at + 1][:1] in (b" ", b"\t")
        if len(found) > 1 or not value or folded:
            raise self.lost("its Host header is given more than once, is empty, or is folded over two lines")
        return at, value

    def watch(self, data):
        if self.over:
            return b""
        try:
            self.answers.feed(data)
        except CannotFollow as e:
            self.answers.over = True
            say('NOTE', f"{e}: a later 101 or CONNECT response on this connection will not be noticed", at=clock())
        if not self.answers.switched:
            return b""
        self.over = True
        say('NOTE', f"{self.answers.switched}: no longer HTTP, relayed unchanged from here on", at=clock())
        return self.rest()

    def rest(self):
        tail, self.held = self.held, b""
        return tail

    def client_closed(self):
        if not self.over and self.held.strip():
            self.partial_head(self.held)
            raise self.lost(f"the client closed inside the request head, after {len(self.held)} bytes of it")

class NameToRequestLine(HeadRewriter):
    def __init__(self, white):
        super().__init__()
        self.white = white.encode()

    def rewritten(self, lines, method, target, version):
        at, host = self.host(lines)
        if method == b"CONNECT" or target == b"*":
            raise self.lost("CONNECT and OPTIONS * have no URL in the request line that could carry the name")
        if target.startswith(b"/"):
            if at is None:
                return lines
            lines[0] = method + b" http://" + host + target + b" " + version
        elif not target.lower().startswith((b"http://", b"https://")):
            raise self.lost("its target is neither a path nor an http:// or https:// URL")
        if at is not None:
            lines[at] = b"Host: " + self.white
        return lines

class PortInHost(HeadRewriter):
    def __init__(self, port):
        super().__init__()
        self.port = port

    def rewritten(self, lines, method, target, version):
        at, host = self.host(lines)
        if at is not None and b":" not in host:
            lines[at] = b"Host: " + host + b":%d" % self.port
        return lines

class EmptyLineFirst(HeadRewriter):
    def rewritten(self, lines, method, target, version):
        return [b""] + lines

class MixedCaseName(HeadRewriter):
    def rewritten(self, lines, method, target, version):
        at, host = self.host(lines)
        if at is not None:
            low = host.lower()
            mixed = b"".join(low[k:k + 1].upper() if k % 2 else low[k:k + 1] for k in range(len(low)))
            name, colon, value = lines[at].partition(b":")
            lines[at] = name + colon + value.replace(host, mixed, 1)
        return lines

class SpelledHeaderName(HeadRewriter):
    def rewritten(self, lines, method, target, version):
        at, host = self.host(lines)
        if at is not None:
            lines[at] = HOST_SPELLING + lines[at][len(HOST_SPELLING):]
        return lines

class LfLineEnds(HeadRewriter):
    def new_head(self, lines):
        return super().new_head(lines).replace(LINE_END, LF)

def http_once(ip, port, request):
    s = mksock()
    s.settimeout(CONNECT_TIMEOUT)
    try:
        s.connect((ip, port))
        start_clock()
        local = s.getsockname()
        at = clock()
        s.sendall(request)
        say('TCP', f"connect(fd {s.fileno()}) = 0, IP {local[0]}:{local[1]} > {ip}:{port}", at=0)
        show_send(s, at, 0, len(request), seen_as(request), base=0)
        reply = b""
        while HEAD_END not in reply and len(reply) < LONGEST_HEAD:
            data = s.recv(READ_BYTES)
            if not data:
                break
            reply += data
    finally:
        s.close()
    if not reply.startswith(b"HTTP/"):
        raise ConnectionError("the reply is not HTTP" if reply else CLOSED)
    lines = reply.split(HEAD_END)[0].decode("latin1").split("\r\n")
    location = next((line.split(":", 1)[1].strip() for line in lines[1:] if line.lower().startswith("location:")), "")
    return (lines[0][:SHOWN_STATUS], location)

def forged(location):
    try:
        return ipaddress.ip_address(re.sub(r"^\w+://", "", location).split("/")[0].split(":")[0]).is_private
    except ValueError:
        return False

class HttpTest:
    def __init__(self, method, a):
        self.method, self.a = method, a
        self.failed = {}

    def ask(self, what, target, host, lead="", rewriter=None):
        a = self.a
        gap()
        start_clock()
        request = f"{lead}GET {target} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {a.useragent}\r\nAccept: */*\r\nConnection: close\r\n\r\n".encode("latin1", "replace")
        try:
            answer = http_once(a.ip, a.httpport, rewriter.feed(request) if rewriter else request)
        except Exception as e:
            self.failed[what] = explain(e, "right after the request")
            say('HTTP', f"{self.failed[what][0]}: {self.failed[what][1]} ({what})", at=clock())
            return None
        status, location = answer
        say('HTTP', f"{status}{', Location ' + location if location else ''} ({what})", at=clock())
        if forged(location):
            self.failed[what] = (BLOCKED, f"the answer is the firewall's own page: {status} redirects to the private address {location}")
            say('NOTE', f"Location {location} is a private address: the firewall's page, not the server's")
            return None
        return answer

    def run(self):
        start_clock(method=self.method.name)
        started = time.time()
        result, detail = self.compare()
        return (result, detail, time.time() - started)

    def compare(self):
        a, name, port = self.a, self.a.test, self.a.httpport
        plain = self.ask(f"ordinary request, Host: {name}", a.path, name)
        white = self.ask(f"ordinary request, Host: {a.sni}", a.path, a.sni)
        what, target, host = self.method.request(name, port, a)
        answer = self.ask(what, target, host, self.method.lead, self.method.rewriter(a) if self.method.test_sends_rewritten else None)
        in_request_line = self.method.in_request_line
        if not answer:
            return (self.failed[what][0], f"{self.failed[what][1]} (plain HTTP, port {port})")
        if in_request_line and answer == white and answer != plain:
            return (FAIL, f"the server answered as it does for {a.sni}: it routes by the Host header, not by the request line")
        status_code = answer[0].split(" ")[1:2]
        if status_code and status_code[0][:1] in REFUSING_STATUS and answer != plain:
            return (FAIL, f"the server refused the method request: {answer[0]}")
        if in_request_line and answer == white == plain:
            note = "; all three requests got the same answer, so this does not show which name was served"
        elif plain:
            note = f"; the ordinary request for {name} also passes, so this name is not restricted on port {port}"
        else:
            note = f"; the ordinary request for {name} is blocked"
        return (PASS, answer[0] + (" -> " + answer[1] if answer[1] else "") + note)

class Http(Method):
    group = "host"
    whole = True
    plain_http = True
    in_request_line = False
    test_sends_rewritten = False
    lead = ""

    def first_bytes_note(self, first):
        return f": {request_summary(first)}"

    def test_port(self, a):
        return a.httpport

    def run_test(self, a):
        return HttpTest(self, a).run()

class HostAbs(Http):
    in_request_line = True
    proxy_hint = "xray with xhttp over plain HTTP: set xhttpSettings.extra.xmux.cMaxReuseTimes = 1 in the client, or an upload that starts right after another connection ends can stall"

    def rewriter(self, a):
        return NameToRequestLine(a.sni)

    def request(self, name, port, a):
        return f"method request, GET http://{name}{a.path} with Host: {a.sni}", f"http://{name}{a.path}", a.sni

class HostPort(Http):
    def rewriter(self, a):
        return PortInHost(a.port)

    def request(self, name, port, a):
        return f"method request, Host: {name}:{port}", a.path, f"{name}:{port}"

class HostEol(Http):
    lead = LINE_END.decode()

    def rewriter(self, a):
        return EmptyLineFirst()

    def request(self, name, port, a):
        return f"method request, an empty line and then GET {a.path} with Host: {name}", a.path, name

class HeadChange(Http):
    test_sends_rewritten = True

    def rewriter(self, a):
        return self.change()

    def request(self, name, port, a):
        return f"method request, GET {a.path} with {self.shown}", a.path, name

class HostWhite(Http):
    def send(self, s, data, a):
        before = white_request(s, a.sni)
        at = clock()
        s.sendall(data)
        show_send(s, at, before, before + len(data), f"the client's first bytes, {seen_as(data)}")

METHODS = [
    HostAbs("host-abs",
        "puts the real name in the request line and WHITELISTED_DOMAIN in the Host header"),
    HostPort("host-port",
        "adds the port to the Host header (name:PORT)"),
    HostEol("host-eol",
        "sends an empty line before every request"),
    HeadChange("host-case", "writes the Host name in mixed case (NaMe.CoM)", change=MixedCaseName, shown="the Host value in mixed case"),
    HeadChange("host-spell", f"spells the Host header {HOST_SPELLING.decode()}", change=SpelledHeaderName, shown="the header name spelled hOsT"),
    HeadChange("host-lf", "ends the request head lines in LF, not CRLF", change=LfLineEnds, shown="LF line ends in the head"),
    HostWhite("host-white",
        "sends GET / for WHITELISTED_DOMAIN first, drops its answer, then the client's requests", where="proxy"),
]
