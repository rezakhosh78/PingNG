import json, re, sys, textwrap, threading, time, types

settings = types.SimpleNamespace(verbose=True, iface="", ciphers="", alpn="http/1.1", jsonlog="", decoy="", real="")

CTX = threading.local()
PRINTING = threading.Lock()

PASS, BLOCKED, FAIL, ERROR = "PASS", "BLOCKED", "FAIL", "ERROR"

GREEN, YELLOW, DIM = "32", "33", "2"
BOLD_RED, BOLD_GREEN, BOLD_YELLOW, BOLD_MAGENTA, BOLD_CYAN = "1;31", "1;32", "1;33", "1;35", "1;36"

NOTE = "NOTE"
RESULT = "RESULT"
KERNEL = "KERNEL"
LABEL_WIDTH = 8
SCREEN_WIDTH = 110
MANUAL_WIDTH = 75
ERROR_INDENT = "       "
KEPT_TOGETHER = r"\./sni-spoofing-plus .*?(?=\. [A-Z]|\.?$)|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC|\b[\d.]+ m?s\b"
KEPT_SPACE = "\0"
ACK_FLAG = "."
SHOWN_TAGS = ("conn", "flow")
SHOWN_TEXT_BYTES = 24
SHOWN_HEX_BYTES = 12
TEXT_BYTES = set(range(32, 127)) | {10, 13}
EXIT_OK, EXIT_FAILED, EXIT_BAD_USE, EXIT_INTERRUPTED = 0, 1, 2, 130

NAME = r"[\w.-]*\w"
FIELD_WORDS = "seq|ack|urg|length|ttl|Flags|segs_out|segs_in|sent|received|unacked|retrans|acked|notsent|rtt|fd|offset|options"
COLOUR_OF = {"cut": BOLD_MAGENTA, "real": GREEN, "decoy": YELLOW, "field": DIM, "mark": DIM}

def ts(t=None):
    t = time.time() if t is None else t
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t % 1 * 1000):03d}"

def start_clock(since=None, **tag):
    CTX.t0 = time.time() if since is None else since
    if tag:
        CTX.tag = tag

def clock():
    return time.time() - getattr(CTX, "t0", time.time())

def elapsed(seconds):
    return f"{seconds:.6f} s"

def watching():
    return enabled and settings.verbose

def jlog(rec):
    if settings.jsonlog:
        t = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"
        try:
            with open(settings.jsonlog, "a") as f:
                f.write(json.dumps({"time": stamp, **rec}, default=str) + "\n")
        except OSError as e:
            path, settings.jsonlog = settings.jsonlog, ""
            die(f"cannot write the JSON log {path!r}: {e.strerror or e}", "--log takes a file in a folder that exists, that you may write to and that has room")

def paint(color, text):
    return f"\033[{color}m{text}\033[0m" if sys.stdout.isatty() else text

def paint_result(result, text):
    return paint(BOLD_GREEN if result == PASS else BOLD_RED, text)

def colour_pattern():
    exact = lambda name: rf"(?<![\w.-]){re.escape(name)}(?![\w-])"
    kinds = [("cut", r" \| ")]
    if settings.real:
        kinds.append(("real", exact(settings.real)))
    if settings.decoy:
        kinds.append(("decoy", exact(settings.decoy)))
    kinds.append(("real", "|".join(rf"(?<={word}){NAME}" for word in ("SNI ", "sni=", "Host ", "host=", "name="))))
    kinds.append(("field", rf"\b[a-z_]+=|(?<![\w.-])(?:{FIELD_WORDS})(?= [\[\d<])"))
    kinds.append(("mark", r"[,;()\[\]]|: | -> | <- | > "))
    return [kind for kind, _ in kinds], re.compile("|".join(f"({pattern})" for _, pattern in kinds))

def colored(text):
    if not sys.stdout.isatty():
        return text
    kinds, pattern = colour_pattern()
    return pattern.sub(lambda m: paint(COLOUR_OF[kinds[m.lastindex - 1]], m.group(0)), text)

def wrapped(text, width, indent=""):
    kept = re.sub(KEPT_TOGETHER, lambda found: found.group(0).replace(" ", KEPT_SPACE), text)
    lines = textwrap.wrap(kept, width, subsequent_indent=indent, break_long_words=False, break_on_hyphens=False) or [kept]
    return [line.replace(KEPT_SPACE, " ") for line in lines]

def shown_line(label, text):
    if label == RESULT:
        word, space, rest = text.partition(" ")
        return paint_result(word, word) + space + colored(rest)
    return colored(text)

def gap():
    CTX.gap = settings.verbose

def packet(local, remote, begin, end, ttl, what="", ack=1, flags="P.", urg=None, options="", note=""):
    return {"src": f"{local[0]}:{local[1]}", "dst": f"{remote[0]}:{remote[1]}", "flags": flags, "seq": [begin + 1, end + 1], "ack": ack, "urg": urg,
            "length": end - begin, "ttl": ttl, "options": options, "what": "; ".join(x for x in (what, note) if x)}

def datagram(local, remote, length, ttl, what="", options=""):
    return {"src": f"{local[0]}:{local[1]}", "dst": f"{remote[0]}:{remote[1]}", "udp": True, "length": length, "ttl": ttl, "options": options, "what": what}

def packet_line(p):
    options = f", {p['options']}" if p["options"] else ""
    what = f": {p['what']}" if p["what"] else ""
    if p.get("udp"):
        return f"IP {p['src']} > {p['dst']}: UDP, length {p['length']}, ttl {p['ttl']}{options}{what}"
    urg = "" if p["urg"] is None else f", urg {p['urg']}"
    ack = f", ack {p['ack']}" if ACK_FLAG in p["flags"] else ""
    return f"IP {p['src']} > {p['dst']}: Flags [{p['flags']}], seq {p['seq'][0]}:{p['seq'][1]}{ack}{urg}, length {p['length']}, ttl {p['ttl']}{options}{what}"

def kernel(c, under=()):
    resent = f" ({c['retrans_bytes']} bytes)" if c["retrans_bytes"] else ""
    say(KERNEL, f"segs_out {c['sent']}, segs_in {c['received']}, unacked {c['unacked']} segs, retrans {c['retrans']}{resent}, acked {c['acked']} bytes, notsent {c['notsent']} bytes, rtt {c['rtt_us'] / 1000:.1f} ms", under=under, **c)

def result_line(result, detail, seconds):
    say(RESULT, f"{result} {seconds:.2f} s  {detail}", always=True)

def show(b):
    if all(c in TEXT_BYTES for c in b[:SHOWN_TEXT_BYTES]):
        return repr(b[:SHOWN_TEXT_BYTES].decode())
    return f"hex {b[:SHOWN_HEX_BYTES].hex()}{'...' if len(b) > SHOWN_HEX_BYTES else ''}"


from collections import deque
events = deque(maxlen=150)
enabled = False

def say(label, text, *args, **kwargs):
    if enabled and (settings.verbose or kwargs.get("always")):
        with PRINTING:
            if enabled:
                events.append(f"{ts()} {label} {str(text)[:240]}")

def die(msg, hint=""):
    say("ERROR", msg, always=True)
    raise ValueError(msg)
