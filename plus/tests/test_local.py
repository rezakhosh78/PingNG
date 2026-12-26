import json,socket,threading,time
import ping_plus as p
from sni_spoofing_plus import log
def config(port,**fields):
    out=dict(tag='proxy',protocol='vless',settings=dict(address='127.0.0.1',port=port),
             streamSettings=dict(security='tls',tlsSettings=dict(serverName='real.example')))
    raw=json.dumps(dict(inbounds=[],outbounds=[out]))
    return json.loads(p.configure(raw,json.dumps(dict(sni='cover.example',**fields)),'localhost',port,'real.example'))
assert p.logs('read')=='0'
p.logs('on')
for n in range(250): log.say('TEST',str(n))
assert len(log.events)==150
assert p.logs('clear')=='1'
with socket.create_server(('127.0.0.1',0)) as srv:
    def echo():
        with srv.accept()[0] as peer:
            peer.sendall(peer.recv(512))
    threading.Thread(target=echo,daemon=True).start()
    cfg=config(srv.getsockname()[1],method='plain')
    ob=cfg['outbounds'][0]
    assert ob['streamSettings']['tlsSettings']['serverName']=='real.example'
    local=ob['settings']['port']
    with socket.create_connection(('127.0.0.1',local),3) as client:
        client.sendall(b'hello')
        assert client.recv(5)==b'hello',p.logs('read')
    p.stop()
assert p.logs('off')=='0'
cfg=config(443,utls='chrome,ios',utlsRotate=True,healthy=True,ip='127.0.0.1,127.0.0.2',ipRotate=True)
assert len(cfg['inbounds'])==2
udp = next(o for o in cfg['outbounds'] if o.get('tag') == 'proxy-utls-udp')
udp_endpoint = udp['settings']
assert udp_endpoint['address']=='127.0.0.1' and udp_endpoint['port']==p.active.listener.getsockname()[1]
assert udp['streamSettings']['tlsSettings']['fingerprint']=='chrome'
assert dict(type='field',network='udp',outboundTag='proxy-utls-udp') in cfg['routing']['rules']
assert p.active.rotation.current('ip')=='127.0.0.1'
p.active.rotation.start-=301
assert p.active.rotation.current('utls')=='ios'
assert p.active.rotation.current('ip')=='127.0.0.2'
p.stop()
time.sleep(.6)
assert p.logs('read')=='0'
print('Local echo, routing, rotation and RAM log limits OK')

# Simulate a busy TCP preference and stale saved SOCKS value across restarts.
with socket.create_server(('127.0.0.1',0)) as busy:
    taken = busy.getsockname()[1]
    for _ in range(20):
        cfg=config(443,lport=str(taken),socks=str(taken),utls='chrome,ios,edge',utlsRotate=True)
        front=cfg['outbounds'][0]['settings']['port']
        tcp=p.active.listener.getsockname()[1]
        ports=[front,tcp]+[i['port'] for i in cfg['inbounds']]
        assert taken not in ports and len(set(ports))==5
        worker=p.active.rotation_thread
        p.stop()
        assert not worker.is_alive()
        for port in [front,tcp]:
            with socket.socket() as test:
                test.bind(('127.0.0.1',port))
print('Occupied TCP, stale SOCKS, 20 restarts and immediate cleanup OK')
