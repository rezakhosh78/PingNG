import errno, mmap, os, select, socket, struct, tempfile, threading, time
from .log import CTX, clock, die, gap, kernel, packet, say, start_clock, watching
from .net import DecoyReached, mksock
from .tls import HANDSHAKE_RECORD, hello_bytes, seen_as, small_hello

MAX_HOPS = 40
HOPS_WAIT = 2.5
HOPS_SETTLE = 1.0
HOPS_POLL = 0.2
PROBE_TIMEOUT = 4
PROBE_ANSWER_WAIT = 1.5
PROBE_ANSWER_BYTES = 600
PROBE_JOIN_WAIT = 6.5
NORMAL_TTL = 64
ACK_WAIT_FLOOR = 0.4
ACK_WAIT_RTTS = 3
ACK_POLL = 0.005
QUEUE_POLL = 0.002
QUEUE_WAIT = 1.0
STAMP_WAIT = 1.0
TAIL_ACK_WAIT = 4.0
UNSENT_WAIT = 10.0
TTL_TRIES_UP = 4
TTL_TRIES_DOWN = 5
NEAR_HOPS = 2
FAR_HOPS = 30
TTL_MARGIN = 2
RESET_ON_CLOSE = struct.pack('ii', 1, 0)
POST_TTL_BREAK_1, POST_TTL_BREAK_2 = "PostTTLBreak_Method1", "PostTTLBreak_Method2"
BAND_ABOVE_DECOY = 4
HIGHEST_IP_TTL = 255

def server_hops(ip, port):
    ttl_of = {}
    try:
        for ttl in range(1, MAX_HOPS + 1):
            s = mksock()
            s.setblocking(False)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
            s.connect_ex((ip, port))
            ttl_of[s] = ttl
        start = time.time()
        connected = []
        while time.time() < start + HOPS_WAIT and ttl_of:
            for s in select.select([], list(ttl_of), [], HOPS_POLL)[1]:
                if s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0:
                    connected.append(ttl_of[s])
                s.close()
                del ttl_of[s]
            if connected and time.time() > start + HOPS_SETTLE:
                break
        say('HOPS', f"{MAX_HOPS} x connect() to {ip}:{port} with IP_TTL 1..{MAX_HOPS}: {len(connected)} completed, lowest IP_TTL {min(connected) if connected else 'none'}", at=clock())
        return min(connected) if connected else None
    finally:
        for s in ttl_of:
            s.close()

def firewall_hops(ip, port, sni, upto):
    hello = hello_bytes(sni, False)
    reacted = []
    reached = []

    def probe(ttl):
        s = mksock()
        s.settimeout(PROBE_TIMEOUT)
        try:
            s.connect((ip, port))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
            s.sendall(hello)
            s.settimeout(PROBE_ANSWER_WAIT)
            answer = s.recv(PROBE_ANSWER_BYTES)
            if answer[:1] == bytes([HANDSHAKE_RECORD]):
                reached.append(ttl)
            elif answer:
                reacted.append(ttl)
        except ConnectionResetError:
            reacted.append(ttl)
        except Exception:
            pass
        finally:
            s.close()
    probes = [threading.Thread(target=probe, args=(ttl,), daemon=True) for ttl in range(1, upto)]
    for thread in probes:
        thread.start()
    for thread in probes:
        thread.join(PROBE_JOIN_WAIT)
    listed = lambda ttls: f"IP_TTL {' '.join(map(str, sorted(ttls)))}" if ttls else 'none'
    say('HOPS', f"{upto - 1} x ClientHello sni={sni} len={len(hello)} with IP_TTL 1..{upto - 1}", under=[f"RST or non-TLS reply: {listed(reacted)}, TLS reply: {listed(reached)}"], at=clock())
    return (min(reacted) if reacted else None, min(reached) if reached else None)

def decoy_reaches(ip, port, hello, ttl):
    s = mksock()
    try:
        s.settimeout(PROBE_TIMEOUT)
        s.connect((ip, port))
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        wait = max(ACK_WAIT_FLOOR, ACK_WAIT_RTTS * tcp_info(s, RTT) / 1000000)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
        ack = tcp_info(s, BYTES_RECEIVED) + 1
        sent_at = clock()
        s.sendall(hello)
        end = time.time() + wait
        reached, seen = False, f"unacked after {wait * 1000:.0f} ms"
        while time.time() < end:
            if not tcp_info(s, NOTSENT) and not tcp_info(s, UNACKED):
                error = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                reached, seen = (None, f"SO_ERROR = {errno.errorcode.get(error, error)}") if error else (True, f"acked after {(clock() - sent_at) * 1000:.0f} ms")
                break
            time.sleep(ACK_POLL)
        fd = s.fileno()
        show_send(s, sent_at, 0, len(hello), seen_as(hello), call=f"connect(fd {fd}) = 0, setsockopt(fd {fd}, IP_TTL, {ttl}), send(fd {fd}, {len(hello)}) = {len(hello)}: {seen}", ttl=ttl, label='PROBE', base=0, ack=ack)
        return reached
    except OSError:
        return None
    finally:
        try:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, NORMAL_TTL)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, RESET_ON_CLOSE)
        except OSError:
            pass
        s.close()

def highest_dying_ttl(ip, port, white, hops):
    hello = small_hello(white)
    top = hops
    for _ in range(TTL_TRIES_UP):
        if decoy_reaches(ip, port, hello, top):
            break
        top += 1
    else:
        return None
    for ttl in range(top - 1, max(0, top - 1 - TTL_TRIES_DOWN), -1):
        reached = decoy_reaches(ip, port, hello, ttl)
        if reached is None:
            return None
        if not reached:
            return ttl
    return None

def discover_ttl(ip, port, sni, white):
    hops = server_hops(ip, port)
    if not hops:
        return (None, None, None, f"no connect() with IP_TTL 1..{MAX_HOPS} completed within {HOPS_WAIT} s: hop count unknown")
    firewall_at, nearer = firewall_hops(ip, port, sni, hops) if sni and hops > 1 else (None, None)
    if nearer:
        hops = nearer
    if firewall_at and firewall_at >= hops:
        firewall_at = None
    if not firewall_at and hops <= NEAR_HOPS:
        return (None, hops, None, f"server at {hops} hop(s): no room for an IP TTL decoy")
    dying = highest_dying_ttl(ip, port, white, hops) if white else None
    if dying:
        ttl = max(firewall_at or 1, dying - 1)
        seen = f", firewall reacts from IP_TTL {firewall_at}" if firewall_at else ''
        margin = f"{dying} - 1" if ttl == dying - 1 else 'the IP_TTL the firewall reacts from' if firewall_at else 'the lowest there is'
        return (ttl, hops, firewall_at, f"decoy ClientHello sni={white}: IP_TTL {dying + 1} acked, IP_TTL {dying} not acked{seen}: decoy IP_TTL {ttl} = {margin}")
    ttl = max(firewall_at or 1, hops - TTL_MARGIN)
    if hops > FAR_HOPS:
        return (ttl, hops, firewall_at, f"server at {hops} hops, more than {FAR_HOPS}: the path may drop low IP_TTL packets, --drop noop is the fallback: decoy IP_TTL {ttl}")
    seen = f"firewall reacts from IP_TTL {firewall_at}" if firewall_at else f"no firewall reaction for SNI {sni}" if sni else 'firewall not probed (no name given)'
    return (ttl, hops, firewall_at, f"server at {hops} hops, {seen}: decoy IP_TTL {ttl} = {hops} - {hops - ttl}")

TCP_MD5SIG = 14
MD5_KEY = b'sni-spoofing-plus'
MD5_TRIAL_KEY = b'x'
MD5_KEY_ROOM = 80
MD5_ADDRESS_PADDING = 120
MD5_REFUSED = "refuses the TCP MD5 signature option"
IP_OPTION_NOPS = b'\x01\x01\x01\x01'
LOOPBACK = '127.0.0.1'

def connected_peer(s):
    try:
        return s.getpeername()
    except OSError as e:
        if e.errno != errno.ENOTCONN:
            raise
        pending = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) or errno.ECONNRESET
        raise OSError(pending, os.strerror(pending))

def md5_key(ip, port, key):
    return struct.pack('H', socket.AF_INET) + struct.pack('!H', port) + socket.inet_aton(ip) + bytes(MD5_ADDRESS_PADDING) + struct.pack('BBHi', 0, 0, len(key), 0) + key.ljust(MD5_KEY_ROOM, b'\x00')

class Drop:
    key = ""
    option = ""
    ttl = None
    auto = False
    tcp_only = False
    label = ""
    mark = ""
    ramp = False
    low_band = False

    def before_connect(self, s):
        pass

    def start(self, s):
        pass

    def stop(self, s, normal_ttl):
        pass

    def start_call(self, fd):
        return ""

    def stop_call(self, fd, normal_ttl):
        return ""

    def __str__(self):
        return self.key

    def __eq__(self, other):
        return isinstance(other, Drop) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

class NotUsed(Drop):
    key = "not used"

class AutoTtl(Drop):
    key = "auto"
    auto = True

class TtlDrop(Drop):
    label = "TTL"

    def __init__(self, ttl):
        self.ttl = ttl
        self.key = f"ttl={ttl}"
        self.option = f"--drop ttl --ttl {ttl}"

    def start(self, s):
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, self.ttl)

    def stop(self, s, normal_ttl):
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, normal_ttl)

    def start_call(self, fd):
        return f"setsockopt(fd {fd}, IP_TTL, {self.ttl})"

    def stop_call(self, fd, normal_ttl):
        return f"setsockopt(fd {fd}, IP_TTL, {normal_ttl})"

class RampTtl(AutoTtl):
    key = POST_TTL_BREAK_1
    option = f"--drop {POST_TTL_BREAK_1}"
    ramp = True

class LowBandAuto(AutoTtl):
    key = POST_TTL_BREAK_2
    option = f"--drop {POST_TTL_BREAK_2}"
    low_band = True

class LowBandTtl(TtlDrop):
    low_band = True

    def __init__(self, ttl):
        super().__init__(ttl)
        self.band = min(HIGHEST_IP_TTL, ttl + BAND_ABOVE_DECOY)
        self.key = f"{POST_TTL_BREAK_2} ttl={ttl} band={self.band}"
        self.option = f"--drop {POST_TTL_BREAK_2} --ttl {ttl}"

    def before_connect(self, s):
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, self.band)

class Md5Drop(Drop):
    key = "md5"
    option = "--drop md5"
    tcp_only = True
    label = "MD5"
    mark = "options [md5]"

    def start(self, s):
        ip, port = connected_peer(s)
        try:
            s.setsockopt(socket.IPPROTO_TCP, TCP_MD5SIG, md5_key(ip, port, MD5_KEY))
        except OSError as e:
            raise OSError(e.errno, f"this kernel {MD5_REFUSED} ({e.strerror}); use --drop ttl")

    def stop(self, s, normal_ttl):
        ip, port = connected_peer(s)
        try:
            s.setsockopt(socket.IPPROTO_TCP, TCP_MD5SIG, md5_key(ip, port, b''))
        except OSError:
            pass

    def start_call(self, fd):
        return f"setsockopt(fd {fd}, TCP_MD5SIG, key of {len(MD5_KEY)} bytes)"

    def stop_call(self, fd, normal_ttl):
        return f"setsockopt(fd {fd}, TCP_MD5SIG, key of 0 bytes)"

class NoopDrop(Drop):
    key = "noop"
    option = "--drop noop"
    label = "IPOPT"
    mark = "IP options [nop,nop,nop,nop]"

    def start(self, s):
        s.setsockopt(socket.IPPROTO_IP, socket.IP_OPTIONS, IP_OPTION_NOPS)

    def stop(self, s, normal_ttl):
        s.setsockopt(socket.IPPROTO_IP, socket.IP_OPTIONS, b'')

    def start_call(self, fd):
        return f"setsockopt(fd {fd}, IP_OPTIONS, {IP_OPTION_NOPS.hex()})"

    def stop_call(self, fd, normal_ttl):
        return f"setsockopt(fd {fd}, IP_OPTIONS, none)"

DROPS = {"ttl": AutoTtl, "noop": NoopDrop, "md5": Md5Drop, POST_TTL_BREAK_1: RampTtl, POST_TTL_BREAK_2: LowBandAuto}

def drop_without_ttl():
    trial = socket.socket()
    try:
        trial.setsockopt(socket.IPPROTO_TCP, TCP_MD5SIG, md5_key(LOOPBACK, 0, MD5_TRIAL_KEY))
        return Md5Drop()
    except OSError:
        return NoopDrop()
    finally:
        trial.close()

def resolve_drop(a, name, udp=False):
    if not a.drop.auto:
        return
    a.drop_measured = True
    wanted = a.drop
    start_clock()
    say('HOPS', f"measuring the path to {a.ip}:{a.port}{' over TCP, for the UDP relay' if udp else ''}", always=True)
    ttl, hops, firewall_at, why = discover_ttl(a.ip, a.port, name, None if udp else a.sni)
    if udp and not hops:
        die(f"cannot measure the hop count: nothing answers on TCP port {a.port} of {a.ip}", "give the decoy TTL yourself with --ttl N (measure it with: sni-spoofing-plus hops --ip IP --port a-TCP-port-that-answers), or use --drop noop")
    a.path_ttl, a.path_hops, a.path_firewall, a.ramp = ttl, hops, firewall_at, wanted.ramp
    if wanted.low_band and not ttl:
        die(f"{wanted.option} needs a decoy TTL, and none could be measured: {why}", "give it yourself with --ttl N")
    a.drop = LowBandTtl(ttl) if wanted.low_band else TtlDrop(ttl) if ttl else NoopDrop() if udp else drop_without_ttl()
    say('DROP', f"{why} -> {a.drop.option}", always=True)
    gap()

SND_MSS, UNACKED, RTT, RETRANS, BYTES_ACKED, BYTES_RECEIVED, SEGS_OUT, SEGS_IN, NOTSENT, BYTES_SENT, BYTES_RETRANS = 16, 24, 68, 100, 120, 128, 136, 140, 144, 200, 208
WIDE_FIELDS = (BYTES_ACKED, BYTES_RECEIVED, BYTES_SENT, BYTES_RETRANS)
TCP_INFO_BYTES = 216
SYN_IN_BYTES_ACKED = 1
COUNTERS = {"sent": SEGS_OUT, "received": SEGS_IN, "unacked": UNACKED, "retrans": RETRANS, "retrans_bytes": BYTES_RETRANS, "acked": BYTES_ACKED, "notsent": NOTSENT,
            "rtt_us": RTT, "mss": SND_MSS, "bytes_received": BYTES_RECEIVED, "bytes_sent": BYTES_SENT}

def read_tcp_info(s):
    return s.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, TCP_INFO_BYTES)

def info_field(info, offset, missing=0):
    kind = "Q" if offset in WIDE_FIELDS else "I"
    return struct.unpack_from(kind, info, offset)[0] if len(info) >= offset + struct.calcsize(kind) else missing

def tcp_info(s, offset, missing=0):
    return info_field(read_tcp_info(s), offset, missing)

def counters(s):
    info = read_tcp_info(s)
    c = {name: info_field(info, offset) for name, offset in COUNTERS.items()}
    c["acked"] = max(0, c["acked"] - SYN_IN_BYTES_ACKED)
    return c

def stream_position(c):
    return c["bytes_sent"] - c["retrans_bytes"] + c["notsent"]

def mark_stream(s):
    CTX.base = stream_position(counters(s)) if watching() else 0

def show_kernel(s):
    if not watching():
        return
    try:
        kernel(counters(s))
    except OSError:
        pass

def peer_of(s):
    try:
        return s.getpeername()
    except OSError:
        return getattr(CTX, "peer", ("?", 0))

def show_send(s, at, begin, end, what="", call="", ttl=None, flags="P.", urg=None, options="", note="", label='SEND', base=None, ack=None):
    if not watching():
        return
    try:
        c = counters(s)
        base = getattr(CTX, "base", 0) if base is None else base
        size = end - begin
        if c["mss"] and size > c["mss"]:
            note = "; ".join(x for x in (note, f"more than one TCP segment (MSS {c['mss']})") if x)
        ttl = s.getsockopt(socket.IPPROTO_IP, socket.IP_TTL) if ttl is None else ttl
        line = packet(s.getsockname(), peer_of(s), base + begin, base + end, ttl, what, c["bytes_received"] + 1 if ack is None else ack, flags, urg, options, note)
        say(label, call or f"send(fd {s.fileno()}, {size}) = {size}", at=at, packets=[line])
    except OSError:
        pass

def show_last_send(s, at, size, what="", **more):
    if not watching():
        return
    try:
        end = stream_position(counters(s))
    except OSError:
        return
    show_send(s, at, end - size, end, what, base=0, **more)

SO_TIMESTAMPING, IP_RECVERR = 37, 11
STAMP_TX_SOFTWARE, STAMP_SOFTWARE, STAMP_OPT_ID, STAMP_OPT_TSONLY = 2, 16, 128, 2048
SOFTWARE_SEND_STAMPS = STAMP_TX_SOFTWARE | STAMP_SOFTWARE | STAMP_OPT_ID | STAMP_OPT_TSONLY
STAMP_ORIGIN, STAMP_SENT = 4, bytes(4)
STAMP_ORIGIN_AT, STAMP_INFO_AT, STAMP_INFO_END = 4, 8, 12
ERROR_QUEUE_BYTES, ERROR_QUEUE_CONTROL_BYTES = 64, 512
ROUTER_DROPPED = (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EPROTO, errno.ENOPROTOOPT)
MEMFD_NAME = 'sni-spoofing-plus'

def request_send_stamps(s):
    try:
        s.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING, SOFTWARE_SEND_STAMPS)
        return True
    except OSError:
        return False

def count_send_stamps(s, wait):
    end = time.time() + wait
    n = 0
    old = s.gettimeout()
    s.settimeout(0)
    try:
        while True:
            try:
                for level, kind, data in s.recvmsg(ERROR_QUEUE_BYTES, ERROR_QUEUE_CONTROL_BYTES, socket.MSG_ERRQUEUE)[1]:
                    if level == socket.IPPROTO_IP and kind == IP_RECVERR and len(data) >= STAMP_INFO_END and data[STAMP_ORIGIN_AT] == STAMP_ORIGIN and data[STAMP_INFO_AT:STAMP_INFO_END] == STAMP_SENT:
                        n += 1
            except OSError:
                if n or time.time() >= end:
                    return n
                time.sleep(QUEUE_POLL)
    finally:
        s.settimeout(old)

def quiet_error_queue(s):
    try:
        s.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING, 0)
        s.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 0)
    except OSError:
        return
    count_send_stamps(s, 0)

def wait_until_sent_and_acked(s, resent_before):
    moved = time.time()
    queued = tcp_info(s, NOTSENT)
    resent_at = None
    while True:
        info = read_tcp_info(s)
        unsent = info_field(info, NOTSENT)
        if resent_at is None and info_field(info, BYTES_RETRANS) > resent_before:
            resent_at = clock()
        if unsent < queued:
            queued, moved = unsent, time.time()
        if not unsent and not info_field(info, UNACKED):
            return resent_at
        if time.time() - moved >= (UNSENT_WAIT if unsent else TAIL_ACK_WAIT):
            return resent_at
        time.sleep(ACK_POLL)

# Android timing based on PattNG Xray Decoy222 (be084ade21cd).
# Some Android kernels accept SO_TIMESTAMPING but never deliver a TX stamp.
def settle_seconds(s):
    info = read_tcp_info(s)
    micros = info_field(info, RTT) + info_field(info, RTT + 4)
    return min(.500, max(.005, micros / 1_000_000))

def tx_memory(s):
    try:
        # SK_MEMINFO_WMEM_ALLOC is the third native u32, not WMEM_QUEUED.
        buf = s.getsockopt(socket.SOL_SOCKET, getattr(socket, 'SO_MEMINFO', 55), 36)
        return struct.unpack_from('=I', buf, 8)[0] if len(buf) >= 12 else 0
    except OSError:
        return 0

def wait_for_dispatch(s):
    deadline = time.monotonic() + QUEUE_WAIT
    while tcp_info(s, NOTSENT) or tx_memory(s):
        if time.monotonic() >= deadline:
            raise socket.timeout('TCP transmit queue still busy')
        time.sleep(.001)

def adaptive_write(s, fd, mapped, real, drop, normal_ttl, tail):
    delay = settle_seconds(s)
    begin = time.monotonic()
    drop.start(s)
    try:
        sent = 0
        while sent < len(real):
            n = os.sendfile(s.fileno(), fd, sent, len(real)-sent)
            if not n:
                raise OSError('Incomplete TCP send')
            sent += n
        wait_for_dispatch(s)
        queued = time.monotonic() - begin
        time.sleep(delay)
        before = counters(s)
        mapped[:] = real
    finally:
        drop.stop(s, normal_ttl)
    say('QUEUE', f'Adaptive dispatch {queued*1000:.1f} ms, settle {delay*1000:.1f} ms')
    if not before['unacked'] and not before['notsent']:
        raise DecoyReached('Peer acknowledged the decoy before swap')
    if tail:
        s.sendall(tail)
    # Let the normal relay observe the reply. Do not block on a second ACK
    # timer after the first write or replay any client bytes.

def swap_send(s, real, decoy, a, tail, offset=0, what=""):
    normal_ttl = s.getsockopt(socket.IPPROTO_IP, socket.IP_TTL)
    drop = a.drop
    fd = path = mapped = None
    out, n, what = s.fileno(), len(real), what or seen_as(real)
    try:
        try:
            fd, made = os.memfd_create(MEMFD_NAME), "memfd_create"
        except (AttributeError, OSError):
            (fd, path), made = tempfile.mkstemp(prefix=MEMFD_NAME + '-'), "mkstemp"
        if len(decoy) != len(real):
            raise OSError(f"internal error: the decoy has {len(decoy)} bytes and the bytes it stands for {len(real)}")
        wrote = os.write(fd, decoy)
        if wrote != len(decoy):
            raise OSError(f"write stored {wrote} of {len(decoy)} decoy bytes")
        mapped = mmap.mmap(fd, len(real))
        t0 = time.time()
        while tcp_info(s, NOTSENT) and time.time() - t0 < QUEUE_WAIT:
            time.sleep(QUEUE_POLL)
        if getattr(a,'adaptive_send',False):
            if tcp_info(s, NOTSENT):
                raise socket.timeout('Previous TCP write still queued')
            return adaptive_write(s,fd,mapped,real,drop,normal_ttl,tail)
        drop.start(s)
        stamped = request_send_stamps(s)
        s.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 1)
        sent_at = clock()
        sent = os.sendfile(out, fd, 0, len(real))
        if sent != len(real):
            raise OSError(f"sendfile sent {sent} of {len(real)} decoy bytes")
        t0 = time.time()
        stamps = count_send_stamps(s, STAMP_WAIT) if stamped else 0
        while not stamps and tcp_info(s, NOTSENT) and (time.time() - t0 < QUEUE_WAIT):
            time.sleep(QUEUE_POLL)
        unsent = tcp_info(s, NOTSENT)
        queue_ms = (time.time() - t0) * 1000
        if unsent > len(decoy):
            left = f": the decoy and {unsent - len(decoy)} bytes written before it not sent yet"
        elif unsent:
            left = ": the decoy not sent yet" if unsent == len(decoy) else f": the last {unsent} decoy bytes not sent yet"
        else:
            left = ""
        gap()
        say('FILE', f"{made} = fd {fd}, write(fd {fd}, {len(decoy)}) = {wrote}, mmap(fd {fd}, {n})")
        say(drop.label, drop.start_call(out))
        say('ICMP', f"setsockopt(fd {out}, IP_RECVERR, 1)")
        show_send(s, sent_at, offset, offset + n, f"decoy, {seen_as(decoy)}", call=f"sendfile(fd {out} <- fd {fd}, offset 0, {n}) = {sent}", ttl=drop.ttl or normal_ttl, options=drop.mark)
        say('QUEUE', f"SO_TIMESTAMPING {f'tx stamps {stamps}' if stamped else 'refused'}, notsent {unsent}, {queue_ms:.0f} ms after sendfile{left}", at=clock())
        if stamped:
            s.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING, 0)
        time.sleep(a.pause / 1000)
        before = counters(s)
        acked_before_swap = not unsent and not before["unacked"]
        swap_at = clock()
        mapped[:] = real
        mapped.flush()
        late = tcp_info(s, NOTSENT)
        drop.stop(s, normal_ttl)
        swapped = counters(s)
        retransmits_before = tcp_info(s, RETRANS, -1)
        gap()
        kernel(before, [f"read before the swap: decoy {'acked' if acked_before_swap else 'not acked'} within {a.pause} ms"])
        if late >= len(decoy):
            say('NOTE', f"swap skipped, the decoy was never sent: notsent {late} after {a.pause} ms pause, decoy {len(decoy)} bytes. mmap[0:{n}] overwritten, the real bytes are sent in its place", at=swap_at)
        else:
            partly = f"; only the first {len(decoy) - late} decoy bytes were sent" if late else ""
            say('SWAP', f"mmap[0:{n}] overwritten after {a.pause} ms pause: {seen_as(decoy)} -> {what}{partly}", at=swap_at)
        say(drop.label, drop.stop_call(out, normal_ttl))
        count_send_stamps(s, 0)
        s.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 0)
        e = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if e and e not in ROUTER_DROPPED:
            raise OSError(e, os.strerror(e))
        if e:
            say('ICMP', f"SO_ERROR = {errno.errorcode.get(e, e)} ({'ICMP time exceeded or host unreachable' if e == errno.EHOSTUNREACH else os.strerror(e)})", at=clock())
        t1 = time.time()
        tail_at = clock()
        if tail:
            s.sendall(tail)
            show_send(s, tail_at, offset + n, offset + n + len(tail), f"the {len(tail)} bytes after the swapped range")
        resent_at = wait_until_sent_and_acked(s, swapped["retrans_bytes"])
        count_send_stamps(s, 0)
        e = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if e and e != errno.EHOSTUNREACH:
            raise OSError(e, os.strerror(e))
        queued = tcp_info(s, NOTSENT)
        if queued:
            raise socket.timeout(f"notsent {queued} and unchanged for {UNSENT_WAIT:.0f} s: the server is not taking the first bytes")
        if tcp_info(s, UNACKED):
            raise socket.timeout(f'the ClientHello was not acked within {TAIL_ACK_WAIT:.0f} s')
        retransmits = tcp_info(s, RETRANS, -1)
        resent = counters(s)["retrans_bytes"] - swapped["retrans_bytes"]
        if not unsent and (acked_before_swap or (retransmits_before >= 0 and retransmits == retransmits_before)):
            raise DecoyReached(f"the decoy reached the server ({drop.option}): {'acked before the swap' if acked_before_swap else 'acked with tcpi_total_retrans +0'}, so the server has the decoy and not the real ClientHello")
        if resent > 0 or (retransmits_before >= 0 and retransmits > retransmits_before):
            counted = f", tcpi_total_retrans +{retransmits - retransmits_before}" if retransmits_before >= 0 and retransmits >= 0 else ''
            show_send(s, resent_at, offset, offset + n, what, call=f"kernel retransmission from the mmap: tcpi_bytes_retrans +{resent}{counted}", ttl=normal_ttl, label='RESEND', ack=swapped["bytes_received"] + 1)
        say('ACK', f"unacked 0, notsent 0, {(time.time() - t1) * 1000:.0f} ms after the swap", at=clock())
    finally:
        try:
            drop.stop(s, normal_ttl)
        except OSError:
            pass
        if not getattr(a,"adaptive_send",False):
            quiet_error_queue(s)
        if mapped is not None:
            mapped.close()
        if fd is not None:
            os.close(fd)
        if path:
            os.unlink(path)
