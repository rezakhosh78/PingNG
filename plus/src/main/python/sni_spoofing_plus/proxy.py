from contextlib import nullcontext
from .health import HealthyList, verify_route, IPFailover
import copy, errno, os, select, signal, socket, struct, sys, threading, time
from .log import EXIT_INTERRUPTED, LABEL_WIDTH, clock, datagram, die, gap, jlog, say, start_clock, ts
from .net import CONNECTING, DecoyReached, check_reach, explain, mksock
from .tls import HANDSHAKE_HEADER, HANDSHAKE_RECORD, RANDOM_BYTES, RECORD_HEADER, VERSION_BYTES, record_end, sni_span
from .drop import ERROR_QUEUE_BYTES, ERROR_QUEUE_CONTROL_BYTES, IP_RECVERR, RTT, NotUsed, TtlDrop, count_send_stamps, discover_ttl, drop_without_ttl, resolve_drop, show_last_send, tcp_info
from .methods import METHODS
from .methods.base import CONNECT_TIMEOUT
from .methods.host import CannotFollow, request_summary

LISTEN_ADDRESS = "127.0.0.1"
LISTEN_BACKLOG = 64
FIRST_BYTES_WAIT = 10
MORE_FIRST_BYTES_WAIT = 0.05
FIRST_READ_BYTES = 16384
READ_BYTES = 65536
KEEPALIVE = ((socket.TCP_KEEPIDLE, 60), (socket.TCP_KEEPINTVL, 10), (socket.TCP_KEEPCNT, 3))
ACCEPT_RETRY_WAIT = 1
TLS_MAJOR_VERSION = 3
START_OF_HANDSHAKE_RECORD = bytes([HANDSHAKE_RECORD, TLS_MAJOR_VERSION])
CHANGE_CIPHER_SPEC = b"\x14\x03\x03\x00\x01\x01"
SERVER_HELLO = 0x02
SERVER_RANDOM_AT = RECORD_HEADER + HANDSHAKE_HEADER + VERSION_BYTES
SERVER_RANDOM_END = SERVER_RANDOM_AT + RANDOM_BYTES
HELLO_RETRY_RANDOM = bytes.fromhex("cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c")
DATAGRAM_BYTES = 65535
DATAGRAMS_PER_TURN = 64
UDP_RECEIVE_BUFFER = 8 << 20
UDP_IDLE = 120
UDP_POLL = 10
QUIC_LONG_HEADER = 0x80
QUIC_VERSION_END = 5
DECOYS_REACHED_BEFORE_SWITCH = 3
TTL_STEP_DOWN = 2
SENT_NOTHING = "client sent nothing"
CLIENT_SIDE = "client side"
RELAYING = "while relaying"
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
PEER_GONE = (ConnectionResetError, BrokenPipeError, TimeoutError)
POLL_TROUBLE = select.POLLERR | select.POLLHUP | select.POLLNVAL

def readable(socks, seconds):
    poll = select.poll()
    for s in socks:
        poll.register(s, select.POLLIN)
    ready = {fd for fd, event in poll.poll(seconds * 1000) if event & select.POLLIN}
    return [s for s in socks if s.fileno() in ready]

def part_of_handshake_record(data):
    if data[:len(START_OF_HANDSHAKE_RECORD)] != START_OF_HANDSHAKE_RECORD[:len(data)]:
        return False
    return len(data) < RECORD_HEADER or len(data) < record_end(data)

def is_hello_retry(reply):
    return reply[:1] == bytes([HANDSHAKE_RECORD]) and reply[RECORD_HEADER:RECORD_HEADER + 1] == bytes([SERVER_HELLO]) and reply[SERVER_RANDOM_AT:SERVER_RANDOM_END] == HELLO_RETRY_RANDOM

def ignore_stop_signals():
    for number in STOP_SIGNALS:
        signal.signal(number, signal.SIG_IGN)

def end_with_threads(last_line):
    ignore_stop_signals()
    try:
        sys.stdout.flush()
        output = sys.stdout.fileno()
        kept = os.dup(output)
        os.dup2(os.open(os.devnull, os.O_WRONLY), output)
        os.write(kept, last_line.encode())
    except (OSError, ValueError):
        pass
    os._exit(EXIT_INTERRUPTED)

class DecoyWatch:
    def __init__(self):
        self.lock = threading.Lock()
        self.reached = 0

    def server_replied(self):
        self.reached = 0

    def decoy_reached(self, a, used):
        if not self.lock.acquire(False):
            return
        try:
            if used != a.drop:
                return
            self.reached += 1
            if self.reached >= DECOYS_REACHED_BEFORE_SWITCH and a.drop.ttl:
                new = drop_without_ttl()
                a.drop_measured = False
                say('DROP', f"the decoy reached the server {self.reached} times in a row, also after a new measurement (the path may rewrite IP TTL) -> {new.option} (was {a.drop.option})", at=clock(), always=True)
            else:
                say('HOPS', f"the decoy reached the server: measuring the path to {a.ip}:{a.port} again", at=clock(), always=True)
                ttl, _, _, why = discover_ttl(a.ip, a.port, None, a.sni)
                kind = type(a.drop) if a.drop.ttl else TtlDrop
                new = kind(ttl) if ttl else drop_without_ttl()
                if new == a.drop and ttl and ttl > TTL_STEP_DOWN:
                    new = kind(ttl - TTL_STEP_DOWN)
                say('DROP', f"{why} -> {new.option} (was {a.drop.option})", at=clock(), always=True)
            a.drop = new
        finally:
            self.lock.release()

class Pipe:
    def __init__(self, source, dest, sender, receiver):
        self.source, self.dest, self.sender, self.receiver = source, dest, sender, receiver
        self.waiting = b""
        self.open = True
        self.ended = False

class Relay:
    def __init__(self, a, method, watch, client, number):
        self.shared, self.a, self.method, self.watch, self.client, self.number = a, copy.copy(a), method, watch, client, number
        self.held = b""
        self.server = None
        self.up = self.down = None
        self.rewriter = method.rewriter(a)
        self.rewrite_shown = False
        self.second_hello_possible = not method.plain_http
        self.reply_start = b""
        self.server_closed = False
        self.stage = f"while waiting for the first bytes (the {CLIENT_SIDE} of the proxy)"
        self.started = time.time()
        self.total = 0
        self.record = {"type": "result", "mode": "proxy", "conn": number, "method": method.name, "server": f"{a.ip}:{a.port}", "drop": a.drop, "result": "no reply"}

    def out(self, label, text):
        say(label, text, at=clock(), always=True)

    def opened(self):
        try:
            peer = "%s:%d" % self.client.getpeername()
        except OSError:
            peer = "a client that is gone"
        return f"accept = fd {self.client.fileno()} from {peer} at {ts(self.started)}"

    def run(self):
        start_clock(self.started, conn=self.number)
        try:
            first = self.first_bytes()
            if first:
                self.open_server(first)
                self.copy()
        except Exception as e:
            self.failed(e)
        finally:
            if (getattr(self.shared, 'health_list', None) and self.record.get('first_bytes')
                    and 'reply_ms' not in self.record):
                self.shared.health_list.invalidate(self.a.sni)
            self.record["bytes"] = self.total
            self.record["seconds"] = round(time.time() - self.started, 3)
            jlog(self.record)
            self.client.close()
            if self.server:
                self.server.close()

    def first_bytes(self):
        c = self.client
        c.settimeout(FIRST_BYTES_WAIT)
        try:
            first = c.recv(FIRST_READ_BYTES)
        except socket.timeout:
            self.record["result"] = SENT_NOTHING
            self.out('CONN', f"{self.opened()}, recv(fd {c.fileno()}): nothing within {FIRST_BYTES_WAIT} s, closed")
            return b""
        if not first:
            self.record["result"] = SENT_NOTHING
            self.out('CONN', f"{self.opened()}, recv(fd {c.fileno()}) = 0: closed by the client with no data")
            return b""
        # TLS records are length-prefixed. Only unframed data needs a grace period.
        if first[0] != HANDSHAKE_RECORD and readable([c], MORE_FIRST_BYTES_WAIT):
            first += c.recv(FIRST_READ_BYTES)
        wait_until = time.time() + FIRST_BYTES_WAIT
        while part_of_handshake_record(first):
            if not readable([c], max(0, wait_until - time.time())):
                self.out('NOTE', f"the rest of the TLS record not received within {FIRST_BYTES_WAIT} s: continuing with {len(first)} bytes")
                break
            more = c.recv(FIRST_READ_BYTES)
            if not more:
                break
            first += more
        return first

    def rewritten(self, data):
        if not self.rewriter:
            return data
        sent = self.rewriter.feed(data)
        if sent and not self.rewrite_shown:
            self.rewrite_shown = True
            self.out('HTTP', "first request sent unchanged" if sent == data else f"first request rewritten: {request_summary(sent)}")
        return sent

    def open_server(self, first):
        a, method = self.a, self.method
        received = len(first)
        self.out('CONN', f"{self.opened()}, first {received} bytes{method.first_bytes_note(first)}")
        first = self.rewritten(first)
        if not first:
            self.out('HTTP', f"request head not complete: 0 bytes sent, {received} held")
        span = sni_span(first)
        original_sni = first[span[0]:span[1]].decode("latin1") if span else ""
        self.record["name"] = original_sni
        self.record["first_bytes"] = len(first)
        if method.decoy and span:
            self.record["sni_original"] = original_sni
            self.record["sni_decoy"] = a.sni
            self.record["sni_method"] = method.name
            self.record["sni_build"] = "awaiting-method-build-event"
            self.record["sni_send"] = "pending"
            self.record["sni_server_reply"] = "pending"
            self.out("SNI", f"IN original={original_sni} selected={a.sni} method={method.name} status=received")
        elif method.decoy:
            self.record["sni_status"] = "skipped-no-clienthello-sni"
            self.out("SNI", f"SKIP method={method.name} reason=no-SNI-extension-in-client-first-bytes")
        self.stage = CONNECTING
        gap()
        if self.server is None:
            self.server = method.connect(a.ip, a.port, a)
        self.connected = time.time()
        self.record["connect_ms"] = round(tcp_info(self.server, RTT) / 1000)
        method.show_connected(self.server, a.ip, a.port, a, self.connected - self.started)
        gap()
        self.stage = "while sending the first bytes"
        method.send_first(self.server, first, a)
        if self.record.get("sni_decoy"):
            # SNI BUILD is emitted by the selected method only after it has
            # constructed the replacement. This event records the separate
            # successful return of the socket-write path.
            self.record["sni_build"] = "see-SNI-BUILD-event"
            self.record["sni_send"] = "socket-write-completed"
            self.out("SNI", f"SEND original={self.record['sni_original']} selected={self.record['sni_decoy']} method={method.name} status=socket-write-completed")
        gap()
        self.total = received
        self.record["method_ms"] = round((time.time() - self.connected) * 1000)
        for s in (self.client, self.server):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for option, value in KEEPALIVE:
                s.setsockopt(socket.IPPROTO_TCP, option, value)

    def copy(self):
        client, server = self.client, self.server
        self.up, self.down = Pipe(client, server, "client", "server"), Pipe(server, client, "server", "client")
        pipes = (self.up, self.down)
        names = {client: "client", server: "server"}
        hung_up = set()
        for s in names:
            s.setblocking(False)
        first_deadline = time.monotonic() + CONNECT_TIMEOUT
        poll = select.poll()
        registered = {}
        while not all(pipe.ended for pipe in pipes):
            wanted = {client: 0, server: 0}
            for pipe in pipes:
                if pipe.waiting:
                    wanted[pipe.dest] |= select.POLLOUT
                elif pipe.open:
                    wanted[pipe.source] |= select.POLLIN
            for s, events in wanted.items():
                if not events and s in hung_up:
                    if s in registered:
                        poll.unregister(s)
                        del registered[s]
                elif registered.get(s) != events:
                    poll.register(s, events)
                    registered[s] = events
            if (self.method.decoy and getattr(self.a, 'adaptive_send', False)
                    and 'reply_ms' not in self.record):
                remaining = first_deadline - time.monotonic()
                if remaining <= 0:
                    self.stage = 'waiting for the initial TLS reply'
                    raise socket.timeout('No initial TLS reply')
                ready = dict(poll.poll(max(1, int(remaining * 1000))))
            else:
                ready = dict(poll.poll())
            for pipe in pipes:
                if pipe.waiting:
                    if ready.get(pipe.dest.fileno()):
                        self.write(pipe)
                elif pipe.open and ready.get(pipe.source.fileno(), 0) & select.POLLIN:
                    self.read(pipe)
            for s, name in names.items():
                event = ready.get(s.fileno(), 0)
                if event & POLL_TROUBLE and not event & wanted[s]:
                    self.trouble(s, name, hung_up)
        self.out('CLOSE', f"closed by both sides, {self.total} bytes relayed in {time.time() - self.started:.1f} s")

    def trouble(self, s, name, hung_up):
        self.stage = f"{RELAYING} (the {name} side of the proxy)"
        error = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if error:
            raise OSError(error, os.strerror(error))
        count_send_stamps(s, 0)
        hung_up.add(s)

    def read(self, pipe):
        self.stage = f"{RELAYING} (the {pipe.sender} side of the proxy)"
        try:
            data = pipe.source.recv(READ_BYTES)
        except BlockingIOError:
            return
        self.stage = f"{RELAYING} (the {pipe.receiver} side of the proxy)"
        if not data:
            pipe.open = False
            if pipe is self.up and self.rewriter:
                self.rewriter.client_closed()
            self.server_closed = pipe is self.down or self.server_closed
            return self.pass_end(pipe)
        self.total += len(data)
        pipe.waiting = memoryview(self.from_client(data) if pipe is self.up else self.from_server(data))
        if pipe.waiting:
            self.write(pipe)

    def write(self, pipe):
        self.stage = f"{RELAYING} (the {pipe.receiver} side of the proxy)"
        try:
            sent = pipe.dest.send(pipe.waiting)
        except BlockingIOError:
            return
        pipe.waiting = b"" if sent == len(pipe.waiting) else pipe.waiting[sent:]
        if not pipe.waiting and not pipe.open:
            self.pass_end(pipe)

    def pass_end(self, pipe):
        pipe.ended = True
        if not all(other.ended for other in (self.up, self.down)):
            self.out('FIN', f"recv(fd {pipe.source.fileno()}) = 0: FIN from the {pipe.sender}, {self.total} bytes relayed so far; shutdown(fd {pipe.dest.fileno()}, SHUT_WR)")
            pipe.dest.shutdown(socket.SHUT_WR)

    def from_server(self, data):
        if "reply_ms" not in self.record:
            self.watch.server_replied()
            self.record["reply_ms"] = round((time.time() - self.connected) * 1000)
            self.record["result"] = "ok"
            self.out('REPLY', f"recv(fd {self.server.fileno()}) = {len(data)}: first bytes from the server, {self.record['reply_ms']} ms after connect (rtt at connect {self.record['connect_ms']} ms, first bytes sent in {self.record['method_ms']} ms){self.method.result_note(self.server)}")
            if self.record.get("sni_decoy"):
                self.record["sni_server_reply"] = "received"
                self.out("SNI", f"RESULT original={self.record['sni_original']} selected={self.record['sni_decoy']} server_first_bytes=received status=reply-received tls-handshake=not-verified")
        if self.second_hello_possible:
            self.reply_start = (self.reply_start + data)[:SERVER_RANDOM_END]
        if self.rewriter:
            freed = self.rewriter.watch(data)
            if freed and self.up.open:
                self.up.waiting = memoryview(bytes(self.up.waiting) + freed)
        return data

    def from_client(self, data):
        if self.second_hello_possible and "reply_ms" in self.record:
            data, self.held = self.held + data, b""
            hello = data[len(CHANGE_CIPHER_SPEC):] if data.startswith(CHANGE_CIPHER_SPEC) else data
            waiting = CHANGE_CIPHER_SPEC.startswith(data) or not hello or part_of_handshake_record(hello)
            if is_hello_retry(self.reply_start) and waiting:
                self.held = data
                return b""
            self.second_hello_possible = False
            if self.second_hello(data):
                return b""
        return self.rewritten(data)

    def second_hello(self, data):
        skip = len(CHANGE_CIPHER_SPEC) if data.startswith(CHANGE_CIPHER_SPEC) else 0
        hello = data[skip:]
        if not is_hello_retry(self.reply_start) or not sni_span(hello) or len(hello) < record_end(hello):
            return False
        self.record["hello2"] = True
        self.out('HELLO2', f"second ClientHello, {len(hello)} bytes, after a HelloRetryRequest: {self.method.on_second_hello}")
        self.stage = "while sending the second ClientHello"
        self.server.settimeout(CONNECT_TIMEOUT)
        try:
            at = clock()
            self.server.sendall(data[:skip])
            if skip:
                show_last_send(self.server, at, skip, "TLS record ChangeCipherSpec")
            self.method.send_first(self.server, hello, self.a)
        finally:
            self.server.setblocking(False)
        return True

    def failed(self, e):
        if self.record.get("sni_decoy") and self.record.get("sni_send") == "pending":
            self.record["sni_send"] = "failed-before-write-completed"
        if self.record.get("sni_decoy") and self.record.get("sni_server_reply") == "pending":
            self.record["sni_server_reply"] = "not-received"
            self.out("SNI", f"RESULT original={self.record['sni_original']} selected={self.record['sni_decoy']} server_first_bytes=not-received error={type(e).__name__}:{e} tls-handshake=not-verified")
        if isinstance(e, DecoyReached) and self.shared.drop_measured:
            self.watch.decoy_reached(self.shared, self.a.drop)
        if isinstance(e, CannotFollow):
            self.record["result"] = f"not sent: {e}"
            self.out('CLOSE', f"{e}; closed, these bytes are not sent")
        elif isinstance(e, PEER_GONE) and (CLIENT_SIDE in self.stage or self.stage.startswith(RELAYING) and (self.server_closed or "reply_ms" in self.record)):
            side = "client" if CLIENT_SIDE in self.stage else "server"
            how = "ETIMEDOUT from the" if isinstance(e, TimeoutError) else "RST from the"
            self.record["result"] = f"{side} {'timeout' if isinstance(e, TimeoutError) else 'reset'}"
            self.out('CLOSE', f"{how} {side}{' (no reply to TCP keepalive or to data)' if isinstance(e, TimeoutError) else ''}, {self.total} bytes relayed")
        else:
            result, why = explain(e, self.stage)
            self.record["result"] = f"{result}: {why}"
            self.out('CLOSE', f"{result}: {why}")

class TcpProxy:
    def __init__(self, a, method):
        self.a, self.method = a, method
        self.listener = None
        self.count = 0

    def run(self):
        a, method = self.a, self.method
        self.rotation = getattr(a, 'rotation', None)
        self.template = copy.copy(a)
        self.failover = IPFailover(self.rotation.config['ip']) if self.rotation and self.rotation.healthy_ip else None
        if not self.failover:
            check_reach(a.ip, a.port)
        if self.failover:
            self.ip_locks = {ip: threading.Lock() for ip in self.failover.ips}
            self.ip_pools = {ip: HealthyList(self.rotation.config['sni']) for ip in self.failover.ips}
        elif method.decoy:
            resolve_drop(a, None)
        else:
            a.drop = NotUsed()
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.listener.bind((LISTEN_ADDRESS, a.lport))
            self.listener.listen(LISTEN_BACKLOG)
        except OSError as e:
            self.listener.close()
            die(f"cannot listen on {LISTEN_ADDRESS}:{a.lport}: {e.strerror or e}", "ports below 1024 need root; pick one above 1023 with --lport" if e.errno == errno.EACCES else "another program is using that port; pick a different one with --lport")
        say('START', f"proxy server={a.ip}:{a.port} method={a.method} sni={a.sni} drop={a.drop} uid={os.getuid()}: {method.summary(a)}", always=True)
        say('LISTEN', f"TCP {LISTEN_ADDRESS}:{a.lport}, fd {self.listener.fileno()}", always=True)
        if method.proxy_hint:
            say('NOTE', method.proxy_hint, always=True)
        try:
            with self.rotation.running(a.lport) if self.rotation else nullcontext():
                self.serve()
        except KeyboardInterrupt:
            pass
        end_with_threads(f"{'END':<{LABEL_WIDTH}}proxy stopped, {self.count} connection(s) accepted\n\n")

    def route_for(self, routes, ip, name):
        key = ip, name
        if key not in routes:
            route = copy.copy(self.template)
            route.ip, route.sni = key
            if self.method.decoy:
                resolve_drop(route, None)
            else:
                route.drop = NotUsed()
            routes[key] = route, DecoyWatch()
        return routes[key]

    def checked_route(self, ip, pool, routes, seconds):
        def probe(name):
            try:
                route, _ = self.route_for(routes, ip, name)
                route.health_list = pool
                verify_route(route, self.method, self.rotation.check_host)
            except (OSError, ValueError, SystemExit) as exc:
                say('HEALTH', f"{ip} {name} skipped: {exc}", always=True)
                return False
            say('HEALTH', f"{ip} {name} TLS verified", always=True)
            return True

        slot = int(seconds // (60 * self.rotation.config['sni']['minutes']))
        name = pool.choose(slot, probe)
        return routes[ip, name] if name else None

    def healthy_client(self, client, number, ip, pool, routes):
        try:
            pair = self.checked_route(ip, pool, routes, time.monotonic()-self.rotation.start)
            if not pair:
                say('HEALTH', f"No verified SNI for {ip}. New connection declined.", always=True)
                return
            route, watch = pair
            Relay(route, self.method, watch, client, number).run()
        finally:
            client.close()

    def ip_client(self, client, number, routes):
        # Never retry client data. Only switch endpoints before sending it.
        start_clock(conn=number)
        elapsed = time.monotonic() - self.rotation.start
        try:
            for ip in self.failover.candidates(elapsed):
                if not self.failover.available(ip):
                    continue
                try:
                    with self.ip_locks[ip]:
                        if not self.failover.available(ip):
                            continue
                        # Check reachability before path discovery or a batch of TLS probes.
                        if not any(k[0] == ip for k in list(routes)):
                            try:
                                with mksock() as trial:
                                    trial.settimeout(3)
                                    trial.connect((ip, self.a.port))
                            except OSError:
                                self.failover.failed(ip)
                                raise
                        if self.rotation.check_host:
                            pair = self.checked_route(ip, self.ip_pools[ip], routes, elapsed)
                            if not pair:
                                say('HEALTH', f'{ip}: no verified SNI, trying next IP', always=True)
                                continue
                        else:
                            pair = self.route_for(routes, ip, self.rotation.current('sni'))
                    route, watch = pair
                    relay = Relay(route, self.method, watch, client, number)
                    relay.a.connect_timeout = 3
                    server = self.method.connect(ip, route.port, relay.a)
                except (OSError, SystemExit, ValueError) as exc:
                    self.failover.failed(ip)
                    say('HEALTH', f'{ip} unavailable for 30s: {exc}', always=True)
                    continue
                with server:
                    server.settimeout(CONNECT_TIMEOUT)
                    relay.server = server
                    self.failover.selected(ip, elapsed)
                    say('HEALTH', f'Connect IP {ip} selected', always=True)
                    relay.run()
                return
            say('HEALTH', 'No healthy Connect IP. Listener remains active.', always=True)
        finally:
            client.close()

    def serve(self):
        pools = {}
        routes = {} if self.failover else {(self.a.ip,self.a.sni): (self.a,DecoyWatch())}
        while True:
            try:
                client = self.listener.accept()[0]
            except OSError as e:
                say('ACCEPT', f"accept(fd {self.listener.fileno()}): {e.strerror or e}; again in {ACCEPT_RETRY_WAIT} s, at {ts()}", always=True, tag={})
                time.sleep(ACCEPT_RETRY_WAIT)
                continue
            self.count += 1
            if self.failover:
                threading.Thread(target=self.ip_client, args=(client,self.count,routes), daemon=True).start()
                continue
            key = (self.a.ip,self.a.sni)
            if self.rotation:
                key = (self.rotation.current('ip'), self.rotation.current('sni'))
            if self.rotation and self.rotation.check_host:
                ip = key[0]
                if ip not in pools:
                    pools[ip] = HealthyList(self.rotation.config['sni'])
                threading.Thread(target=self.healthy_client,
                                 args=(client,self.count,ip,pools[ip],routes),daemon=True).start()
                continue
            route, watch = self.route_for(routes, *key)
            threading.Thread(target=Relay(route, self.method, watch, client, self.count).run, daemon=True).start()

def cmd_proxy(a):
    method = METHODS[a.method]
    if (getattr(a, 'rotation', None) and a.rotation.check_host
            and a.method not in ('spoof-sni', 'spoof-sni-record', 'spoof-ClientHello')):
        die('Healthy SNI needs an SNI decoy method', 'use spoof-sni')
    if getattr(a,'rotation',None) and (method.datagram or method.plain_http):
        die("rotation requires TCP TLS", "use spoof-sni")
    return (UdpRelay if method.datagram else TcpProxy)(a, method).run()

class Flow:
    def __init__(self, client, server, number, now):
        self.client, self.server, self.number = client, server, number
        self.tag = {"flow": number}
        self.started = self.last_active = self.last_down = now
        self.bytes = self.up = self.down = self.strangers = 0
        self.decoy_sent = True

class UdpRelay:
    def __init__(self, a, method):
        self.a, self.method = a, method
        self.target = (a.ip, a.port)
        self.flows = {}
        self.by_fd = {}
        self.poll = select.poll()
        self.count = 0
        self.listener = None

    def run(self):
        a, method = self.a, self.method
        if method.decoy:
            resolve_drop(a, None, udp=True)
        else:
            a.drop = NotUsed()
        method.check_decoy(a)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, UDP_RECEIVE_BUFFER)
        try:
            self.listener.bind((LISTEN_ADDRESS, a.lport))
        except OSError as e:
            self.listener.close()
            die(f"cannot listen on UDP {LISTEN_ADDRESS}:{a.lport}: {e.strerror or e}", "another program is using that port; pick a different one with --lport")
        self.local_ip = self.route_source()
        say('START', f"udp proxy server={a.ip}:{a.port} method={a.method}{f' sni={a.sni}' if method.shows_name else ''} drop={a.drop} uid={os.getuid()}: {method.summary(a)}", always=True)
        say('LISTEN', f"UDP {LISTEN_ADDRESS}:{a.lport}, fd {self.listener.fileno()}", always=True)
        try:
            self.serve()
        except KeyboardInterrupt:
            pass
        ignore_stop_signals()
        for flow in self.flows.values():
            self.report(flow, "open at stop")
        say('END', f"udp proxy stopped, {self.count} flow(s) handled", always=True, tag={})
        print(flush=True)
        sys.exit(EXIT_INTERRUPTED)

    def serve(self):
        self.poll.register(self.listener, select.POLLIN)
        next_sweep = time.time() + UDP_POLL
        while True:
            for fd, event in self.poll.poll(UDP_POLL * 1000):
                flow = self.by_fd.get(fd)
                if flow:
                    self.from_server(flow, event)
                elif fd == self.listener.fileno():
                    self.from_clients()
            now = time.time()
            if now >= next_sweep:
                next_sweep = now + UDP_POLL
                self.close_idle(now)

    def route_source(self):
        probe = mksock(socket.SOCK_DGRAM)
        try:
            probe.connect(self.target)
            return probe.getsockname()[0]
        except OSError:
            return "0.0.0.0"
        finally:
            probe.close()

    def out(self, flow, label, text, now=None, **more):
        say(label, text, at=(time.time() if now is None else now) - flow.started, tag=flow.tag, **more)

    def problem(self, flow, e):
        if flow:
            self.out(flow, 'ERROR', explain(e, 'while relaying')[1], always=True)
        else:
            say('ERROR', f"recvfrom(fd {self.listener.fileno()}): {explain(e, 'while relaying')[1]}, at {ts()}", always=True, tag={})

    def from_clients(self):
        for _ in range(DATAGRAMS_PER_TURN):
            flow = None
            try:
                data, client = self.listener.recvfrom(DATAGRAM_BYTES, socket.MSG_DONTWAIT)
                now = time.time()
                flow = self.flows.get(client)
                is_new = flow is None
                if is_new:
                    flow = self.new_flow(client, data, now)
                sent_at = time.time()
                data = self.method.to_wire(data, flow)
                self.to_server(flow, data)
                if is_new:
                    local = (self.local_ip, flow.server.getsockname()[1])
                    ttl = flow.server.getsockopt(socket.IPPROTO_IP, socket.IP_TTL)
                    what = self.method.first_datagram_note if flow.decoy_sent else self.method.no_decoy_note
                    self.out(flow, 'SEND', f"sendto(fd {flow.server.fileno()}, {len(data)}) = {len(data)}", sent_at, packets=[datagram(local, self.target, len(data), ttl, what)])
                flow.up += 1
                flow.last_active = now
                flow.bytes += len(data)
            except BlockingIOError:
                return
            except OSError as e:
                self.problem(flow, e)

    def to_server(self, flow, data):
        try:
            flow.server.sendto(data, self.target)
        except OSError:
            self.icmp_answers(flow)
            flow.server.sendto(data, self.target)

    def from_server(self, flow, event):
        if event & select.POLLERR:
            self.icmp_answers(flow)
        for _ in range(DATAGRAMS_PER_TURN if event & select.POLLIN else 0):
            try:
                data, source = flow.server.recvfrom(DATAGRAM_BYTES, socket.MSG_DONTWAIT)
                if source != self.target:
                    self.stranger(flow, source)
                    continue
                now = time.time()
                self.listener.sendto(data, flow.client)
                flow.down += 1
                flow.last_active = flow.last_down = now
                flow.bytes += len(data)
            except BlockingIOError:
                return
            except OSError as e:
                self.problem(flow, e)

    def stranger(self, flow, source):
        flow.strangers += 1
        if flow.strangers == 1:
            self.out(flow, 'NOTE', f"recvfrom(fd {flow.server.fileno()}): datagram from {source[0]}:{source[1]}, not the server {self.a.ip}:{self.a.port}: not relayed, like every other from another address or port", always=True)

    def icmp_answers(self, flow):
        while True:
            try:
                control = flow.server.recvmsg(ERROR_QUEUE_BYTES, ERROR_QUEUE_CONTROL_BYTES, socket.MSG_ERRQUEUE | socket.MSG_DONTWAIT)[1]
            except OSError:
                break
            for level, kind, data in control:
                if level == socket.IPPROTO_IP and kind == IP_RECVERR and struct.unpack_from("I", data)[0] == errno.ECONNREFUSED:
                    self.problem(flow, ConnectionRefusedError())
        flow.server.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)

    def new_flow(self, client, data, now):
        a = self.a
        server = mksock(socket.SOCK_DGRAM)
        self.count += 1
        flow = self.flows[client] = self.by_fd[server.fileno()] = Flow(client, server, self.count, now)
        self.poll.register(server, select.POLLIN)
        start_clock(now, flow=self.count)
        looks = f"QUIC long header, version {data[1:QUIC_VERSION_END].hex()}" if len(data) > QUIC_VERSION_END and data[0] & QUIC_LONG_HEADER else "not a QUIC long header"
        gap()
        self.out(flow, 'FLOW', f"recvfrom(fd {self.listener.fileno()}) = {len(data)} from {client[0]}:{client[1]} at {ts(now)}, {looks}; socket = fd {server.fileno()}", now, always=True)
        try:
            self.method.before_first(server, a, len(data), self.local_ip)
        except OSError as e:
            flow.decoy_sent = False
            self.out(flow, 'NOTE', f"decoy not sent ({e.strerror or e}): the client's first datagram is sent without it", always=True)
        server.setsockopt(socket.IPPROTO_IP, IP_RECVERR, 1)
        return flow

    def close_idle(self, now):
        for client, flow in list(self.flows.items()):
            if now - flow.last_active > UDP_IDLE:
                self.report(flow, f"no datagram for {UDP_IDLE} s, closed")
                self.poll.unregister(flow.server)
                del self.by_fd[flow.server.fileno()]
                flow.server.close()
                del self.flows[client]

    def report(self, flow, why):
        a = self.a
        seconds = flow.last_active - flow.started
        answered = f", last datagram from the server at {flow.last_down - flow.started:.1f} s" if flow.down else ", none from the server"
        strangers = f", {flow.strangers} datagram(s) from another address or port not relayed" if flow.strangers else ""
        self.out(flow, 'END', f"{why}: {flow.up} datagram(s) up, {flow.down} down, {flow.bytes} bytes, {seconds:.1f} s from the first datagram to the last{answered}{strangers}", always=True)
        jlog({"type": "result", "mode": "udp", "flow": flow.number, "method": a.method, "server": f"{a.ip}:{a.port}", "drop": a.drop, "bytes": flow.bytes, "datagrams_up": flow.up, "datagrams_down": flow.down, "seconds": round(seconds, 3), "result": "ok" if flow.down else "no reply"})
