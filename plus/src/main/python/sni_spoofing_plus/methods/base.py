import socket
from ..log import CTX, clock, say
from ..net import mksock
from ..tls import seen_as, sni_span
from ..drop import mark_stream, show_kernel, show_send
from .tlstest import TlsTest

CONNECT_TIMEOUT = 8

class Method:
    group = ""
    alias = None
    decoy = False
    whole = False
    white = False
    plain_http = False
    datagram = False
    takes_noise = False
    spell = None
    proxy_hint = ""
    on_second_hello = "the method is applied again"

    def __init__(self, name, text, where="both", **settings):
        self.name, self.text = name, text
        self.proxy, self.test = where != "test", where != "proxy"
        vars(self).update(settings)

    def selected_by(self, word):
        return word in (self.name, self.group, self.alias)

    def arguments(self, a):
        return ["--method", self.name]

    def summary(self, a):
        return self.text.split(". ")[0].split("; ")[0].replace("WHITELISTED_DOMAIN", a.sni)

    def real_name(self, name, a):
        return a.sni if self.white else name

    def prepare(self, s, ip, port, a):
        pass

    def connected_note(self, a):
        return ""

    def result_note(self, s):
        return ""

    def send(self, s, data, a):
        at = clock()
        s.sendall(data)
        show_send(s, at, 0, len(data), seen_as(data))

    def connect(self, ip, port, a):
        s = mksock()
        s.settimeout(getattr(a, "connect_timeout", CONNECT_TIMEOUT))
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            self.prepare(s, ip, port, a)
            if self.decoy:
                a.drop.before_connect(s)
            s.connect((ip, port))
            return s
        except BaseException:
            s.close()
            raise

    def show_connected(self, s, ip, port, a, at):
        CTX.peer = (ip, port)
        local = s.getsockname()
        say('TCP', f"connect(fd {s.fileno()}) = 0, IP {local[0]}:{local[1]} > {ip}:{port}, TCP_NODELAY{self.connected_note(a)}", at=at)
        show_kernel(s)

    def send_first(self, s, data, a):
        mark_stream(s)
        if len(data) < 2 and not self.whole:
            say('NOTE', "1 byte, nothing to cut")
            Method.send(self, s, data, a)
        else:
            self.send(s, data, a)
        show_kernel(s)

    def rewriter(self, a):
        return None

    def first_bytes_note(self, first):
        span = sni_span(first)
        name = first[span[0]:span[1]].decode("latin1") if span else ""
        return f", SNI {name}" if name else ", no SNI found in them"

    def test_port(self, a):
        return a.port

    def run_test(self, a):
        return TlsTest(self, a).run()
