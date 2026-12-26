"""Android timing regression, with deterministic TCP counters and local TLS only."""
import json, socket, struct, time
from unittest.mock import patch, Mock
import ping_plus as engine
from sni_spoofing_plus import drop

def info(rtt, variation):
    buf = bytearray(232)
    struct.pack_into('=II',buf,drop.RTT,rtt,variation)
    return bytes(buf)

s = Mock()
s.getsockopt.side_effect = OSError('SO_MEMINFO unavailable')
with patch.object(drop,'read_tcp_info',return_value=info(114400,18000)):
    assert drop.settle_seconds(s) == .1324
    drop.wait_for_dispatch(s)
for timing,expected in [((0,0),.005),((700000,20000),.5)]:
    with patch.object(drop,'read_tcp_info',return_value=info(*timing)):
        assert drop.settle_seconds(s) == expected
opt = Mock()
mapped = bytearray(b'fake')
with patch.object(drop,'read_tcp_info',return_value=info(114400,18000)), \
     patch.object(drop.os,'sendfile',side_effect=[2,2]), \
     patch.object(drop,'counters',return_value=dict(unacked=2,notsent=0)), \
     patch.object(drop.time,'sleep') as sleep:
    drop.adaptive_write(s,1,mapped,b'real',opt,64,b'tail')
    sleep.assert_called_once_with(.1324)
    assert mapped==b'real'
    opt.stop.assert_called_once_with(s,64)
    s.sendall.assert_called_once_with(b'tail')
with patch.object(drop,'tcp_info',return_value=1),patch.object(drop,'QUEUE_WAIT',0):
    try: drop.wait_for_dispatch(s)
    except socket.timeout: pass
    else: raise AssertionError('stuck queue')
for mode in (True,False):
    engine.start(json.dumps(dict(sni='example.org',adaptiveSend=mode)), '127.0.0.1',443,'example.org')
    assert engine.active.template.adaptive_send is mode
    engine.stop()
print('Adaptive timing, partial sends, stuck queue and manual fallback OK')

# Exercise the proxy, real certificate validation and HTTP response body.
# Only the kernel-dependent swap is substituted on loopback, where there
# is no intermediate hop. Timing and partial writes are tested above.
import ssl, tempfile, subprocess, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Length','9')
        self.end_headers()
        self.wfile.write(b'PingNG OK')
    def log_message(self,*args):
        pass
with tempfile.TemporaryDirectory() as d, HTTPServer(('127.0.0.1',0),Page) as http:
    crt,key=d+'/cert.pem',d+'/key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=local.example','-addext','subjectAltName=DNS:local.example',
        '-keyout',key,'-out',crt],check=True,capture_output=True)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt,key)
    http.socket=ctx.wrap_socket(http.socket,server_side=True)
    threading.Thread(target=http.serve_forever,daemon=True).start()
    def local_write(sock,fd,mapped,real,rule,ttl,tail):
        sock.sendall(real+tail)
    try:
        with patch.object(drop,'adaptive_write',side_effect=local_write) as write:
            port=engine.start(json.dumps(dict(sni='cover.example',ttl='5',ip='127.0.0.1')),
                '127.0.0.1',http.server_port,'local.example')
            with socket.create_connection(('127.0.0.1',port),4) as tcp:
                with ssl.create_default_context(cafile=crt).wrap_socket(tcp,server_hostname='local.example') as tls:
                    tls.sendall(b'GET / HTTP/1.0\r\nHost: local.example\r\n\r\n')
                    reply=tls.makefile('rb').read()
                    assert b'200 OK' in reply and reply.endswith(b'PingNG OK')
                    assert write.called
    finally:
        engine.stop()
        http.shutdown()
print('HTTPS through local relay OK (kernel swap simulated)')

# Defaults, explicit overrides and rotation in the Android adapter.
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from sni_spoofing_plus import tls as records, proxy
from sni_spoofing_plus.methods import METHODS, spoof

for params, expected in [
        ({}, ['chatgpt.com']),
        ({'sni': 'custom.example'}, ['custom.example']),
        ({'sni': 'chatgpt.com،one.example\ntwo.example, chatgpt.com',
          'sniRotate': True, 'sniMinutes': '5'}, ['chatgpt.com','one.example','two.example'])]:
    try:
        engine.start(json.dumps(params), '127.0.0.1', 443, 'real.example')
        app = engine.active
        assert app.method.name == 'spoof-ClientHello'
        assert app.rotation.config['sni']['values'] == expected
        for name in expected:
            assert app.rotation.current('sni') == name
            app.rotation.start -= 300
        with patch.object(proxy,'resolve_drop') as measure:
            with ThreadPoolExecutor(max_workers=8) as pool:
                pairs = list(pool.map(lambda _: app.route_for(app.routes,'127.0.0.1',expected[0]), range(16)))
            assert all(pair is pairs[0] for pair in pairs)
            measure.assert_called_once()
    finally:
        engine.stop()

hello = records.small_hello('real.example')
assert hello != records.small_hello('real.example')
short = records.small_hello('mask.example', False)
assert len(short) < len(hello)
for fake, suffix in [(short,b''), (hello,b''), (hello,b'trailing')]:
    with patch.object(spoof,'small_hello',return_value=fake), patch.object(spoof,'swap_send') as send:
        METHODS['spoof-ClientHello'].send(None,hello+suffix,SimpleNamespace(sni='mask.example'))
        send.assert_called_once()
        _, first, replacement, _, tail = send.call_args.args
        assert len(first)==len(replacement) and b'mask.example' in replacement
        if fake == hello and not suffix:
            assert len(tail) == 1
        data = first + tail
        body = b''
        for _ in range(2):
            end = records.record_end(data)
            body += data[5:end]
            data = data[end:]
        assert body == hello[5:] and data == suffix

client = Mock()
client.recv.return_value = hello
with patch.object(proxy,'readable') as wait:
    assert proxy.Relay.first_bytes(SimpleNamespace(client=client)) == hello
    wait.assert_not_called()
client.recv.side_effect = [hello[:1],hello[1:]]
with patch.object(proxy,'readable',return_value=True):
    assert proxy.Relay.first_bytes(SimpleNamespace(client=client)) == hello
print('Defaults, multi-SNI, shared route initialization, framing and split reads OK')
