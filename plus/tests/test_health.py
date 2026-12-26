import os, socket, ssl, sys, threading, tempfile, subprocess
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,'src')
from sni_spoofing_plus.health import HealthyList, verify_route
from sni_spoofing_plus.rotation import Rotation, command

section = dict(values=['a','b','c'],enabled=True)
now = [0]
pool = HealthyList(section,lambda:now[0])
calls = []
def attempt(n):
    calls.append(n)
    return n!='a' or now[0]>=30
with ThreadPoolExecutor(8) as workers:
    assert list(workers.map(lambda _:pool.choose(0,attempt),range(20)))==['b']*20
assert calls==['a','b']
assert pool.choose(1,attempt)=='c'
assert pool.choose(2,attempt)=='b'
now[0]=31
assert pool.choose(3,attempt)=='c'
assert pool.choose(4,attempt)=='a'
pool.invalidate('a')
assert pool.choose(4,lambda n:False)=='b'
now[0]=100
assert pool.choose(5,lambda n:False) is None
assert pool.choose(5,lambda n:True) is None
now[0]=131
assert pool.choose(5,lambda n:True) in section['values']
assert HealthyList(dict(section,enabled=False)).choose(1,lambda n:n!='a') is None
assert HealthyList(section).choose(0,lambda n:True)=='a'
assert Rotation(Path('rotation.example.json')).check_host is None
command(['rotation.example.json','--healthy-sni'],lambda args,r: calls.append(r.check_host))
assert calls[-1]=='example.org'
print('Fallback, concurrency, all down, recovery, pinned mode and CLI OK')

if '--tls' in sys.argv:
    class LocalMethod:
        def connect(self,ip,port,a): return socket.create_connection((ip,port),2)
        def show_connected(self,*args): pass
        def send_first(self,s,data,a): s.sendall(data)
    with tempfile.TemporaryDirectory() as d, socket.create_server(('127.0.0.1',0)) as srv:
        crt,key=d+'/cert.pem',d+'/key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=local.example','-addext','subjectAltName=DNS:local.example',
            '-keyout',key,'-out',crt],check=True,stderr=subprocess.PIPE)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt,key)
        def serve():
            for _ in range(2):
                with srv.accept()[0] as c:
                    try:
                        with ctx.wrap_socket(c,server_side=True): pass
                    except ssl.SSLError: pass
        worker=threading.Thread(target=serve,daemon=True)
        worker.start()
        os.environ['SSL_CERT_FILE']=crt
        route=SimpleNamespace(ip='127.0.0.1',port=srv.getsockname()[1])
        verify_route(route,LocalMethod(),'local.example')
        try: verify_route(route,LocalMethod(),'wrong.example')
        except ssl.SSLCertVerificationError: pass
        else: raise AssertionError('wrong certificate accepted')
        worker.join(3)
        assert not worker.is_alive()
        print('Local TLS certificate accepted and wrong hostname rejected')
