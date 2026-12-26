import os, socket, struct
from ..log import clock, datagram, die, say
from ..quic import dns_query, quic_initial
from .base import Method

IP_HEADER_BYTES = 20
MOST_IP_OPTION_BYTES = 40
UDP_HEADER_BYTES = 8
LARGEST_IP_PACKET = 65535
STUN_BINDING_REQUEST = 0x0001
STUN_MAGIC_COOKIE = 0x2112A442
STUN_TRANSACTION_ID_BYTES = 12
PADDED_BYTES = 1500

def largest_datagram(a):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        a.drop.start(s)
        options = len(s.getsockopt(socket.IPPROTO_IP, socket.IP_OPTIONS, MOST_IP_OPTION_BYTES))
    finally:
        s.close()
    return LARGEST_IP_PACKET - IP_HEADER_BYTES - options - UDP_HEADER_BYTES

class Datagram(Method):
    group = "udp"
    datagram = True
    decoy = True
    shows_name = False
    first_datagram_note = "the client's first datagram, after the decoy"
    no_decoy_note = "the client's first datagram, no decoy before it"

    def check_decoy(self, a):
        pass

    def to_wire(self, data, flow):
        return data

    def before_first(self, server, a, size, local_ip):
        normal_ttl = server.getsockopt(socket.IPPROTO_IP, socket.IP_TTL)
        fd = server.fileno()
        sends = []
        a.drop.start(server)
        try:
            for _ in range(a.repeat):
                decoy, what = self.make_decoy(a, size)
                sends.append((clock(), len(decoy), server.sendto(decoy, (a.ip, a.port)), what))
        finally:
            a.drop.stop(server, normal_ttl)
        local = (local_ip, server.getsockname()[1])
        say(a.drop.label, a.drop.start_call(fd))
        for at, size, sent, what in sends:
            say('SEND', f"sendto(fd {fd}, {size}) = {sent}", at=at, packets=[datagram(local, (a.ip, a.port), sent, a.drop.ttl or normal_ttl, f"decoy, {what}", a.drop.mark)])
        say(a.drop.label, a.drop.stop_call(fd, normal_ttl))

class DnsDecoy(Datagram):
    shows_name = True

    def make_decoy(self, a, size):
        return dns_query(a.sni), f"DNS query, type A, name={a.sni}"

class QuicDecoy(Datagram):
    shows_name = True

    def make_decoy(self, a, size):
        return quic_initial(a.sni), f"QUIC Initial, ClientHello, SNI {a.sni}"

class StunDecoy(Datagram):
    def make_decoy(self, a, size):
        return struct.pack("!HHI", STUN_BINDING_REQUEST, 0, STUN_MAGIC_COOKIE) + os.urandom(STUN_TRANSACTION_ID_BYTES), "STUN Binding Request"

class JunkDecoy(Datagram):
    def make_decoy(self, a, size):
        return os.urandom(size), "random bytes"

class OwnBytesDecoy(Datagram):
    takes_noise = True

    def check_decoy(self, a):
        size, room = len(a.decoy_hex) // 2, largest_datagram(a)
        if size > room:
            die(f"--noise holds {size} bytes, but a UDP datagram sent with {a.drop.option} carries at most {room}", "give fewer bytes in --noise")

    def make_decoy(self, a, size):
        return bytes.fromhex(a.decoy_hex), "the --noise bytes"

class NoDecoy(Datagram):
    decoy = False
    first_datagram_note = Datagram.no_decoy_note

    def before_first(self, server, a, size, local_ip):
        pass

class PadUntilReply(NoDecoy):
    no_decoy_note = f"the client's first datagram, padded to {PADDED_BYTES} bytes when shorter: more than one packet, so it leaves as IP fragments"
    first_datagram_note = no_decoy_note

    def to_wire(self, data, flow):
        if flow.down or len(data) >= PADDED_BYTES:
            return data
        return data + os.urandom(PADDED_BYTES - len(data))

METHODS = [
    DnsDecoy("udp-dns", "sends a DNS A query for WHITELISTED_DOMAIN. Use --port 53", where="proxy"),
    QuicDecoy("udp-quic", "sends a QUIC v1 Initial for WHITELISTED_DOMAIN", where="proxy"),
    StunDecoy("udp-stun", "sends a STUN Binding Request", where="proxy"),
    JunkDecoy("udp-junk", "sends random bytes, as many as the first client datagram", where="proxy"),
    OwnBytesDecoy("udp-custom", "sends your --noise bytes", where="proxy"),
    PadUntilReply("udp-pad", f"pads datagrams with random bytes to {PADDED_BYTES} bytes until the server answers, so they fragment. No decoy", where="proxy"),
    NoDecoy("udp-plain", "relays datagrams unchanged, no decoy", where="proxy"),
]
