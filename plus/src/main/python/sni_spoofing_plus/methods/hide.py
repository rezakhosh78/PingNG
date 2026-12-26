import socket, struct, time
from ..log import CTX, clock, gap, say
from ..net import mksock
from ..tls import EXTENSION_HEADER, RECORD_HEADER, SERVER_NAME, SNI_NAME_AT, cut_drawing, cut_list, cut_point, kind, record_end, seen_as, sni_span, tls_record_split
from ..drop import ACK_POLL, NOTSENT, UNACKED, show_send, tcp_info
from .base import CONNECT_TIMEOUT, Method

TCP_INFO_OPTIONS_AT = 5
TCP_INFO_OPTIONS_BYTES = 104
TCP_INFO_SYN_DATA_ACKED = 32
SPLIT_PAUSE_MS = 50
URGENT_PAUSE_MS = 20
URGENT_EACH_PAUSE_MS = 30
DISORDER_PAUSE_MS = 10
DYING_TTL = 1
URGENT_BYTE = b"\x00"
HOST_NAME_TYPE = 0
SHORTEST_NAME_FOR_FIXED_CUTS = 3
RECORD_ACK_WAIT_MS = 1000

def where_to_cut(data, a):
    cuts = cut_list(data, a.cut) if a.cut else []
    if cuts:
        return cuts, f"--cut {a.cut}"
    middle, where = cut_point(data)
    if a.cut:
        where = f"--cut {a.cut} gives no position in these {len(data)} bytes, default used: {where}"
    return [middle], where

def cuts_text(cuts, where):
    return f"cut after byte {' and '.join(map(str, cuts))} ({where})"

def split_send(s, data, cuts, where):
    edges = [0] + cuts + [len(data)]
    times = []
    for begin, end in zip(edges, edges[1:]):
        if begin:
            time.sleep(SPLIT_PAUSE_MS / 1000)
        times.append(clock())
        s.sendall(data[begin:end])
    say('CUTS', f"{len(times)} sends {SPLIT_PAUSE_MS} ms apart, {cuts_text(cuts, where)}: {cut_drawing(data, cuts)}")
    for number, (at, begin, end) in enumerate(zip(times, edges, edges[1:]), 1):
        show_send(s, at, begin, end, f"{kind(data)} part {number} of {len(times)}")

def record_ends(data, cuts):
    return [cut + RECORD_HEADER * k for k, cut in enumerate(cuts)] + [record_end(data) + RECORD_HEADER * len(cuts)]

def ms_until_acked(s, limit_ms):
    started = time.time()
    while tcp_info(s, NOTSENT) or tcp_info(s, UNACKED):
        if (time.time() - started) * 1000 >= limit_ms:
            return None
        time.sleep(ACK_POLL)
    return (time.time() - started) * 1000

def syn_held_back(s):
    try:
        s.getpeername()
        return False
    except OSError:
        return True

class Hide(Method):
    group = "hide"

class Split(Hide):
    def send(self, s, data, a):
        split_send(s, data, *where_to_cut(data, a))

class Records(Hide):
    def send(self, s, data, a):
        cuts, where = where_to_cut(data, a)
        span = sni_span(data)
        if self.at and span and span[1] - span[0] >= SHORTEST_NAME_FOR_FIXED_CUTS:
            cuts = [span[0] + k if k > 0 else span[1] + k for k in self.at]
            where = f"set by {self.name}"
        elif self.at:
            cuts = cuts[:1]
            where = f"{where}; {self.name} needs a name of {SHORTEST_NAME_FOR_FIXED_CUTS} or more bytes"
        framed = tls_record_split(data, cuts)
        if framed is None:
            say('NOTE', "no TLS record framing at that cut (the first bytes are not one whole TLS handshake record, or the cut is outside the record body): TCP segments as in hide-split")
            return split_send(s, data, cuts, where)
        ends = record_ends(data, cuts)
        sizes = [end - begin for begin, end in zip([0] + ends, ends)]
        rest = f", then the {len(framed) - ends[-1]} bytes after the ClientHello record" if len(framed) > ends[-1] else ""
        say('FRAME', f"{len(sizes)} TLS records of {' + '.join(map(str, sizes))} bytes{rest}, {cuts_text(cuts, where)}: {cut_drawing(data, cuts)}")
        self.send_records(s, framed, ends)

    def send_records(self, s, framed, ends):
        at = clock()
        s.sendall(framed)
        show_send(s, at, 0, len(framed), f"TLS records 1-{len(ends)} of {len(ends)}, ClientHello")

class RecordSegments(Records):
    def send_records(self, s, framed, ends):
        count = len(ends)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        say('TCP', f"setsockopt(fd {s.fileno()}, TCP_NODELAY, 1)")
        for number, (begin, end) in enumerate(zip([0] + ends, ends[:-1]), 1):
            at = clock()
            s.sendall(framed[begin:end])
            waited = ms_until_acked(s, RECORD_ACK_WAIT_MS)
            show_send(s, at, begin, end, f"TLS record {number} of {count}")
            if waited is None:
                say('NOTE', f"TLS record {number} of {count} not acked within {RECORD_ACK_WAIT_MS} ms, the next one is sent", at=clock())
            else:
                say('ACK', f"TLS record {number} of {count}: unacked 0, notsent 0 after {waited:.0f} ms", at=clock())
        begin = ends[-2]
        at = clock()
        s.sendall(framed[begin:])
        show_send(s, at, begin, len(framed), f"TLS record {count} of {count}")

class Urgent(Hide):
    def send(self, s, data, a):
        cuts, where = where_to_cut(data, a)
        cut = cuts[0]
        first_at = clock()
        sent = s.send(data[:cut] + URGENT_BYTE, socket.MSG_OOB)
        time.sleep(URGENT_PAUSE_MS / 1000)
        rest_at = clock()
        s.sendall(data[cut:])
        fd = s.fileno()
        say('CUTS', f"1 urgent byte 0x{URGENT_BYTE.hex()} after byte {cut} ({where}): {cut_drawing(data, [cut])}")
        show_send(s, first_at, 0, cut + 1, f"{kind(data)} bytes 1-{cut} + urgent byte 0x{URGENT_BYTE.hex()}", call=f"send(fd {fd}, {cut + 1}, MSG_OOB) = {sent}", flags="P.U", urg=cut + 1)
        show_send(s, rest_at, cut + 1, len(data) + 1, f"{kind(data)} bytes {cut + 1}-{len(data)}", call=f"send(fd {fd}, {len(data) - cut}) = {len(data) - cut}, {URGENT_PAUSE_MS} ms pause before it")

def urgent_sends(s, payloads):
    sends = []
    for payload in payloads:
        sends.append((clock(), s.send(payload, socket.MSG_OOB)))
        time.sleep(URGENT_EACH_PAUSE_MS / 1000)
    return sends

def show_urgent_sends(s, sends, payloads, begin, what):
    for number, ((at, sent), payload) in enumerate(zip(sends, payloads), 1):
        end = begin + len(payload)
        before = f"{len(payload) - 1} bytes before it + " if len(payload) > 1 else ""
        show_send(s, at, begin, end, f"{before}{what} {number} of {len(payloads)}, 0x{payload[-1:].hex()}", call=f"send(fd {s.fileno()}, {len(payload)}, MSG_OOB) = {sent}", flags="P.U", urg=len(payload))
        begin = end
    return begin

class UrgentWhite(Hide):
    whole = True

    def send(self, s, data, a):
        span = sni_span(data)
        if not span:
            say('NOTE', "no SNI extension in the first bytes, sent unchanged")
            return Method.send(self, s, data, a)
        name = a.sni.encode()
        list_length = len(name) + SNI_NAME_AT - EXTENSION_HEADER - 2
        extension = struct.pack("!HHHBH", SERVER_NAME, list_length + 2, list_length, HOST_NAME_TYPE, len(name)) + name
        real_extension_at = span[0] - SNI_NAME_AT
        payloads = [data[:real_extension_at] + extension[:1]] + [bytes([byte]) for byte in extension[1:]]
        sends = urgent_sends(s, payloads)
        rest_at = clock()
        s.sendall(data[real_extension_at:])
        say('CUTS', f"{len(extension)} urgent bytes (an SNI extension for {a.sni}) after byte {real_extension_at}, one send each, {URGENT_EACH_PAUSE_MS} ms apart; the first send also carries bytes 1-{real_extension_at}")
        position = show_urgent_sends(s, sends, payloads, 0, "urgent byte")
        show_send(s, rest_at, position, position + len(data) - real_extension_at, f"{kind(data)} bytes {real_extension_at + 1}-{len(data)}")

class UrgentLead(Hide):
    whole = True

    def send(self, s, data, a):
        payloads = [URGENT_BYTE] * a.lead
        sends = urgent_sends(s, payloads)
        data_at = clock()
        s.sendall(data)
        say('CUTS', f"--lead {a.lead}: {a.lead} urgent byte(s) 0x{URGENT_BYTE.hex()} before the data, one send each, {URGENT_EACH_PAUSE_MS} ms apart")
        position = show_urgent_sends(s, sends, payloads, 0, "urgent byte")
        show_send(s, data_at, position, position + len(data), seen_as(data))

class Disorder(Hide):
    def send(self, s, data, a):
        cuts, where = where_to_cut(data, a)
        cut = cuts[0]
        normal_ttl = s.getsockopt(socket.IPPROTO_IP, socket.IP_TTL)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, DYING_TTL)
        try:
            first_at = clock()
            s.sendall(data[:cut])
            time.sleep(DISORDER_PAUSE_MS / 1000)
        finally:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, normal_ttl)
        rest_at = clock()
        s.sendall(data[cut:])
        fd = s.fileno()
        say('CUTS', f"{cuts_text([cut], where)}: {cut_drawing(data, [cut])}")
        say('TTL', f"setsockopt(fd {fd}, IP_TTL, {DYING_TTL})")
        show_send(s, first_at, 0, cut, f"{kind(data)} part 1 of 2", ttl=DYING_TTL)
        say('TTL', f"setsockopt(fd {fd}, IP_TTL, {normal_ttl}) after {DISORDER_PAUSE_MS} ms pause")
        show_send(s, rest_at, cut, len(data), f"{kind(data)} part 2 of 2", ttl=normal_ttl)

SMALLEST_WINDOW_ASKED = 1
FULL_WINDOW = 1 << 20
UNSCALED_WINDOW_KB = 64

class Mss(Hide):
    whole = True

    def prepare(self, s, ip, port, a):
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, a.mss)

    def connected_note(self, a):
        return f", setsockopt(TCP_MAXSEG, {a.mss}) before connect"

class Window(Hide):
    whole = True
    on_second_hello = "sent unchanged, the window is back to normal by then"

    def prepare(self, s, ip, port, a):
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_WINDOW_CLAMP, SMALLEST_WINDOW_ASKED)
        self.clamp = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_WINDOW_CLAMP)

    def connected_note(self, a):
        return f", setsockopt(TCP_WINDOW_CLAMP, {SMALLEST_WINDOW_ASKED}) before connect, kernel set {self.clamp}"

    def send(self, s, data, a):
        super().send(s, data, a)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_WINDOW_CLAMP, FULL_WINDOW)
        say('TCP', f"setsockopt(fd {s.fileno()}, TCP_WINDOW_CLAMP, {FULL_WINDOW}) after the first bytes", at=clock())

COOKIE_ASKED = set()

class FastOpen(Hide):
    whole = True
    on_second_hello = "TCP Fast Open cannot carry it, sent unchanged"

    def prepare(self, s, ip, port, a):
        if (ip, port) not in COOKIE_ASKED:
            probe = mksock()
            probe.settimeout(CONNECT_TIMEOUT)
            probe.setsockopt(socket.IPPROTO_TCP, socket.TCP_FASTOPEN_CONNECT, 1)
            try:
                probe.connect((ip, port))
                COOKIE_ASKED.add((ip, port))
                held = "cookie already held, SYN not sent" if syn_held_back(probe) else "SYN sent with a cookie request"
                say('TCP', f"setsockopt(fd {probe.fileno()}, TCP_FASTOPEN_CONNECT, 1), connect(fd {probe.fileno()}) = 0: {held}; closed with no data", at=clock())
                gap()
            finally:
                probe.close()
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_FASTOPEN_CONNECT, 1)

    def connected_note(self, a):
        return ", TCP_FASTOPEN_CONNECT, SYN sent with a cookie request"

    def show_connected(self, s, ip, port, a, at):
        if not syn_held_back(s):
            return super().show_connected(s, ip, port, a, at)
        CTX.peer = (ip, port)
        local = s.getsockname()
        say('TCP', f"connect(fd {s.fileno()}) = 0, IP {local[0]}:{local[1]} > {ip}:{port}, TCP_NODELAY, TCP_FASTOPEN_CONNECT: SYN not sent, held back until the first send", at=at)

    def send(self, s, data, a):
        held_back = syn_held_back(s)
        at = clock()
        s.sendall(data)
        if held_back:
            show_send(s, at, 0, len(data), seen_as(data), flags="S", note="the first bytes go inside the SYN", base=0)
        else:
            show_send(s, at, 0, len(data), seen_as(data), note="the SYN was sent at connect, no data inside it")

    def result_note(self, s):
        try:
            acked = s.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, TCP_INFO_OPTIONS_BYTES)[TCP_INFO_OPTIONS_AT] & TCP_INFO_SYN_DATA_ACKED
        except OSError:
            return ""
        return f" (TCPI_OPT_SYN_DATA: {'data in the SYN acked' if acked else 'data in the SYN NOT acked, no Fast Open cookie or the path dropped it'})"

METHODS = [
    Split("hide-split", f"sends the ClientHello as two TCP segments {SPLIT_PAUSE_MS} ms apart, cut inside the SNI"),
    Records("hide-record", "sends the ClientHello as two TLS records cut inside the SNI, in one send", at=()),
    RecordSegments("hide-record-split", f"sends the two records one by one, each after the previous ACK (max {RECORD_ACK_WAIT_MS} ms)", at=()),
    Records("hide-record-first", "cuts the ClientHello into two TLS records after the first SNI byte", at=(1,)),
    Records("hide-record-last", "cuts the ClientHello into two TLS records one byte before the SNI end", at=(-1,)),
    Records("hide-record3", "cuts the ClientHello into three TLS records, after the first SNI byte and one byte before its end", at=(1, -1)),
    Urgent("hide-urgent", "inserts one urgent byte (MSG_OOB) inside the SNI"),
    UrgentLead("hide-urgent-lead", f"sends --lead urgent bytes (MSG_OOB) {URGENT_EACH_PAUSE_MS} ms apart, then the ClientHello"),
    UrgentWhite("hide-urgent-white",
        "sends a WHITELISTED_DOMAIN SNI extension as urgent bytes (MSG_OOB) before the real one. Experimental"),
    Disorder("hide-disorder", f"sends the ClientHello up to mid-SNI with IP TTL {DYING_TTL}, then the rest"),
    Mss("hide-mss", "sets TCP_MAXSEG to --mss before connect, so the ClientHello leaves in small segments"),
    Window("hide-window", f"sets the smallest TCP_WINDOW_CLAMP. Caps downloads at {UNSCALED_WINDOW_KB} KB per round trip, auto skips it"),
    FastOpen("hide-syn", "sends the first ClientHello bytes inside the SYN (TCP Fast Open)"),
]
