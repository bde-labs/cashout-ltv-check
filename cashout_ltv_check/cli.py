import json
import sys
from typing import Any, Callable, Dict, List, Optional

from .checks import audit
from .load import load_caps, load_loan, read_text
from .model import MAX_BYTES, NL, InputError

USAGE = "error: expected --caps CAPS.json [--json] FILE..."


def read_file(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(MAX_BYTES + 1)


def ascii_text(value: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in value)


def fail(path: str, reason: str) -> int:
    sys.stderr.write("error: " + ascii_text(path) + ": " + ascii_text(reason) + NL)
    return 2


def main(argv: List[str], read: Optional[Callable[[str], bytes]] = None) -> int:
    reader = read or read_file
    as_json = False
    caps_path: Optional[str] = None
    paths: List[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json" and not as_json:
            as_json = True
        elif a == "--caps" and caps_path is None and i + 1 < len(argv) and not argv[i + 1].startswith("--") and argv[i + 1] != "":
            i += 1
            caps_path = argv[i]
        elif a.startswith("--") or a == "":
            sys.stderr.write(USAGE + NL)
            return 2
        else:
            paths.append(a)
        i += 1
    if caps_path is None or not paths:
        sys.stderr.write(USAGE + NL)
        return 2
    try:
        caps = load_caps(read_text(reader(caps_path), MAX_BYTES))
    except OSError:
        return fail(caps_path, "cannot read file")
    except InputError as exc:
        return fail(caps_path, str(exc))
    rows: List[Dict[str, Any]] = []
    for p in paths:
        try:
            loan = load_loan(read_text(reader(p), MAX_BYTES), caps)
        except OSError:
            return fail(p, "cannot read file")
        except InputError as exc:
            return fail(p, str(exc))
        for f in audit(loan):
            rows.append({"file": p, "check": f.check, "severity": f.severity, "message": f.message})
    errors = sum(1 for r in rows if r["severity"] == "error")
    infos = sum(1 for r in rows if r["severity"] == "info")
    if as_json:
        print(json.dumps({"findings": rows, "files": len(paths), "errors": errors, "infos": infos}, sort_keys=True))
    else:
        for r in rows:
            print(ascii_text(r["file"] + ": " + r["check"] + " " + r["severity"] + ": " + r["message"]))
        print("files: " + str(len(paths)) + ", errors: " + str(errors) + ", infos: " + str(infos))
    return 1 if errors else 0


def main_cli() -> int:
    return main(sys.argv[1:])
