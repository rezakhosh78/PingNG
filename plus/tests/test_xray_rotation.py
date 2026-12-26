"""Set XRAY_BIN to Xray 26.12.22. Only loopback traffic is generated."""
import hashlib, json, os, socket, ssl, subprocess, tempfile, time, threading
from contextlib import ExitStack
import ping_plus as p

def available():
    with socket.create_server(('127.0.0.1',0)) as s:
        return s.getsockname()[1]

def launch(cfg):
    name=root+'/test.json'
    with open(name,'w') as f:
        json.dump(cfg,f)
    proc=subprocess.Popen([os.environ['XRAY_BIN'],'run','-c',name])
    def stop():
        proc.terminate()
        proc.wait(timeout=5)
    cleanup.callback(stop)
    time.sleep(.8)
    assert proc.poll() is None

hellos=[]
def responder(listener):
    while True:
        try:
            c, _ = listener.accept()
        except OSError:
            return
        with c:
            c.settimeout(5)
            hello=c.recv(4096,socket.MSG_PEEK)
            if not hello:
                continue
            # Ignore GREASE when comparing cipher suite lists.
            i=44+hello[43]
            length=int.from_bytes(hello[i:i+2],'big')
            suites=hello[i+2:i+2+length]
            hellos.append(tuple(suites[k:k+2] for k in range(0,len(suites),2)
                                if suites[k] & 15 != 10 or suites[k]!=suites[k+1]))
            with context.wrap_socket(c, server_side=True) as tls:
                stream=tls.makefile('rb')
                assert len(stream.read(17))==17
                stream.read(stream.read(1)[0])
                header=stream.read(4)
                assert header[-1]==1
                stream.read(4)
                if header[0]==2:
                    assert stream.read(2)==bytes([0,4])
                    assert stream.read(4)==b'ping'
                    tls.sendall(bytes([0,0,0,4])+b'pong')
                    continue
                assert stream.read(4)==b'ping'
                tls.sendall(bytes(2)+listener.getsockname()[0].encode())

with ExitStack() as cleanup:
    root = cleanup.enter_context(tempfile.TemporaryDirectory())
    cert,key=root+'/cert.pem',root+'/key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=local.example','-addext','subjectAltName=DNS:local.example',
        '-keyout',key,'-out',cert],check=True,stderr=subprocess.DEVNULL)
    with open(cert) as pem:
        pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem.read())).hexdigest()
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert,key)
    port=available()
    for ip in ['127.0.0.1','127.0.0.2']:
        listener=cleanup.enter_context(socket.create_server((ip,port)))
        threading.Thread(target=responder,args=(listener,),daemon=True).start()
    local=available()
    out=dict(tag='proxy',protocol='vless',settings=dict(address='127.0.0.1',port=port,
        id='44ee948d-4602-4c39-92b4-9ac59c551dc8',encryption='none',multiplex=dict(maxInnerConns=8)),
        streamSettings=dict(network='tcp',security='tls',tlsSettings=dict(serverName='local.example',pinnedPeerCertSha256=pin)))
    cfg=dict(inbounds=[dict(tag='main',protocol='socks',listen='127.0.0.1',port=local,settings=dict(udp=True))],
        outbounds=[out],routing=dict(rules=[dict(type='field',inboundTag=['main'],outboundTag='proxy')]))
    opts=dict(ip='127.0.0.1,127.0.0.2,',ipRotate=True,ipMinutes=1,sni='cover.example',
              utls='chrome, firefox, safari, ios, android, edge,',utlsRotate=True,utlsMinutes=2,method='plain')
    cfg=json.loads(p.configure(json.dumps(cfg),json.dumps(opts),'127.0.0.1',port,'local.example'))
    cleanup.callback(p.stop)
    assert cfg['routing']['rules'][6]['outboundTag']=='proxy-utls-udp'
    assert all('multiplex' not in ob['settings'] for ob in cfg['outbounds'])
    launch(cfg)
    for slot in range(12):
        p.active.rotation.start=time.monotonic()-60*slot
        expected='127.0.0.'+str(1+slot%2)
        with socket.create_connection(('127.0.0.1',local),7) as client:
            client.sendall(bytes.fromhex('050100'))
            assert client.recv(2)==bytes.fromhex('0500')
            client.sendall(bytes.fromhex('050100017f00000101bb'))
            reply=client.recv(10,socket.MSG_WAITALL)
            assert reply[:2]==bytes.fromhex('0500'),reply
            client.sendall(b'ping')
            assert client.recv(9,socket.MSG_WAITALL)==expected.encode(),slot
            print('PASS',slot,expected,p.active.rotation.current('utls'))
    assert hellos[0]==hellos[1] and hellos[2]==hellos[3] and hellos[0]!=hellos[2],hellos
    print('PASS distinct Chrome and Firefox ClientHello cipher lists')
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp:
        control=cleanup.enter_context(socket.create_connection(('127.0.0.1',local),4))
        control.sendall(bytes.fromhex("050100"))
        assert control.recv(2)==bytes.fromhex("0500")
        control.sendall(bytes.fromhex("05030001000000000000"))
        bound=control.recv(10,socket.MSG_WAITALL)
        assert bound[:2]==bytes.fromhex("0500")
        udp_port=int.from_bytes(bound[-2:],'big')
        udp.settimeout(5)
        udp.sendto(bytes.fromhex("000000017f00000101bb")+b'ping',('127.0.0.1',udp_port))
        assert udp.recv(512).endswith(b'pong')
        print('PASS SOCKS UDP payload via VLESS TLS')
