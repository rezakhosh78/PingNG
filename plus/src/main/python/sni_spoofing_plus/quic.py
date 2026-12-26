import hmac, os, struct
from .tls import HANDSHAKE_HEADER, RECORD_HEADER, SESSION_ID_AT, extensions, make_hello, set_u16, u16

QUIC_V1_INITIAL_SALT = bytes.fromhex('38762cf7f55934b34d179ae6a4c80cadccbb7f0a')
QUIC_V1_LONG_INITIAL = b'\xc3\x00\x00\x00\x01'
QUIC_DATAGRAM_BYTES = 1200
QUIC_TRANSPORT_PARAMETERS = 57
CONNECTION_ID_BYTES = 8
PACKET_NUMBER_BYTES = 4
PACKET_LENGTH_BYTES = 2
CRYPTO_FRAME_AT_ZERO = b'\x06\x00'
MAX_IDLE_TIMEOUT, INITIAL_MAX_DATA, MAX_DATA_BIDI_LOCAL, MAX_DATA_BIDI_REMOTE, MAX_DATA_UNI, MAX_STREAMS_BIDI, MAX_STREAMS_UNI, SOURCE_CONNECTION_ID = 1, 4, 5, 6, 7, 8, 9, 15
IDLE_MS, CONNECTION_WINDOW, STREAM_WINDOW, STREAMS = 30000, 1048576, 262144, 100
VARINT_ONE_BYTE, VARINT_TWO_BYTES = 64, 16384
VARINT_TWO_BYTES_FLAG, VARINT_FOUR_BYTES_FLAG = 0x4000, 0x80000000
AES_BLOCK = 16
AES_KEY_WORDS, AES_ROUNDS = 4, 10
AES_POLYNOMIAL = 0x1b
SBOX_CONSTANT = 0x63
GCM_POLYNOMIAL = 0xe1 << 120
GCM_NONCE_BYTES = 12
HEADER_MASK_BITS = 0x0f
SECRET_BYTES = 32
TLS13_LABEL = b'tls13 '
DNS_QUERY_FLAGS = bytes.fromhex('01000001000000000000')
DNS_TYPE_A_CLASS_IN = b'\x00\x01\x00\x01'
DNS_ID_BYTES = 2

def aes_sbox():
    p = q = 1
    box = [SBOX_CONSTANT] + [0] * 255
    while True:
        p = p ^ p << 1 & 255 ^ (AES_POLYNOMIAL if p & 128 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 255
        if q & 128:
            q ^= 9
        box[p] = q ^ (q << 1 | q >> 7) & 255 ^ (q << 2 | q >> 6) & 255 ^ (q << 3 | q >> 5) & 255 ^ (q << 4 | q >> 4) & 255 ^ SBOX_CONSTANT
        if p == 1:
            return box

SBOX = aes_sbox()

def gf_double(b):
    return (b << 1 ^ AES_POLYNOMIAL) & 255 if b & 128 else b << 1

def aes_keys(key):
    words = [list(key[i:i + 4]) for i in range(0, AES_BLOCK, 4)]
    round_constant = 1
    for i in range(AES_KEY_WORDS, AES_KEY_WORDS * (AES_ROUNDS + 1)):
        word = list(words[i - 1])
        if i % AES_KEY_WORDS == 0:
            word = [SBOX[word[1]] ^ round_constant, SBOX[word[2]], SBOX[word[3]], SBOX[word[0]]]
            round_constant = gf_double(round_constant)
        words.append([x ^ y for x, y in zip(words[i - AES_KEY_WORDS], word)])
    return [sum(words[r * 4:r * 4 + 4], []) for r in range(AES_ROUNDS + 1)]

def aes_block(round_keys, block):
    state = [x ^ y for x, y in zip(block, round_keys[0])]
    for r in range(1, AES_ROUNDS + 1):
        state = [SBOX[state[(i + 4 * (i % 4)) % AES_BLOCK]] for i in range(AES_BLOCK)]
        if r < AES_ROUNDS:
            mixed = []
            for c in range(0, AES_BLOCK, 4):
                column = state[c:c + 4]
                column_xor = column[0] ^ column[1] ^ column[2] ^ column[3]
                mixed += [column[i] ^ column_xor ^ gf_double(column[i] ^ column[(i + 1) % 4]) for i in range(4)]
            state = mixed
        state = [x ^ y for x, y in zip(state, round_keys[r])]
    return bytes(state)

def gcm(key, nonce, data, aad):
    round_keys = aes_keys(key)
    hash_key = int.from_bytes(aes_block(round_keys, bytes(AES_BLOCK)), 'big')

    def multiply(x):
        product = 0
        v = hash_key
        for i in range(127, -1, -1):
            if x >> i & 1:
                product ^= v
            v = v >> 1 ^ (GCM_POLYNOMIAL if v & 1 else 0)
        return product

    def counter_block(n):
        return aes_block(round_keys, nonce + struct.pack('!I', n))
    sealed = b''.join(bytes(x ^ y for x, y in zip(data[i:i + AES_BLOCK], counter_block(2 + i // AES_BLOCK))) for i in range(0, len(data), AES_BLOCK))
    tag = 0
    for part in (aad, sealed):
        for i in range(0, len(part), AES_BLOCK):
            tag = multiply(tag ^ int.from_bytes(part[i:i + AES_BLOCK].ljust(AES_BLOCK, b'\x00'), 'big'))
    tag = multiply(tag ^ (len(aad) * 8 << 64 | len(sealed) * 8))
    return sealed + bytes(x ^ y for x, y in zip(tag.to_bytes(AES_BLOCK, 'big'), counter_block(1)))

def varint(n):
    return bytes([n]) if n < VARINT_ONE_BYTE else struct.pack('!H', n | VARINT_TWO_BYTES_FLAG) if n < VARINT_TWO_BYTES else struct.pack('!I', n | VARINT_FOUR_BYTES_FLAG)

def quic_keys(dcid):

    def expand_label(secret, name, size):
        return hmac.new(secret, struct.pack('!HB', size, len(TLS13_LABEL) + len(name)) + TLS13_LABEL + name + b'\x00\x01', 'sha256').digest()[:size]
    client_secret = expand_label(hmac.new(QUIC_V1_INITIAL_SALT, dcid, 'sha256').digest(), b'client in', SECRET_BYTES)
    return (expand_label(client_secret, b'quic key', AES_BLOCK), expand_label(client_secret, b'quic iv', GCM_NONCE_BYTES), expand_label(client_secret, b'quic hp', AES_BLOCK))

def quic_initial(sni):
    hello = bytearray(make_hello(sni, False, True)[3][RECORD_HEADER:])
    dcid = os.urandom(CONNECTION_ID_BYTES)
    scid = os.urandom(CONNECTION_ID_BYTES)
    key, iv, header_key = quic_keys(dcid)
    packet_number = bytes(PACKET_NUMBER_BYTES)
    parameters = ((MAX_IDLE_TIMEOUT, varint(IDLE_MS)), (INITIAL_MAX_DATA, varint(CONNECTION_WINDOW)), (MAX_DATA_BIDI_LOCAL, varint(STREAM_WINDOW)), (MAX_DATA_BIDI_REMOTE, varint(STREAM_WINDOW)),
                  (MAX_DATA_UNI, varint(STREAM_WINDOW)), (MAX_STREAMS_BIDI, varint(STREAMS)), (MAX_STREAMS_UNI, varint(STREAMS)), (SOURCE_CONNECTION_ID, scid))
    transport = b''.join(varint(number) + varint(len(value)) + value for number, value in parameters)
    extension = struct.pack('!HH', QUIC_TRANSPORT_PARAMETERS, len(transport)) + transport
    p = extensions(hello, SESSION_ID_AT - RECORD_HEADER)[0]
    set_u16(hello, p, u16(hello, p) + len(extension))
    hello[1:HANDSHAKE_HEADER] = (len(hello) - HANDSHAKE_HEADER + len(extension)).to_bytes(HANDSHAKE_HEADER - 1, 'big')
    hello += extension
    header = QUIC_V1_LONG_INITIAL + bytes([CONNECTION_ID_BYTES]) + dcid + bytes([CONNECTION_ID_BYTES]) + scid + varint(0)
    payload = CRYPTO_FRAME_AT_ZERO + varint(len(hello)) + bytes(hello)
    payload += bytes(max(0, QUIC_DATAGRAM_BYTES - len(header) - PACKET_LENGTH_BYTES - PACKET_NUMBER_BYTES - len(payload) - AES_BLOCK))
    header += struct.pack('!H', VARINT_TWO_BYTES_FLAG | PACKET_NUMBER_BYTES + len(payload) + AES_BLOCK) + packet_number
    sealed = gcm(key, iv, payload, header)
    mask = aes_block(aes_keys(header_key), sealed[:AES_BLOCK])
    return bytes([header[0] ^ mask[0] & HEADER_MASK_BITS]) + header[1:-PACKET_NUMBER_BYTES] + bytes(x ^ y for x, y in zip(packet_number, mask[1:1 + PACKET_NUMBER_BYTES])) + sealed

def dns_query(name):
    labels = b''.join(bytes([len(label)]) + label.encode() for label in name.strip('.').split('.'))
    return os.urandom(DNS_ID_BYTES) + DNS_QUERY_FLAGS + labels + b'\x00' + DNS_TYPE_A_CLASS_IN
