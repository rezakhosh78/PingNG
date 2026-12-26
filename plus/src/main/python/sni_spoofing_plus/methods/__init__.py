from . import hide, host, plain, spoof, udp

GROUPS = (
    ("baseline", "baseline: nothing changed"),
    ("name", "name: writes the name differently"),
    ("hide", "hide: cuts or reorders the real ClientHello so the name is unreadable"),
    ("spoof", "spoof: sends a decoy first, which --drop stops before the server"),
    ("host", "host: plain HTTP only (--port 80)"),
    ("udp", "UDP / QUIC: sends a decoy datagram before the first client datagram"),
)

METHODS = {m.name: m for module in (plain, hide, spoof, host, udp) for m in module.METHODS}

PLAIN = "plain"
QUICK = [PLAIN, "spoof-ClientHello", "spoof-get", "spoof-post", "spoof-ws", "spoof-masque"] + [m.name for m in hide.METHODS]
NAME_WIDTH = 18
OWN_NOISE = "noise-custom"

AUTO_ORDER = ["spoof-get", "hide-record", "hide-record-split", "hide-urgent", "hide-urgent-lead", "spoof-post", "spoof-ws", "spoof-masque", "noise-ssh", "spoof-tls", "spoof-sni", "spoof-sni-record", "spoof-ClientHello", "spoof-name",
              "hide-split", "hide-mss", "hide-disorder", "hide-syn", "hide-record3", "hide-record-first", "hide-record-last",
              "noise-sip", "noise-http", "noise-h2", "noise-socks", "noise-appdata", "noise-stun", "noise-junk", "noise-custom", "spoof-port", "hide-urgent-white", "host-abs", "host-port", "host-eol", "host-case", "host-spell", "host-lf"]

def in_group(key):
    return [m for m in METHODS.values() if m.group == key]

def selected_by(word):
    return [m for m in METHODS.values() if m.selected_by(word)]
