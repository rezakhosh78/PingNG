import codecs, ipaddress, os, re, socket, ssl, sys, types
from .log import KEPT_SPACE, MANUAL_WIDTH, die, wrapped
from .drop import DROPS, POST_TTL_BREAK_1, POST_TTL_BREAK_2, LowBandTtl, TtlDrop
from .methods import AUTO_ORDER, METHODS, OWN_NOISE, selected_by
from .methods.shapes import DECOY_BYTES

H2 = "h2"
ALPNS = ("http/1.1", H2)

HTTPS_PORT = 443
HTTP_PORT = 80
HIGHEST_PORT = 65535
HIGHEST_TTL = 255
MOST_DECOY_BYTES = 65535
LONGEST_NAME = 253
LONGEST_LABEL = 63
OPTION_TEXT_INDENT = 14
HANG = 6
COMMAND_STARTS = ("sni-spoofing-plus ", "curl ")
OPTION_AND_VALUE = re.compile(r"--?[\w-]+ (?!-)\S+")
TWO_COLUMNS = re.compile(r"\S {2,}(?=\S)")
HEX_PREFIX = "0x"
MOST_DIGITS = 9
SHOWN_VALUE = 40
HIGHEST_BYTE = 255
CUT_POSITION = rf"(name|mid|end|sld|midsld|ext|[0-9]{{1,{MOST_DIGITS}}})([+-][0-9]{{1,{MOST_DIGITS}}})?|labels"

DROP_CHOICES = (
    ("ttl", "an IP TTL, middlebox < TTL < server, measured at start"),
    ("md5", "a TCP MD5 option, kind 19. Not compatible with: udp-*"),
    ("noop", "four NOP IP options, 01 01 01 01. Some routers drop it"),
    (POST_TTL_BREAK_1, "don't worry about it lol"),
    (POST_TTL_BREAK_2, "don't worry about it 2 lol"),
)
DROP_WIDTH = max(len(name) for name, text in DROP_CHOICES)
SENTENCE_BREAK = re.compile(r"(?<=\.) (?=[A-Z])")
DEFAULT_IN_BRACKETS = re.compile(r" \(([^()]*)\)(\.?)$")
FACT_STARTS = ("Valid range:", "Not compatible with:")

def argument(name, shown, kind, default, modes, text, low=None, high=None):
    return types.SimpleNamespace(name=name, shown=shown, kind=kind, default=default, modes=modes, text=text, low=low, high=high)

ARGUMENTS = (
    ("the basics", (
        argument("ip", "IP", "str", None, "pth", "IPv4 address of the server or CDN edge, not a hostname"),
        argument("sni", "DOMAIN", "str", "hcaptcha.com", "pth", "whitelisted domain the decoys carry ({default})"),
        argument("method", "METHOD", "str", "spoof-get", "p", "method for proxy and check. A udp-* method makes the proxy a UDP relay ({default})"),
        argument("noise", "BYTES", "special", "", "pt", "own decoy bytes for noise-custom and udp-custom: text 'SIP/2.0\\r\\n' or hex 0x5349502f"),
    )),
    ("the connection", (
        argument("port", "N", "int", HTTPS_PORT, "pth", "server port. Valid range: {low} - {high} ({default})", 1, HIGHEST_PORT),
        argument("lport", "N", "int", 18443, "pt", "local port on 127.0.0.1. Valid range: {low} - {high}. Not compatible with: check ({default})", 1, HIGHEST_PORT),
        argument("iface", "NAME", "str", "", "pth", "network interface to send through (the default route)"),
    )),
    ("decoys (spoof-*, noise-*, udp-*)", (
        argument("drop", "HOW", "special", "ttl", "pt", "what stops the decoy before the server ({default})\nOne of:\n"
                 + "\n".join(f"  {name:<{DROP_WIDTH}}  {text}" for name, text in DROP_CHOICES)),
        argument("ttl", "N", "special", "", "pt", f"decoy TTL. Valid range: 1 - {HIGHEST_TTL}. Not compatible with: --drop md5, noop, {POST_TTL_BREAK_1} (measured)"),
        argument("bytes", "N", "int", 0, "pt", f"decoy length in bytes. Valid range: 1 - {{high}} ({DECOY_BYTES}, or the noise length).\n"
                 f"For spoof-get, -post, -ws, -masque, spoof-tls and noise-*", 0, MOST_DECOY_BYTES),
        argument("pause", "N", "int", 30, "pt", "ms between the decoy and the real bytes. Valid range: {low} - {high} ({default})", 0, 1000),
        argument("repeat", "N", "int", 1, "p", "times the udp-* decoy datagram is sent. Valid range: {low} - {high} ({default})", 1, 20),
    )),
    ("tuning of hide-*", (
        argument("cut", "LIST", "str", "", "pt", "cut positions for hide-split, hide-record, hide-record-split, hide-urgent and hide-disorder. "
                 "A position is a byte number, name, mid, end, sld, midsld or ext, each with optional +N or -N, "
                 "or labels (one random cut in every label). Several with commas: name+1,midsld,end-1 (mid)"),
        argument("lead", "N", "int", 3, "pt", "urgent bytes hide-urgent-lead sends first. Valid range: {low} - {high} ({default})", 1, 20),
        argument("mss", "N", "int", 150, "pt", "segment size for hide-mss. Valid range: {low} - {high} ({default})", 88, 1460),
    )),
    ("output", (
        argument("quiet", "yes", "flag", False, "pt", "prints results only (off)"),
        argument("log", "FILE", "str", "", "pt", "appends a debug log to FILE as JSON lines (off)"),
    )),
    ("test, auto and check only", (
        argument("quick", "yes", "flag", False, "t", "tests the quick list: plain, the whole-message decoys (spoof-ClientHello, -get, -post, -ws, -masque) and hide-*. Not compatible with: --all, --only, auto, check (on)"),
        argument("all", "yes", "flag", False, "t", "tests every method. Not compatible with: --quick, --only, auto, check (off)"),
        argument("only", "LIST", "str", "", "t", "only these methods or groups, such as hide,spoof-get. Not compatible with: check (the quick list)"),
        argument("tries", "N", "int", 1, "t", "runs per method. Valid range: {low} - {high}. Not compatible with: check ({default})", 1, 100),
        argument("requests", "N", "int", 1, "t", "sends N HTTP requests after the TLS handshake, on the same TCP connection. Passes only if none are dropped. Valid range: {low} - {high}. Not compatible with: host-*, --upload, --alpn h2 ({default})", 1, 1000),
        argument("path", "PATH", "str", "/", "t", "path of the test request. A large file shows a later cut ({default})"),
        argument("upload", "N", "int", 0, "t", "POSTs N KB of random data instead of a GET. Valid range: {low} - {high}. Not compatible with: host-*, --requests, --alpn h2 ({default})", 0, 10240),
        argument("useragent", "'TEXT'", "str", "curl/8.5", "t", "User-Agent of the test request ({default})"),
        argument("ciphers", "LIST", "str", "", "t", "OpenSSL cipher list of the test ClientHello (the list OpenSSL picks)"),
        argument("alpn", "NAME", "str", "http/1.1", "t", "ALPN list of the test ClientHello: http/1.1, h2, or both with a comma. The request uses what the server picks ({default})"),
        argument("httpport", "N", "int", HTTP_PORT, "t", "plain HTTP port for host-* in test, auto and check. Valid range: {low} - {high} ({default})", 1, HIGHEST_PORT),
        argument("insecure", "yes", "flag", False, "t", "skips the certificate check (off)"),
    )),
)

ALL_ARGUMENTS = [arg for title, args in ARGUMENTS for arg in args]

DEFAULT = {arg.name: arg.default for arg in ALL_ARGUMENTS}

COMMANDS = ("proxy", "test", "auto", "check", "hops", "list", "help")

COMMAND_MODE = {"proxy": "p", "test": "t", "auto": "t", "check": "t", "hops": "h"}

NAMED = ("test", "auto", "check")

NOT_WITH_CHECK = ("only", "tries", "lport", "quick", "all")

ANY_CASE = {name.lower(): name for name in METHODS}
OLD_NAMES = {"spoof-hello": "spoof-ClientHello", "spoof-clienthello": "spoof-ClientHello", "case": "name-case", "dot": "name-dot", "abs-host": "host-abs", "white-host": "host-white", "udp-hex": "udp-custom", "changes-sni": "name", "plain-http": "host"}

OWN_BYTES = "your own bytes as --noise 'text' or --noise 0x5349502f322e300d0a"

SEE_HELP = "every option and its default: ./sni-spoofing-plus help"

SEE_LIST = "see the list: ./sni-spoofing-plus list"

MAN_INDENT = 7
GROUP_INDENT = 3
BOLD = "1"

SHORT = f"""SNI Spoofing Plus - TCP proxy with independent rotation timers

usage: ./sni-spoofing-plus easy  asks for your link
       ./sni-spoofing-plus rotate [rotation.json]  TCP rotation wizard
       ./sni-spoofing-plus test DOMAIN --ip IP  tries the methods
       ./sni-spoofing-plus auto DOMAIN --ip IP  tests, then proxy
       ./sni-spoofing-plus proxy --ip IP --method METHOD  starts the proxy
       ./sni-spoofing-plus check DOMAIN --ip IP --method METHOD  one test
       ./sni-spoofing-plus hops [DOMAIN] --ip IP  the decoy TTL
       ./sni-spoofing-plus list  the methods
       ./sni-spoofing-plus help  the manual
       ./sni-spoofing-plus version  the version

DOMAIN is the domain the firewall blocks.
IP is an IPv4 address of its server or CDN.
If ./sni-spoofing-plus does not start: chmod +x sni-spoofing-plus,
or run it as python3 sni-spoofing-plus"""

MAN_HEAD = f"""NAME
       SNI Spoofing Plus - TCP proxy with independent rotation timers

SYNOPSIS
       sni-spoofing-plus easy [LINK]
       sni-spoofing-plus rotate [rotation.json] [OPTIONS]
       sni-spoofing-plus test DOMAIN --ip IP [OPTIONS]
       sni-spoofing-plus auto DOMAIN --ip IP [OPTIONS]
       sni-spoofing-plus proxy --ip IP [--method METHOD] [OPTIONS]
       sni-spoofing-plus check DOMAIN --ip IP [--method METHOD] [OPTIONS]
       sni-spoofing-plus hops [DOMAIN] --ip IP
       sni-spoofing-plus list | help | version

DESCRIPTION
       A local proxy for Linux (Python 3, IPv4). It changes how the first bytes of a connection leave this machine, so a middlebox reads something different from what the server receives.

       DOMAIN is the real domain, not on the whitelist. IP is an IPv4 address of its server or CDN.

COMMANDS
       rotate [FILE]    creates or loads a TCP rotation profile (default rotation.json). Put the filename before proxy options. Each list uses a separate interval in minutes. Add --healthy-ip for TCP failover. Add --healthy-sni to check TLS before using a decoy.
       easy [LINK]      asks for a vless, trojan or vmess link, tries the main methods, starts the proxy with the first that passes and prints the link to import. The file sni-spoofing-plus-easy does the same
       test DOMAIN      tries the methods against the real server and shows which ones pass
       auto DOMAIN      tests, stops at the first method that passes, starts the proxy with it
       proxy            listens on 127.0.0.1 and applies one method (--method) to every connection
       check DOMAIN     runs one method once (--method or --noise)
       hops [DOMAIN]    counts the hops and finds the decoy TTL. With DOMAIN, also where the middlebox sits
       list             every method, by group
       help             this manual
       version          the version

OPTIONS
       After the command, in any order, as --name VALUE or --name=VALUE."""

MAN_METHODS = f"""
METHODS
       Every method, by group: sni-spoofing-plus list

       Which to try first:
       A blocklist (the firewall blocks the name):
              hide-record first, then the other hide-* methods
       A whitelist (only listed names work well):
              spoof-ClientHello --sni WHITELISTED_DOMAIN, then spoof-get, spoof-post
       The same, and the server answers on plain HTTP:
              host-white --port 80 --sni WHITELISTED_DOMAIN
       A method passes but the connection dies after a few answers:
              test again with --requests 20, and use a method that answers all of them"""

MAN_TAIL = f"""
EXAMPLES
       sni-spoofing-plus test your.domain --ip CDN_IP
       sni-spoofing-plus test your.domain --ip CDN_IP --sni WHITELISTED_DOMAIN --quiet --log result.json
       sni-spoofing-plus test your.domain --ip CDN_IP --sni WHITELISTED_DOMAIN --requests 20
       sni-spoofing-plus check your.domain --ip CDN_IP --method spoof-ClientHello --sni WHITELISTED_DOMAIN
       sni-spoofing-plus proxy --ip CDN_IP --method hide-record --lport 9000
       sni-spoofing-plus proxy --ip CDN_IP --method spoof-ClientHello --sni WHITELISTED_DOMAIN --ttl 9
       sni-spoofing-plus proxy --ip CDN_IP --port 80 --method host-abs
       sni-spoofing-plus proxy --ip SERVER_IP --port 53 --method udp-dns

       Try a running proxy:
              curl --resolve your.domain:{DEFAULT['lport']}:127.0.0.1 https://your.domain:{DEFAULT['lport']}/
              curl -H "Host: your.domain" http://127.0.0.1:{DEFAULT['lport']}/
              The second one is for --port 80.
       xray: outbound address 127.0.0.1, port {DEFAULT['lport']}, serverName your.domain.
       UDP methods: point the QUIC client at UDP 127.0.0.1:{DEFAULT['lport']}.

EXIT STATUS
       0      ok (test: at least one method passed)
       1      failed
       2      ERROR: bad arguments, or the server or the local port cannot be reached
       130    interrupted"""

def fit(line):
    if len(line) <= MANUAL_WIDTH:
        return [line]
    lead = len(line) - len(line.lstrip())
    columns = TWO_COLUMNS.search(line, lead)
    command = line.lstrip().startswith(COMMAND_STARTS)
    hang = columns.end() if columns else lead + HANG if command else lead
    return wrapped(OPTION_AND_VALUE.sub(lambda pair: pair.group(0).replace(" ", KEPT_SPACE), line) if command else line, MANUAL_WIDTH, " " * hang)

def help_text():
    bold = lambda text: f"\033[{BOLD}m{text}\033[0m" if sys.stdout.isatty() else text
    lines = [MAN_HEAD]
    indent = " " * MAN_INDENT
    for title, args in ARGUMENTS:
        lines.append("")
        lines.append(" " * GROUP_INDENT + title.strip()[:1].upper() + title.strip()[1:])
        for number, arg in enumerate(args):
            if number:
                lines.append("")
            first, *rest = arg.text.format(default=arg.default, low=arg.low, high=arg.high).split("\n")
            found = DEFAULT_IN_BRACKETS.search(first)
            sentences = SENTENCE_BREAK.split(first[:found.start()] + found.group(2) if found else first)
            what = [x for x in sentences if not x.startswith(FACT_STARTS)]
            facts = [x for x in sentences if x.startswith(FACT_STARTS)]
            text = what + ([f"Default: {found.group(1)}"] if found else []) + facts + [sentence for line in rest
                    for sentence in (SENTENCE_BREAK.split(line) if line == line.lstrip() else [line])]
            lines.append(f"{indent}--{arg.name}{'' if arg.kind == 'flag' else ' ' + arg.shown}")
            lines += [" " * OPTION_TEXT_INDENT + (line.rstrip().removesuffix(".") if line == line.lstrip() else line.rstrip()) for line in text]
    page = "\n".join(lines) + "\n" + MAN_METHODS + "\n" + MAN_TAIL
    page = "\n".join(fitted for line in page.split("\n") for fitted in fit(line))
    return re.sub(r"(?m)^[A-Z][A-Z ]+$", lambda found: bold(found.group(0)), page)

def read_options(words, stray=""):
    known = {arg.name: arg for arg in ALL_ARGUMENTS}
    names = ", ".join("--" + name for name in known)
    given = {}
    words = list(words)
    while words:
        word = words.pop(0)
        key, equals, value = word[2:].partition("=")
        if not word.startswith("--"):
            old = word.lstrip("-").partition("=")[0]
            die(f"{word!r} is not an option", f"options start with two dashes: --{old}{'' if known[old].kind == 'flag' else ' ' + known[old].shown}" if old in known else stray if stray and not word.startswith("-") else f"options: {names}")
        if key not in known:
            close = re.sub("[-_ ]", "", key.lower())
            die(f"unknown option --{key}", f"did you mean --{close} ?" if close in known else f"options: {names}")
        if key in given:
            die(f"--{key} is given twice", "give it once")
        if known[key].kind == "flag":
            if equals:
                die(f"--{key} takes no value", f"write --{key} alone to turn it on, or leave it out")
            value = "yes"
        elif not equals:
            if not words:
                die(f"--{key} has no value", f"write the value after it: --{key} {known[key].shown}")
            if words[0].startswith("--"):
                die(f"--{key} has no value", f"write the value after it: --{key} {known[key].shown}. Write it as --{key}=VALUE when the value starts with dashes")
            value = words.pop(0)
        if not value:
            die(f"--{key} has no value", f"write the value after it: --{key} {known[key].shown}")
        given[key] = ",".join(OLD_NAMES.get(x, ANY_CASE.get(x.lower(), x)) for x in value.split(",")) if key in ("method", "only") else value
    return given

def whole_number(value):
    return int(value) if value.isascii() and value.isdigit() and len(value) <= MOST_DIGITS else None

def brief(value):
    return repr(value) if len(value) <= SHOWN_VALUE else f"{value[:SHOWN_VALUE]!r}... ({len(value)} characters)"

def convert(arg, value):
    if value is None:
        return arg.default
    if arg.kind == "int":
        number = whole_number(value)
        if number is None:
            die(f"--{arg.name} must be a whole number of at most {MOST_DIGITS} digits, got {brief(value)}")
        return number
    if arg.kind == "flag":
        return True
    return value

def known_escape(escape):
    if re.fullmatch("[0-7]{1,3}", escape):
        return int(escape, 8) <= HIGHEST_BYTE
    return bool(re.fullmatch(r"x[0-9a-fA-F]{2}|[\\'\"abfnrtv]", escape))

def read_noise(a, noise):
    a.noise_raw = noise
    if noise.lower().startswith(HEX_PREFIX):
        digits = noise[len(HEX_PREFIX):]
        if not re.fullmatch("([0-9a-fA-F]{2})*", digits):
            die(f"--noise {noise!r} cannot be used: 0x must be followed by pairs of hex digits (0-9, a-f) and nothing else, no spaces", f"give {OWN_BYTES}; the built-in decoys are methods: --method noise-ssh, see ./sni-spoofing-plus list")
        raw = bytes.fromhex(digits)
    else:
        try:
            text = noise.encode("utf-8")
        except UnicodeEncodeError:
            die("--noise holds a byte that is not UTF-8 text", "give such bytes as hex, --noise 0x5349502f, or as \\xHH inside the text")
        for found in re.finditer(r"\\(x[0-9a-fA-F]{2}|[0-7]{1,3}|.?)", noise, re.DOTALL):
            if not known_escape(found.group(1)):
                die(f"--noise {noise!r} cannot be used: {found.group(0)} is not a backslash escape", "the escapes are \\r \\n \\t \\0 and \\xHH (two hex digits); write a real backslash as two")
        raw = codecs.escape_decode(text)[0]
    if not raw:
        die("--noise holds no bytes", f"give {OWN_BYTES}")
    a.decoy_hex = raw.hex()

def used_by(arg):
    return [command for command, letter in COMMAND_MODE.items() if letter in arg.modes and (command != "check" or arg.name not in NOT_WITH_CHECK) or command == "check" and arg.name == "method"]

def listed(words):
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)

def wrong_mode_hint(command, arg, given):
    if command == "hops":
        return "hops takes --ip, --port, --iface and --sni, and the domain to probe as its first word: ./sni-spoofing-plus hops DOMAIN --ip SERVER_IP"
    if command == "check" and arg.name in NOT_WITH_CHECK:
        return "check runs one method once and starts no proxy: give the method with --method (default spoof-get)"
    if arg.name == "method":
        value = given["method"]
        method = METHODS.get(value)
        if method is None:
            return f"{command} picks the methods itself, and {value!r} is not a method; {SEE_LIST}"
        if not method.test:
            return f"{command} picks the methods itself, and {value} works in the proxy only and cannot be tested: start the proxy with it to try it; {SEE_LIST}"
        noise = " --noise BYTES" if method.takes_noise and "noise" not in given else ""
        only = "" if command == "auto" and value not in AUTO_ORDER else f"To try only this one: --only {value}{noise}. "
        without = " Leave --noise out with it." if "noise" in given and not method.takes_noise else ""
        return f"{command} picks the methods itself. {only}To run it once: ./sni-spoofing-plus check DOMAIN --ip IP --method {value}{noise}.{without}"
    return f"it belongs to {listed(used_by(arg))}; {SEE_HELP}"

def parse(argv):
    words = list(argv)
    command = words.pop(0)
    if command not in COMMANDS:
        old_style = "=" in command and not command.startswith("-")
        die(f"{command!r} is not a command", "the command comes first and options have two dashes, for example: ./sni-spoofing-plus test your.domain --ip CDN_IP" if old_style else "commands: rotate, easy, proxy, test DOMAIN, auto DOMAIN, check DOMAIN, hops, list, help, version. For example: ./sni-spoofing-plus test your.domain --ip CDN_IP")
    if command == "list":
        if words:
            die(f"list takes no options and no name, got {' '.join(words)}", "write it alone: ./sni-spoofing-plus list")
        return types.SimpleNamespace(cmd=command)
    name = ""
    if command in NAMED or command == "hops" and words and not words[0].startswith("--"):
        if not words or not words[0] or words[0].startswith("--"):
            die(f"{command} needs the real name right after it" if command in NAMED else "the name after hops is empty", f"for example: ./sni-spoofing-plus {command} your.domain --ip CDN_IP")
        name = words.pop(0)
        if name == "help":
            die(f"'help' cannot be the name after {command}", "for the help text: ./sni-spoofing-plus help")
        check_name(name, f"the name after {command}")
    stray = f"the domain goes right after the command, and {name!r} is already there; options start with two dashes" if name else "the domain goes right after the command: ./sni-spoofing-plus hops DOMAIN --ip SERVER_IP" if command == "hops" else ""
    given = read_options(words, stray)
    mode = "test" if command in NAMED else command
    a = types.SimpleNamespace(cmd=mode, auto=command == "auto", check=command == "check", test=name, decoy_hex="", noise_raw="", drop_measured=False, path_ttl=None, path_hops=None, path_firewall=None, ramp=False)
    chosen = given.pop("method", None) if a.check else None
    for arg in ALL_ARGUMENTS:
        if arg.name in given and command not in used_by(arg):
            die(f"--{arg.name} is not used by {command}", wrong_mode_hint(command, arg, given))
        if arg.kind != "special":
            setattr(a, arg.name, convert(arg, given.get(arg.name)))
    if "noise" in given:
        read_noise(a, given["noise"])
    method = given.get("method")
    if mode == "proxy":
        takes_noise = method in METHODS and METHODS[method].takes_noise
        if a.decoy_hex and method is None:
            a.method = OWN_NOISE
        elif a.decoy_hex and not takes_noise:
            die(f"--noise is given together with --method {method}", f"--noise holds your own decoy bytes and goes with {' or '.join(name for name, m in METHODS.items() if m.takes_noise)}; leave --method out, or leave --noise out")
        elif not a.decoy_hex and takes_noise:
            die(f"--method {method} needs --noise", f"give {OWN_BYTES}")
    if a.check:
        if chosen == OWN_NOISE and not a.decoy_hex:
            die(f"--method {chosen} needs --noise", f"give {OWN_BYTES}")
        if a.decoy_hex and chosen not in (None, OWN_NOISE):
            die(f"--noise is given together with --method {chosen}", f"--noise holds your own decoy bytes and goes with {OWN_NOISE}; leave --method out, or leave --noise out")
        a.only = OWN_NOISE if a.decoy_hex else chosen or DEFAULT["method"]
        if a.only not in METHODS or not METHODS[a.only].test:
            die(f"check cannot run method {a.only!r}", "it takes one method that works in test mode; " + SEE_LIST)
        if METHODS[a.only].plain_http:
            if "port" in given and "httpport" in given:
                die("--port and --httpport are both given", f"check tests {a.only} on --port; leave --httpport out")
            a.port = a.httpport = a.port if "port" in given else a.httpport
    if a.ip is None:
        die("--ip is missing: give the IPv4 address of the server", "for example --ip 104.18.37.228")
    drop = given.get("drop", DEFAULT["drop"])
    drop = {key.lower(): key for key in DROPS}.get(drop.lower(), drop)
    if drop not in DROPS:
        die(f"--drop must be one of {', '.join(name for name, text in DROP_CHOICES)}, got {drop!r}")
    a.drop = DROPS[drop]()
    if a.drop.ramp and mode == "proxy":
        die(f"--drop {drop} is found by testing, and the proxy alone cannot test", f"run: ./sni-spoofing-plus auto DOMAIN --ip IP --drop {drop}")
    if "ttl" in given:
        if not a.drop.auto or a.drop.ramp:
            die(f"--ttl is given together with --drop {drop}", f"--ttl goes with --drop ttl or --drop {POST_TTL_BREAK_2}. Leave --ttl out to use --drop {drop}")
        ttl = whole_number(given["ttl"])
        if ttl is None or not 1 <= ttl <= HIGHEST_TTL:
            die(f"--ttl must be a whole number from 1 to {HIGHEST_TTL}, got {brief(given['ttl'])}")
        a.drop = LowBandTtl(ttl) if a.drop.low_band else TtlDrop(ttl)
    return a

def check_name(name, what):
    if not name.isascii():
        die(f"{what} ({name!r}) is not plain ASCII", "write an internationalised name in its xn-- form")
    if name.startswith("-"):
        die(f"{what} ({name!r}) starts with a dash, which no host name does", "give a name such as example.com; options start with two dashes and come after the name")
    label = f"[A-Za-z0-9_-]{{1,{LONGEST_LABEL}}}"
    if len(name) > LONGEST_NAME or not re.fullmatch(rf"({label}\.)*{label}", name) or not any(c.isalpha() for c in name):
        die(f"{what} ({name!r}) does not look like a host name", f"give a name such as example.com: letters, digits and hyphens in parts of 1 to {LONGEST_LABEL} characters, no address, no URL, no spaces, no dot at the end")

def validate(a):
    if not hasattr(os, "sendfile") or not sys.platform.startswith(("linux", "android")):
        die("this tool needs Linux or Android (sendfile zero-copy, IP_TTL, TCP_MAXSEG)", f"this system is {sys.platform}")
    try:
        ip = ipaddress.ip_address(a.ip)
    except ValueError:
        die(f"--ip must be an IPv4 address, got {a.ip!r}", "give four numbers such as 104.18.37.228. If you only have a name, resolve it on an uncensored network first: DNS for restricted names is often poisoned")
    if ip.version != 4:
        die(f"IPv6 is not supported ({a.ip})", "use an IPv4 address of the server")
    for arg in ALL_ARGUMENTS:
        if arg.low is not None and not arg.low <= getattr(a, arg.name) <= arg.high:
            die(f"--{arg.name} must be between {arg.low} and {arg.high}, got {getattr(a, arg.name)}")
    if a.iface:
        try:
            socket.if_nametoindex(a.iface)
        except OSError:
            die(f"network interface {a.iface!r} does not exist", "interfaces on this machine: " + ", ".join(n for _, n in socket.if_nameindex() if not n.startswith(("veth", "br-", "docker", "lo"))))
    check_name(a.sni, "the name in --sni")
    if re.search(r"[\x00-\x1f\x7f]|[^\x00-\xff]", a.useragent):
        die(f"--useragent must contain no line ends, control characters or characters outside Latin-1, got {a.useragent!r}")
    if a.all and (a.auto or a.only and not a.check) or a.quick and (a.auto or a.only and not a.check):
        die(f"--{'all' if a.all else 'quick'} is given together with {'auto' if a.auto else '--only'}", "auto tries the quick list first and then the rest. --only picks the methods itself")
    if not a.path.startswith("/") or re.search(r"[\x00-\x20\x7f]", a.path):
        die(f"--path must start with / and contain no spaces, tabs or line ends, got {a.path!r}")
    if not a.alpn or any(word not in ALPNS for word in a.alpn.split(",")):
        die(f"--alpn takes {' and '.join(ALPNS)}, one or both with a comma, got {a.alpn!r}")
    if a.requests > 1 and (a.upload or H2 in a.alpn.split(",")):
        die("--requests above 1 is given together with --upload or --alpn h2", "it repeats a plain HTTP/1.1 GET. Leave --upload out and keep the default --alpn http/1.1")
    if a.quick and a.all:
        die("--quick and --all are both given", "pick one; --quick is the default")
    if H2 in a.alpn.split(",") and a.upload:
        die("--upload is not available with --alpn h2", "run the upload test with the default --alpn http/1.1")
    if a.ciphers:
        try:
            ssl.create_default_context().set_ciphers(a.ciphers)
        except ssl.SSLError:
            die(f"--ciphers {a.ciphers!r} is not a cipher list OpenSSL accepts", "for example ECDHE+AESGCM or ECDHE+CHACHA20:ECDHE+AESGCM; list them with: openssl ciphers")
    if a.log:
        try:
            open(a.log, "a").close()
        except OSError as e:
            die(f"cannot write the JSON log {a.log!r}: {e.strerror or e}", "--log takes a file in a folder that exists and that you may write to")
    wanted = a.only.split(",") if a.only else []
    if "" in wanted:
        die(f"--only {a.only!r} has an empty word", "separate the methods and groups with single commas, for example --only plain,hide-record")
    bad = [word for word in wanted if not selected_by(word)]
    if bad:
        die(f"--only: {', '.join(bad)} is not a method or a group", "methods and groups: ./sni-spoofing-plus list")
    bad = [word for word in wanted if not any(m.test for m in selected_by(word))]
    if bad:
        die(f"--only: {', '.join(bad)} works in the proxy only and cannot be tested", f"leave it out of --only, and start the proxy with it to try it; {SEE_LIST}")
    if OWN_NOISE in wanted and not a.decoy_hex:
        die(f"--only {OWN_NOISE} needs --noise", f"give {OWN_BYTES}")
    if a.decoy_hex and wanted and not any(METHODS[OWN_NOISE].selected_by(word) for word in wanted):
        die(f"--noise is given, but --only {a.only} leaves out {OWN_NOISE}, the method that sends those bytes", f"add {OWN_NOISE} to --only, or leave --noise out")
    bad = [word for word in a.cut.split(",") if a.cut and not re.fullmatch(CUT_POSITION, word)]
    if bad:
        die(f"--cut: {', '.join(brief(word) for word in bad)} is not a cut position", "a position is a byte number or one of name, mid, end, sld, midsld, ext, each optionally with +N or -N, or the word labels; several are separated by commas, for example --cut name+1,midsld")
    chosen = [m for word in wanted for m in selected_by(word)]
    if chosen and all(m.plain_http for m in chosen) and (a.requests > 1 or a.upload):
        die(f"--{'upload' if a.upload else 'requests'} is given, but only host-* methods are selected", "host-* methods send their own plain HTTP request and do not use it. Leave it out")
    if a.cmd != "proxy":
        return
    if a.method not in METHODS:
        die(f"unknown method {a.method!r}", SEE_LIST)
    method = METHODS[a.method]
    if not method.proxy:
        die(f"method {a.method!r} cannot be used in proxy mode: it changes the ClientHello itself, and the proxy relays a ClientHello the client already built", SEE_LIST)
    if method.plain_http and a.port == HTTPS_PORT:
        die(f"the {a.method} method speaks plain HTTP, but --port is {HTTPS_PORT}", f"add --port {HTTP_PORT}, or another plain HTTP port of the server such as 8080")
    if method.datagram and a.drop.low_band:
        die(f"--drop {POST_TTL_BREAK_2} cannot be used with a UDP method", "use --drop ttl with the udp-* methods")
    if method.datagram and a.drop.tcp_only:
        die(f"{a.drop.option} is a TCP option and cannot stop a UDP decoy", "use --drop ttl with the udp-* methods")
