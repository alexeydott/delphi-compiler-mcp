"""Record/verify that installation leaves other IDE registrations unchanged."""

import argparse
import hashlib
import json
import winreg
from pathlib import Path


def read_tree(path):
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        return None
    with key:
        values, children = [], {}
        count, value_count, _ = winreg.QueryInfoKey(key)
        for i in range(value_count):
            name, value, kind = winreg.EnumValue(key, i)
            values.append((name, repr(value), kind))
        for i in range(count):
            name = winreg.EnumKey(key, i)
            children[name] = read_tree(path + "\\" + name)
        return {"values": sorted(values), "children": children}


def snapshot():
    roots = {}
    for version in ("19.0", "21.0", "22.0", "37.0"):
        data = {
            name: read_tree("Software\\Embarcadero\\BDS\\" + version + "\\" + name)
            for name in (
                "Known Packages",
                "Known IDE Packages",
                "Experts",
                "Environment Variables",
            )
        }
        roots[version] = hashlib.sha256(
            json.dumps(data, sort_keys=True).encode()
        ).hexdigest()
    return roots


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["record", "verify"])
    parser.add_argument(
        "--file", type=Path, default=Path("tests/artifacts/install-isolation.json")
    )
    args = parser.parse_args()
    current = snapshot()
    if args.mode == "record":
        args.file.parent.mkdir(parents=True, exist_ok=True)
        args.file.write_text(json.dumps(current, indent=2), encoding="utf-8")
    else:
        assert current == json.loads(args.file.read_text(encoding="utf-8")), (
            "Other IDE registrations changed"
        )
    print(args.mode, "OK:", ", ".join(current))
