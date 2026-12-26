"""Loopback-only checks for IP rotation and automatic failover."""
import json, socket, subprocess, sys, tempfile, time, threading
from pathlib import Path
sys.path.insert(0,'src')
from sni_spoofing_plus.health import IPFailover
from sni_spoofing_plus.rotation import command

ips=['127.0.0.3','127.0.0.1','127.0.0.2']
clock=[0]
section=dict(values=ips, enabled=True, minutes=1)
pool=IPFailover(section,lambda:clock[0])
assert pool.candidates(0)==ips
pool.failed(ips[0])
pool.selected(ips[1],0)
assert pool.candidates(1)[0]==ips[1] and not pool.available(ips[0])
clock[0]=30
assert pool.available(ips[0]) and pool.candidates(60)[0]==ips[2]
assert pool.candidates(120)[0]==ips[0]
pinned=IPFailover(dict(section,enabled=False))
assert pinned.candidates(120)==ips
pinned.selected(ips[2],120)
assert pinned.candidates(300)[0]==ips[2]
assert command(['rotation.example.json','--healthy-sni','--healthy-ip'],
               lambda args,r:r.healthy_ip and r.check_host=='example.org')
print('Timers, cooldown, failover-only mode and combined flags OK')

def endpoint(host,port):
    listener=socket.create_server((host,port))
    listener.settimeout(.1)
    def handle():
        while True:
            try:
                peer,_=listener.accept()
            except socket.timeout: continue
            except OSError: return
            with peer:
                peer.settimeout(3)
                if peer.recv(128):
                    peer.sendall(host.encode())
    worker=threading.Thread(target=handle,daemon=True)
    worker.start()
    return listener,worker

with tempfile.TemporaryDirectory() as d:
    profile=Path(d)/'rotation.json'
    profile.write_text(json.dumps(dict(ip=section,sni=dict(values=['a.example'],enabled=False,minutes=1),utls=None)))
    first,thread=endpoint(ips[1],0)
    port=first.getsockname()[1]
    second,other=endpoint(ips[2],port)
    import ping_plus as engine
    local=engine.start(json.dumps(dict(ip=', '.join(ips),sni='a.example',healthyIp=True,
                                      ipRotate=False,method='plain')),ips[0],port,'a.example')
    def exchange():
        for _ in range(60):
            try:
                c=socket.create_connection(('127.0.0.1',local),3)
            except ConnectionRefusedError:
                assert engine.active is not None
                time.sleep(.05)
                continue
            with c:
                c.sendall(b'hello')
                try: return c.recv(128).decode()
                except ConnectionResetError: return ''
        raise AssertionError('no listener')
    try:
        assert exchange()==ips[1]
        first.close()
        thread.join(1)
        assert exchange()==ips[2]
        assert exchange()==ips[2]
        second.close()
        other.join(1)
        assert exchange()=='' and engine.active is not None
        engine.active.failover.now = lambda: time.monotonic()+31
        restored,worker=endpoint(ips[1],port)
        try:
            assert exchange()==ips[1]
        finally:
            restored.close()
            worker.join(1)
        print('Unreachable first IP, active IP failure, sticky backup and all down OK')
    finally:
        first.close()
        second.close()
        engine.stop()
