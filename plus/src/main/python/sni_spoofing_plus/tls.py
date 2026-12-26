from functools import lru_cache
import os, random, re, ssl, struct
from .log import settings, show

def cut_drawing(data, cuts):
    span = sni_span(data) or host_value_span(data)
    if not span:
        return 'no SNI found'
    start, end = span
    name = data[start:end].decode('latin1')
    inside = sorted(c - start for c in cuts if start < c < end)
    parts = [name[i:j] for i, j in zip([0] + inside, inside + [len(name)])]
    before = '..' + ' | ..' * sum(1 for c in cuts if 0 < c < start) + (' | ' if start in cuts else '')
    after = (' | ' if end in cuts else '') + '..' + ' | ..' * sum(1 for c in cuts if end < c < len(data))
    return before + ' | '.join(parts) + after

HTTP_REQUEST = re.compile(rb"(\r\n)?([A-Z]+) (\S+) [^\r]*\r\n(?:[^\r]*\r\n)*?[Hh]ost: ?([^\r]*)\r")
RECORD_NAMES = {0x14: "ChangeCipherSpec", 0x15: "alert", 0x16: "handshake", 0x17: "application data"}

def seen_as(b):
    span = sni_span(b)
    if span:
        return f"ClientHello, SNI {b[span[0]:span[1]].decode('latin1')}"
    request = HTTP_REQUEST.match(b)
    if request:
        target = "" if request[3] == b"/" else f" {request[3].decode('latin1')}"
        return f"{'empty line, ' if request[1] else ''}HTTP {request[2].decode()}{target}, Host {request[4].decode('latin1')}"
    return show(b)

def kind(data):
    if data[:1] == bytes([HANDSHAKE_RECORD]) and data[RECORD_HEADER:RECORD_HEADER + 1] == bytes([CLIENT_HELLO]):
        return "ClientHello"
    return "HTTP request" if HTTP_REQUEST.match(data) else "data"

def records_summary(data):
    parts, p = [], 0
    while p + RECORD_HEADER <= len(data) and data[p] in RECORD_NAMES:
        size = u16(data, p + RECORD_LENGTH_AT)
        parts.append(f"{RECORD_NAMES[data[p]]} {size}")
        p += RECORD_HEADER + size
    return f"TLS records: {', '.join(parts)}" if parts and p == len(data) else f"{len(data)} bytes"

HANDSHAKE_RECORD = 0x16
CLIENT_HELLO = 0x01
RECORD_HEADER = 5
HANDSHAKE_HEADER = 4
VERSION_BYTES = 2
RANDOM_BYTES = 32
SESSION_ID_AT = RECORD_HEADER + HANDSHAKE_HEADER + VERSION_BYTES + RANDOM_BYTES
EXTENSION_HEADER = 4
SERVER_NAME = 0
SNI_LENGTH_AT, SNI_LIST_LENGTH_AT, SNI_NAME_LENGTH_AT, SNI_NAME_AT = 2, 4, 7, 9
SPARE_TYPE_BYTES = range(0x0a, 0x100, 0x10)
QUIC_CURVES = ("X25519", "prime256v1")
SMALL_HELLO_CURVE = "X25519"
HOST_HEADER = b"\r\nhost:"
LINE_END = b"\r\n"
SECOND_LEVEL_SUFFIXES = (b"co", b"com", b"net", b"org", b"gov", b"ac", b"edu")
LABELS_WORD = "labels"
FIXED_CUT = 100
LONGEST_LABEL = 63
SHORTEST_DOTTED_NAME = 6
FILLER_SUFFIX = b".com"
LETTERS = b"abcdefghijklmnopqrstuvwxyz"

RECORD_LENGTH_AT = 3
HANDSHAKE_LENGTH_AT = RECORD_HEADER + 1
HANDSHAKE_LENGTH_BYTES = 3
LENGTH_BYTES = 2

def u16(data, at):
    return int.from_bytes(data[at:at + LENGTH_BYTES], "big")

def set_u16(data, at, value):
    data[at:at + LENGTH_BYTES] = struct.pack("!H", value)

def record_end(data):
    return RECORD_HEADER + u16(data, RECORD_LENGTH_AT)

def hello_end(data):
    return RECORD_HEADER + HANDSHAKE_HEADER + int.from_bytes(data[HANDSHAKE_LENGTH_AT:HANDSHAKE_LENGTH_AT + HANDSHAKE_LENGTH_BYTES], "big")

def client_hello(ctx, name):
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    obj = ctx.wrap_bio(incoming, outgoing, server_hostname=name)
    try:
        obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return obj, incoming, outgoing, outgoing.read()

def hello_bytes(sni, verify=True):
    return make_hello(sni, verify)[3]

def make_hello(sni, verify=True, quic=False):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.set_alpn_protocols(["h3"] if quic else settings.alpn.split(","))
    if settings.ciphers and not quic:
        ctx.set_ciphers(settings.ciphers)
    if quic:
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.options &= ~ssl.OP_ENABLE_MIDDLEBOX_COMPAT
        for curve in QUIC_CURVES:
            try:
                ctx.set_ecdh_curve(curve)
                break
            except (ValueError, ssl.SSLError):
                pass
    if not verify:
        ctx.verify_mode = ssl.CERT_NONE
    return client_hello(ctx, sni)

TLSEXT_PADDING = 0x10

# Reuse only the serialization context. Each BIO generates a new handshake.
# Live server certificate checks use a separate context in make_hello.

@lru_cache(maxsize=2)
def _serialization_context(pad):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if not pad:
        ctx.options &= ~TLSEXT_PADDING
    try:
        ctx.set_ecdh_curve(SMALL_HELLO_CURVE)
    except (ValueError, ssl.SSLError):
        pass
    return ctx

def small_hello(name, pad=True):
    return client_hello(_serialization_context(pad), name)[3]

def extensions(hello, start=SESSION_ID_AT):
    p = start
    p += 1 + hello[p]
    p += LENGTH_BYTES + u16(hello, p)
    p += 1 + hello[p]
    return p, p + LENGTH_BYTES + u16(hello, p)

def extension_types(hello, p, end):
    seen = set()
    q = p + LENGTH_BYTES
    while q + EXTENSION_HEADER <= min(end, len(hello)):
        seen.add(bytes(hello[q:q + LENGTH_BYTES]))
        q += EXTENSION_HEADER + u16(hello, q + LENGTH_BYTES)
    return seen, q

def spare_type(seen):
    return next(bytes([v, v]) for v in SPARE_TYPE_BYTES if bytes([v, v]) not in seen)

def sni_span(b):
    try:
        if b[0] != HANDSHAKE_RECORD or b[RECORD_HEADER] != CLIENT_HELLO:
            return None
        limit = min(len(b), record_end(b))
        p, end = extensions(b)
        if p + LENGTH_BYTES > limit:
            return None
        p += LENGTH_BYTES
        while p + EXTENSION_HEADER <= min(end, limit):
            kind = u16(b, p)
            size = u16(b, p + LENGTH_BYTES)
            if kind == SERVER_NAME:
                start = p + SNI_NAME_AT
                n = u16(b, p + SNI_NAME_LENGTH_AT)
                return (start, start + n) if n and start + n <= limit else None
            p += EXTENSION_HEADER + size
    except IndexError:
        pass
    return None

def host_span(data):
    i = data.lower().find(HOST_HEADER)
    if i < 0:
        return None
    j = data.find(LINE_END, i + len(LINE_END))
    return (i + len(HOST_HEADER), len(data) if j < 0 else j)

def host_value_span(data):
    span = host_span(data)
    if not span:
        return None
    start, end = span
    while start < end and data[start:start + 1].isspace():
        start += 1
    return (start, end) if start < end else None

def cut_point(data):
    span = sni_span(data)
    if span:
        middle = (span[0] + span[1]) // 2
        return (middle, 'inside the SNI' if middle > span[0] else 'just before the SNI, a name of 1 byte has no inside')
    span = host_span(data)
    if span:
        return ((span[0] + span[1]) // 2, 'inside the Host header')
    return (max(1, min(len(data) // 2, FIXED_CUT)), 'no SNI or Host header found, fixed offset')

def tls_record_split(data, at):
    if len(data) <= RECORD_HEADER or data[0] != HANDSHAKE_RECORD:
        return None
    end = record_end(data)
    if end > len(data):
        return None
    body = data[RECORD_HEADER:end]
    cuts = sorted(set(x - RECORD_HEADER for x in ([at] if isinstance(at, int) else at)))
    if not cuts or not all(0 < j < len(body) for j in cuts):
        return None
    return b''.join(data[:RECORD_LENGTH_AT] + struct.pack('!H', e - b) + body[b:e] for b, e in zip([0] + cuts, cuts + [len(body)])) + data[end:]

CUT_WORD = rf"(name|mid|end|sld|midsld|ext|[0-9]+)([+-][0-9]+)?|{LABELS_WORD}"

def label_cuts(data, span):
    start, end = span
    labels = data[start:end].split(b'.')
    suffix_labels = 2 if len(labels) > 2 and labels[-2].lower() in SECOND_LEVEL_SUFFIXES else 1
    cuts = []
    at = start
    for label in labels[:-suffix_labels]:
        if len(label) > 1:
            cuts.append(at + random.randrange(1, len(label)))
        at += len(label) + 1
    return cuts

def cut_list(data, spec):
    span = sni_span(data)
    cuts = set()
    for word in spec.split(','):
        if word == LABELS_WORD:
            cuts.update(label_cuts(data, span) if span else ())
            continue
        m = re.fullmatch(CUT_WORD, word)
        place, offset = m.group(1), int(m.group(2) or 0)
        if place.isdigit():
            at = int(place)
        elif not span:
            continue
        else:
            start, end = span
            labels = data[start:end].split(b'.')
            sld = start + (len(b'.'.join(labels[:-2])) + 1 if len(labels) > 2 else 0)
            sld_length = len(labels[-2]) if len(labels) > 1 else end - start
            at = {'name': start, 'mid': (start + end) // 2, 'end': end, 'sld': sld, 'midsld': sld + sld_length // 2, 'ext': start - SNI_NAME_AT}[place]
        if 0 < at + offset < len(data):
            cuts.add(at + offset)
    return sorted(cuts)

def grow_hello(hello, at, n):
    try:
        if n < EXTENSION_HEADER or hello[0] != HANDSHAKE_RECORD or len(hello) != record_end(hello):
            return None
        p, end = extensions(hello)
        seen, stopped = extension_types(hello, p, end)
        if stopped != end or not p + LENGTH_BYTES <= at <= end:
            return None
        grown = bytearray(hello[:at] + spare_type(seen) + struct.pack("!H", n - EXTENSION_HEADER) + bytes(n - EXTENSION_HEADER) + hello[at:])
        set_u16(grown, RECORD_LENGTH_AT, len(grown) - RECORD_HEADER)
        grown[HANDSHAKE_LENGTH_AT:HANDSHAKE_LENGTH_AT + HANDSHAKE_LENGTH_BYTES] = (len(grown) - RECORD_HEADER - HANDSHAKE_HEADER).to_bytes(HANDSHAKE_LENGTH_BYTES, "big")
        set_u16(grown, p, u16(hello, p) + n)
        return bytes(grown)
    except (IndexError, StopIteration, struct.error):
        return None

def fake_sni_decoy(hello, span, name):
    white = name.encode()
    shrink = (span[1] - span[0]) - len(white)
    session_id_at = SESSION_ID_AT
    session_id_length = hello[session_id_at]
    extensions_length_at, end = extensions(hello)
    extension_at = span[0] - SNI_NAME_AT
    filler = b""
    cut_from_session_id = 0
    if shrink < 0:
        cut_from_session_id = -shrink
    elif shrink > 0:
        cut_from_session_id = max(0, EXTENSION_HEADER - shrink)
        filler = spare_type(extension_types(hello, extensions_length_at, end)[0]) + struct.pack("!H", max(0, shrink - EXTENSION_HEADER)) + bytes(max(0, shrink - EXTENSION_HEADER))
    if cut_from_session_id > session_id_length:
        return None, f"the session id has {session_id_length} bytes, {cut_from_session_id} would have to be removed"
    decoy = bytearray(hello[:span[0]])

    def add(at, delta):
        set_u16(decoy, at, u16(decoy, at) + delta)

    add(extensions_length_at, cut_from_session_id)
    for length_at in (SNI_LENGTH_AT, SNI_LIST_LENGTH_AT, SNI_NAME_LENGTH_AT):
        add(extension_at + length_at, -shrink)
    decoy += white + filler
    decoy[session_id_at] = session_id_length - cut_from_session_id
    del decoy[session_id_at + 1 + session_id_length - cut_from_session_id:session_id_at + 1 + session_id_length]
    how = f"server_name lengths changed by {-shrink:+d}"
    if filler:
        how += f", an extension of type 0x{filler[:LENGTH_BYTES].hex()} with zero-filled content ({len(filler)} bytes in all) added after it"
    if cut_from_session_id:
        how += f", session id shortened from {session_id_length} to {session_id_length - cut_from_session_id} bytes"
    return bytes(decoy), how if shrink else "same length, only the name bytes differ"

def random_letters(n):
    return bytes(LETTERS[c % len(LETTERS)] for c in os.urandom(n))

def host_decoy(n, white):
    spare = n - len(white)
    if spare == 0:
        return white.encode()
    if 2 <= spare <= LONGEST_LABEL + 1:
        return random_letters(spare - 1) + b'.' + white.encode()
    return random_letters(n - len(FILLER_SUFFIX)) + FILLER_SUFFIX if n >= SHORTEST_DOTTED_NAME else random_letters(n)
