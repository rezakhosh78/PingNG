"""Read-only validation of the bundled DNSTT clients and signed split/universal APKs."""
import collections
import hashlib
import json
import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
PINS = json.loads((ROOT / "UPSTREAM_VERSIONS.json").read_text())["DNSTT"]["abis"]


def verify(abi, data):
    digest = hashlib.sha256(data).hexdigest()
    if abi not in PINS or digest != PINS[abi]["sha256"]:
        raise ValueError(f"Unexpected DNSTT client for {abi}: {digest}")


def check_apk(path):
    with zipfile.ZipFile(path) as apk:
        counts = collections.Counter(apk.namelist())
        abis = {n.split("/")[1] for n in counts if n.startswith("lib/") and n.endswith(".so")}
        if not abis:
            raise ValueError(f"No native libraries in {path}")
        for abi in abis:
            name = f"lib/{abi}/libdnstt.so"
            if counts[name] != 1:
                raise ValueError(f"Missing or duplicate {name} in {path}")
            verify(abi, apk.read(name))
        print(path.name, sorted(abis), "DNSTT OK")


if __name__ == "__main__":
    for abi in PINS:
        verify(abi, (ROOT / "app/libs" / abi / "libdnstt.so").read_bytes())
    print("Bundled DNSTT clients OK")
    for arg in sys.argv[1:]:
        path = pathlib.Path(arg)
        apks = sorted(path.glob("*.apk")) if path.is_dir() else [path]
        if not apks:
            raise SystemExit(f"No APKs in {path}")
        for apk in apks:
            check_apk(apk)
