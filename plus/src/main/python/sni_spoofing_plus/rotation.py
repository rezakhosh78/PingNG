"""Optional TCP rotation. Only new sessions sample the monotonic clock."""
import asyncio
import copy
import ipaddress
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .args import check_name
from .log import die

PROFILES = ('chrome', 'firefox', 'safari', 'ios', 'android', 'edge')
LOCAL = '127.0.0.1'


def pick(section, seconds):
    values = section['values']
    index = int(seconds // (60 * section['minutes'])) if section['enabled'] else 0
    return values[index % len(values)]


def setup(path):
    config = {}
    for key, label in [('ip', 'Connect IP'), ('sni', 'SNI (decoy)'), ('utls', 'uTLS')]:
        print('\n' + label)
        if key == 'utls':
            print('  '.join(f'{i+1}) {p}' for i, p in enumerate(PROFILES)))
            if input('Use Xray for uTLS? [y/N] ').lower() != 'y':
                config[key] = None
                continue
        values = input('Values in order, comma separated: ').replace('،', ',').split(',')
        values = [v.strip().lower() for v in values if v.strip()]
        if key == 'utls':
            values = [PROFILES[int(v)-1] if v in '123456' and len(v)==1 else v for v in values]
        enabled = len(values)>1 and input('Rotate? [Y/n] ').lower() != 'n'
        minutes = int(input('Minutes [5]: ') or 5) if enabled else 5
        config[key] = dict(values=values, enabled=enabled, minutes=minutes)
    config['ip']['healthy_only'] = input('Healthy Connect IP only + automatic failover? [y/N] ').strip().lower() == 'y'
    if input('Rotate only healthy SNIs? [y/N] ').strip().lower() == 'y':
        config['sni']['healthy_only'] = True
        if not config['utls']:
            config['sni']['check_host'] = input('Real TLS server name (certificate hostname): ').strip()
    if config['utls']:
        config['outbound'] = input('Xray TLS outbound JSON file [outbound.json]: ') or 'outbound.json'
        config['socks'] = int(input('Local SOCKS port [10808]: ') or 10808)
    validate(config)
    with path.open('x') as out:
        json.dump(config, out, indent=2)
    print('Saved', path)


def validate(config):
    for key in ('ip', 'sni', 'utls'):
        section = config[key]
        if key == 'utls' and section is None:
            continue
        values = section['values']
        if not isinstance(values, list) or not values or not all(isinstance(v,str) and v for v in values):
            raise ValueError(key + ': enter at least one value')
        if type(section['enabled']) is not bool or type(section['minutes']) is not int or section['minutes'] < 1:
            raise ValueError(key + ': enabled must be boolean and minutes a positive integer')
        for v in values:
            if key == 'ip':
                ipaddress.IPv4Address(v)
            elif key == 'sni':
                check_name(v, 'SNI')
            elif v not in PROFILES:
                raise ValueError('Unknown uTLS profile: ' + v)
    if type(config['ip'].get('healthy_only', False)) is not bool:
        raise ValueError('ip.healthy_only must be true or false')
    section = config['sni']
    if type(section.get('healthy_only', False)) is not bool:
        raise ValueError('healthy_only must be true or false')
    if section.get('healthy_only') and not config['utls']:
        check_name(section.get('check_host', ''), 'real TLS check_host')
    if config['utls']:
        if type(config['socks']) is not int or not 1 <= config['socks'] <= 65535:
            raise ValueError('Invalid SOCKS port')


def xconfig(outbound, profiles, port, base):
    result = dict(inbounds=[], outbounds=[], routing=dict(rules=[]))
    for i, profile in enumerate(profiles):
        tag = 'profile-' + str(i)
        ob = copy.deepcopy(outbound)
        stream = ob['streamSettings']
        security = stream['security']
        if security not in ('tls','reality') or not stream[security+'Settings'].get('serverName'):
            raise ValueError('TLS with explicit serverName required')
        stream[security+'Settings']['fingerprint'] = profile
        if ob['protocol'] not in ('vless', 'vmess', 'trojan', 'shadowsocks'):
            raise ValueError('Use VLESS, VMess or Trojan')
        settings = ob['settings']
        endpoints = settings.get('vnext', settings.get('servers', [settings]))
        if len(endpoints) != 1 or 'address' not in endpoints[0]:
            raise ValueError('Expected one endpoint')
        endpoints[0].update(address=LOCAL, port=port)
        ob.pop('mux',None)
        settings.pop('multiplex',None)
        ob.update(tag=tag)
        result['inbounds'].append(dict(tag=tag, listen=LOCAL, port=base+i, protocol='socks',settings={'udp':False}))
        result['outbounds'].append(ob)
        result['routing']['rules'].append(dict(type='field', inboundTag=[tag], outboundTag=tag))
    return result


async def pipe(reader, writer):
    while True:
        data = await reader.read(65536)
        if not data:
            writer.write_eof()
            return
        writer.write(data)
        await writer.drain()


async def bridge(reader, writer, rotation, base):
    upstream = None
    try:
        profile = rotation.current('utls')
        profile_index = rotation.profiles.index(profile) + 1
        ports = getattr(rotation, 'ports', None) or list(range(base,base+len(rotation.profiles)))
        port = ports[profile_index - 1]
        from .log import say
        peer = writer.get_extra_info("peername")
        local = writer.get_extra_info("sockname")
        say('uTLS', f"SELECT fingerprint={profile} profile={profile_index}/{len(rotation.profiles)} interval={rotation.config['utls']['minutes']}m client={peer} local={local} status=selected-for-this-socks-session", always=True)
        # Retry only a failed local dial, never replay a SOCKS session.
        for candidate in [port] + [n for n in ports if n != port]:
            try:
                remote, upstream = await asyncio.wait_for(asyncio.open_connection(LOCAL, candidate), 1.5)
                break
            except (OSError, asyncio.TimeoutError):
                say('SOCKS', f'Local branch {candidate} unavailable', always=True)
        if upstream is None:
            return
        await asyncio.gather(pipe(reader, upstream), pipe(remote, writer))
    except OSError as error:
        from .log import say
        say('SOCKS', str(error), always=True)
    finally:
        writer.close()
        if upstream:
            upstream.close()


class Rotation:
    def __init__(self, path):
        self.config = json.loads(path.read_text())
        validate(self.config)
        u = self.config['utls']
        self.profiles = [] if not u else list(dict.fromkeys(u['values'] if u['enabled'] else u['values'][:1]))
        if u:
            self.outbound = json.loads((path.parent / self.config['outbound']).read_text())
        self.healthy_ip = self.config['ip'].get('healthy_only', False)
        self.check_host = None
        if self.config['sni'].get('healthy_only'):
            self.check_host = (self.outbound['streamSettings']['tlsSettings']['serverName']
                               if u else self.config['sni']['check_host'])
            check_name(self.check_host, 'real TLS server name')
        self.start = time.monotonic()

    def current(self, key):
        return pick(self.config[key], time.monotonic()-self.start)

    @contextmanager
    def running(self, port):
        self.start = time.monotonic()
        if not self.profiles:
            yield
            return
        socks = self.config['socks']
        base = next(n for n in (29080, 29100, 29120) if not {port,socks}.intersection(range(n,n+6)))
        binary = shutil.which('xray')
        if not binary:
            die('Xray missing', 'install xray in PATH or set utls to null')
        conf = xconfig(self.outbound, self.profiles, port, base)
        proc = subprocess.Popen([binary,'run','-format','json','-config','stdin:'],stdin=subprocess.PIPE)
        loop = asyncio.new_event_loop()
        server = None
        try:
            proc.stdin.write(json.dumps(conf).encode())
            proc.stdin.close()
            time.sleep(.5)
            if proc.poll() is not None:
                raise ValueError('Xray startup failed')
            server = loop.run_until_complete(asyncio.start_server(
                lambda r,w: bridge(r,w,self,base), LOCAL,socks))
            def serve():
                async def monitor():
                    while proc.poll() is None:
                        await asyncio.sleep(.5)
                    server.close()
                    print('Xray stopped',flush=True)
                    os.kill(os.getpid(),signal.SIGTERM)
                loop.create_task(monitor())
                loop.run_forever()
            thread = threading.Thread(target=serve,daemon=True)
            thread.start()
            print(f'SOCKS5 {LOCAL}:{socks}', flush=True)
            yield
        finally:
            if server:
                loop.call_soon_threadsafe(loop.stop)
                thread.join()
                server.close()
                for task in asyncio.all_tasks(loop):
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*asyncio.all_tasks(loop),return_exceptions=True))
            loop.close()
            proc.terminate()
            proc.wait()


def command(argv, run):
    try:
        force = '--healthy-sni' in argv
        force_ip = '--healthy-ip' in argv
        argv = [arg for arg in argv if arg not in ('--healthy-sni','--healthy-ip')]
        path = Path(argv[0] if argv else 'rotation.json')
        if not path.exists():
            setup(path)
        rot = Rotation(path)
        if force_ip:
            rot.healthy_ip = True
        if rot.healthy_ip:
            print('Healthy Connect IP: ON | automatic TCP failover | retry after 30s', flush=True)
        if force and not rot.check_host:
            rot.check_host = (rot.outbound['streamSettings']['tlsSettings']['serverName']
                              if rot.config['utls'] else rot.config['sni'].get('check_host')
                              or input('Real TLS server name (certificate hostname): ').strip())
            check_name(rot.check_host, 'real TLS server name')
        if rot.check_host:
            print('Healthy SNI only: ON | TLS checks per IP | retry after 30s', flush=True)
        args = ['proxy','--ip',rot.current('ip'),'--sni',rot.current('sni')]
        extra = argv[1:]
        if '--method' not in extra and not any(x.startswith('--method=') for x in extra):
            args += ['--method','spoof-sni']
        return run(args+extra, rot)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError) as error:
        die(f'Rotation: {error}', 'check rotation.json, outbound and available ports')
