"""Convert a subset of X-Mouse simulated keystrokes into a Fairy config."""

import argparse
import json
import re
from pathlib import Path

from .config import parse_config
from .model import ConfigError

BUTTONS = {"{LMB}": "left", "{RMB}": "right", "{MMB}": "middle"}
TOKEN = re.compile(
    r"(?:(?P<mode>\{PRESS\}|\{RELEASE\}))?"
    r"(?P<input>[a-z0-9]|\{[LRM]MB\})|\{WAITMS:(?P<ms>[0-9]+)\}",
    re.ASCII | re.IGNORECASE,
)


def convert(source: str) -> list:
    steps = []
    held = set()
    pos = 0
    while pos < len(source):
        if source[pos] in "\r\n":
            pos += 1
            continue
        match = TOKEN.match(source, pos)
        if not match:
            raise ValueError(f"Unsupported input at offset {pos}: {source[pos:pos+20]!r}")
        pos = match.end()
        if match["ms"] is not None:
            steps.append(["delay", int(match["ms"])])
            continue

        token = match["input"].upper()
        mode = (match["mode"] or "").upper()
        kind = "mouse" if token in BUTTONS else "key"
        name = BUTTONS.get(token, token.lower())
        if mode == "{RELEASE}":
            if token not in held:
                raise ValueError(f"Release without press: {token}")
            held.remove(token)
            steps.append([kind + "_up", name])
        elif token in held:
            raise ValueError(f"Already held: {token}")
        elif mode == "{PRESS}":
            held.add(token)
            steps.append([kind + "_down", name])
        elif kind == "mouse":
            steps.append(["mouse_click", name])
        else:
            steps.extend([["key_down", name], ["key_up", name]])
    if held:
        raise ValueError(f"Missing release: {sorted(held)}")
    if not steps:
        raise ValueError("Empty macro")
    return steps


def render(source: str, name: str) -> str:
    steps = convert(source)
    macro = {"id": "combo", "name": name, "steps": []}
    config = {"profiles": [{"name": name, "macros": [macro]}]}
    # Keep each step on one line, even for long sequences.
    body = ",\n".join("            " + json.dumps(step) for step in steps)
    result = json.dumps(config, ensure_ascii=False, indent=2).replace(
        '"steps": []', '"steps": [\n' + body + '\n          ]'
    ) + "\n"
    parse_config(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("code", nargs="?")
    inputs.add_argument("-i", "--input", type=Path, help="UTF-8 file containing only the sequence")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--name", default="X-Mouse")
    args = parser.parse_args()
    try:
        source = args.input.read_text(encoding="utf-8-sig") if args.input else args.code
        result = render(source, args.name)
        if args.output:
            args.output.write_text(result, encoding="utf-8")
        else:
            print(result, end="")
    except (ConfigError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
