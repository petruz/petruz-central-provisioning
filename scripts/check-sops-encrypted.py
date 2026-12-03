#!/usr/bin/env python3
"""pre-commit hook: every value in a *.sops.* file must be SOPS ciphertext.

Fails when a file has no sops metadata, when the metadata limits encryption to
some keys (encrypted_regex & co.), or when any value is not ENC[...].
Prints key paths only, never values.
"""
import json
import sys

import yaml

PARTIAL_RULES = ("encrypted_regex", "encrypted_suffix", "unencrypted_regex",
                 "unencrypted_suffix", "encrypted_comment_regex", "unencrypted_comment_regex")


def leaves(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from leaves(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from leaves(value, f"{path}[{i}]")
    else:
        yield path, node


def check(filename):
    with open(filename, encoding="utf-8") as fh:
        data = json.load(fh) if filename.endswith(".json") else yaml.safe_load(fh)
    if not isinstance(data, dict) or "sops" not in data:
        return [f"{filename}: not SOPS-encrypted (no 'sops' metadata)"]
    meta = dict(data["sops"])
    # sops always records its default opt-out suffix; only that exact default is accepted.
    if meta.get("unencrypted_suffix") == "_unencrypted":
        del meta["unencrypted_suffix"]
    errors = [f"{filename}: sops metadata sets '{rule}' (partial encryption)"
              for rule in PARTIAL_RULES if rule in meta]
    for path, value in leaves({k: v for k, v in data.items() if k != "sops"}):
        if not (isinstance(value, str) and value.startswith("ENC[")):
            errors.append(f"{filename}: value at '{path}' is not encrypted")
    return errors


def main(argv):
    errors = [e for f in argv for e in check(f)]
    for error in errors:
        print(error)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
