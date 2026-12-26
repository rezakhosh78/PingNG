"""PingNG adapter for the MIT SNI-SPoofing-Plus TCP runtime."""
import errno, copy, json, socket, threading, time, re
from sni_spoofing_plus.health import IPFailover
from sni_spoofing_plus import args, log, rotation
from sni_spoofing_plus.proxy import TcpProxy, METHODS, HealthyList, Relay

# Android Python builds may omit the os.sendfile wrapper.
if not hasattr(__import__('os'), 'sendfile'):
    import ctypes, os
    _send = ctypes.CDLL(None,use_errno=True).sendfile
    _send.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_long), ctypes.c_size_t]
    _send.restype = ctypes.c_ssize_t
    def _sendfile(out,source,offset,count):
        sent = _send(out,source,ctypes.byref(ctypes.c_long(offset)),count)
        if sent < 0:
            err = ctypes.get_errno()
            raise OSError(err,os.strerror(err))
        return sent
    os.sendfile = _sendfile

active = None

def logs(action):
    with log.PRINTING:
        if action in ('on','off'):
            log.enabled = action == 'on'
        if action in ('off','clear'):
            log.events.clear()
        return ('1' if log.enabled else '0') + '\n'.join(reversed(log.events))

def stop():
    global active
    old, active = active, None
    if old:
        try:
            old.listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        old.listener.close()
        if hasattr(old,'rotation_thread'):
            old.rotation_thread.join(timeout=1.0)
        with old.lock:
            for c in old.clients:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        log.say('STOP', 'Listener closed', always=True)

class Local(TcpProxy):
    def route_for(self, routes, ip, name):
        # Share the first path measurement across concurrent connects.
        key = ip, name
        with self.lock:
            guard = self.route_locks.setdefault(key, threading.Lock())
        with guard:
            return super().route_for(routes, ip, name)

    def accept_loop(self):
        while active is self:
            try:
                c, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self.lock:
                if active is not self or len(self.clients) >= 128:
                    c.close()
                    continue
                self.clients.add(c)
            self.count += 1
            threading.Thread(target=self.handle, args=(c,self.count), daemon=True).start()

    def handle(self,c,n):
        try:
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if self.failover:
                self.ip_client(c,n,self.routes)
                return
            ip, name = (self.rotation.current(k) for k in ('ip','sni'))
            if self.rotation.check_host:
                pool = self.pools.setdefault(ip, HealthyList(self.rotation.config['sni']))
                self.healthy_client(c,n,ip,pool,self.routes)
                return
            route, watch = self.route_for(self.routes, ip, name)
            if active is self:
                Relay(route,self.method,watch,c,n).run()
        except Exception as exc:
            log.say('ERROR', str(exc), always=True)
        finally:
            c.close()
            with self.lock:
                self.clients.discard(c)

def bind_local(excluded, preferred=0):
    # Keep rejected ephemeral sockets reserved until a distinct port is found.
    skipped = []
    try:
        for attempt in range(32):
            sock = socket.socket()
            port = preferred if not attempt and preferred not in excluded else 0
            try:
                sock.bind(('127.0.0.1',port))
            except OSError as exc:
                sock.close()
                if exc.errno != errno.EADDRINUSE:
                    raise
                continue
            if sock.getsockname()[1] not in excluded:
                return sock
            skipped.append(sock)
        raise OSError('No free local port')
    finally:
        for sock in skipped:
            sock.close()

def start(raw,server,port,host,excluded=()):
    global active
    stop()
    d = json.loads(raw)
    def section(k):
        values = [v for v in re.split(r'[,،;؛\s]+',d.get(k,'').strip()) if v]
        if k == 'sni':
            values = [value for value in values if value] or ['chatgpt.com']
        if k == 'ip' and not values:
            values = list(dict.fromkeys(item[4][0] for item in socket.getaddrinfo(server, port, socket.AF_INET, socket.SOCK_STREAM)))
        return dict(values=list(dict.fromkeys(values)),enabled=d.get(k+'Rotate',False),
                    minutes=int(d.get(k+'Minutes','5')))
    r = rotation.Rotation.__new__(rotation.Rotation)
    r.check_host = host if d.get('healthy') else None
    r.config = dict(ip=section('ip'),sni=section('sni'),utls=None)
    r.healthy_ip = d.get('healthyIp',False)
    r.config['ip']['healthy_only'] = r.healthy_ip
    r.config['sni'].update(healthy_only=bool(d.get('healthy')),check_host=host)
    rotation.validate(r.config)
    r.start = time.monotonic()
    argv = ['proxy','--ip',r.current('ip'),'--sni',r.current('sni'),'--port',str(port),
            '--method',d.get('method') or 'spoof-ClientHello']
    for k in ('iface','drop','ttl','bytes','pause','cut','lead','mss','noise','lport'):
        if d.get(k):
            argv.append('--'+k+'='+d[k])
    a = args.parse(argv)
    args.validate(a)
    a.adaptive_send = d.get("adaptiveSend", True) is True
    m = METHODS[a.method]
    if m.datagram or m.plain_http or (r.check_host and a.method not in
            ('spoof-sni','spoof-sni-record','spoof-ClientHello')):
        raise ValueError('Incompatible TCP method')
    log.settings.verbose = not d.get('quiet', False)
    log.settings.iface = a.iface
    p = Local(a,m)
    p.template,p.rotation,p.routes,p.pools = copy.copy(a),r,{},{}
    ip_cfg = r.config['ip']
    # Retry only before handing any client bytes to a destination.
    p.failover = IPFailover(ip_cfg) if r.healthy_ip or (ip_cfg['enabled'] and len(ip_cfg['values']) > 1) else None
    if p.failover:
        p.ip_locks = {ip: threading.Lock() for ip in p.failover.ips}
        p.ip_pools = {ip: HealthyList(r.config['sni']) for ip in p.failover.ips}
    p.route_locks = {}
    p.lock,p.clients = threading.Lock(),set()
    preferred = int(d.get('lport') or 0)
    p.listener = bind_local(excluded,preferred)
    try:
        if preferred and preferred != p.listener.getsockname()[1]:
            log.say('PORT','Preferred port busy, using an available port',always=True)
        p.listener.listen(64)
        p.listener.settimeout(.4)
        local = p.listener.getsockname()[1]
        active = p
        threading.Thread(target=p.accept_loop,daemon=True).start()
        log.say('LISTEN',f'127.0.0.1:{local} • {a.method}',always=True)
        return local
    except Exception:
        p.listener.close()
        active = None
        raise

def configure(raw, settings, server, port, host):
    """Keep the original TLS name; only replace the transport endpoint."""
    cfg,d = json.loads(raw),json.loads(settings)
    out = next(o for o in cfg['outbounds'] if o.get('tag') == 'proxy')
    stream = out['streamSettings']
    if (stream.get('sockopt') or {}).get('dialerProxy'):
        raise ValueError('Another dialer is active')
    tls = stream[stream['security']+'Settings']
    host = tls.get('serverName') or host or server
    tls['serverName'] = host
    s = out['settings']
    endpoints = s.get('vnext',s.get('servers',[s]))
    if len(endpoints)!=1 or 'address' not in endpoints[0]:
        raise ValueError('Expected a single endpoint')
    endpoint = endpoints[0]
    excluded = {int(i['port']) for i in cfg.get('inbounds',[]) if str(i.get('port')).isdigit()}
    local = start(settings,endpoint['address'],int(endpoint.get('port') or port),host,excluded)
    try:
        endpoint.update(address='127.0.0.1',port=local)
        values = list(dict.fromkeys(v for v in re.split(r'[,،;؛\s]+',d.get('utls','').lower()) if v))
        rotating = any(active.rotation.config[k]['enabled'] and len(active.rotation.config[k]['values'])>1 for k in ('ip','sni'))
        if rotating or (d.get('utlsRotate') and len(values)>1):
            # A multiplexed tunnel would pin new browser connections to the old slot.
            out.pop('mux',None)
            s.pop('multiplex',None)
        if values:
            if not all(v in rotation.PROFILES for v in values):
                raise ValueError('Invalid fingerprint')
            tls['fingerprint'] = values[0]
            if d.get('utlsRotate') and len(values)>1:
                add_rotation(cfg,out,values,int(d.get('utlsMinutes','5')),local,excluded,out)
        return json.dumps(cfg)
    except Exception:
        stop()
        raise

def add_rotation(cfg,out,values,minutes,local,excluded,udp_outbound=None):
    import asyncio
    if minutes < 1:
        raise ValueError('Invalid uTLS timer')
    p = active
    r = p.rotation
    r.config['utls'] = dict(enabled=True,values=values,minutes=minutes)
    r.profiles = values
    branch = rotation.xconfig(out,values,local,0)
    ports = []
    for inbound in branch['inbounds']:
        with bind_local(excluded.union(ports)) as tmp:
            inbound['port'] = tmp.getsockname()[1]
            ports.append(inbound['port'])
    r.ports = ports
    cfg['inbounds'].extend(branch['inbounds'])
    cfg['outbounds'].extend(branch['outbounds'])
    rules = cfg.setdefault('routing',{}).setdefault('rules',[])
    rules[:0] = branch['routing']['rules']

    # Proxy UDP payloads still travel inside the original protocol over TLS/TCP.
    # Split proxy-targeted rules in place so direct, block and DNS keep precedence.
    if udp_outbound is not None:
        udp = copy.deepcopy(udp_outbound)
        udp_tag = 'proxy-utls-udp'
        udp['tag'] = udp_tag
        udp_stream = udp['streamSettings']
        udp_stream[udp_stream['security']+'Settings']['fingerprint'] = values[0]
        split = []
        for rule in rules:
            if rule.get('outboundTag') == 'proxy':
                networks = rule.get('network') or 'tcp,udp'
                if isinstance(networks,str):
                    networks = [n.strip().lower() for n in networks.split(',')]
                if 'udp' in networks:
                    split.append(dict(rule,network='udp',outboundTag=udp_tag))
                    if 'tcp' not in networks:
                        continue
                    rule = dict(rule,network='tcp')
            split.append(rule)
        rules[:] = split
        cfg['outbounds'].append(udp)
        rules.append(dict(type='field', network='udp', outboundTag=udp_tag))

    front = bind_local(excluded.union(ports))
    front.listen(256)
    front.setblocking(False)
    out.clear()
    out.update(tag='proxy',protocol='socks',settings=dict(address='127.0.0.1',port=front.getsockname()[1]))
    def serve():
        async def run():
            async with await asyncio.start_server(lambda a,b: rotation.bridge(a,b,r,0),sock=front):
                while active is p:
                    await asyncio.sleep(.05)
        try:
            asyncio.run(run())
        finally:
            front.close()
    p.rotation_thread = threading.Thread(target=serve,daemon=True)
    try:
        p.rotation_thread.start()
    except Exception:
        del p.rotation_thread
        front.close()
        raise
