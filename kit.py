#!/usr/bin/env python3
"""Prepare a local Compose secret or inspect Open WebUI connection settings offline."""

import argparse
import getpass
import os
from pathlib import Path
import re
import stat
import sys
import warnings

BASE = "https://gateway.api429.com/v1"
ROOT = Path(__file__).resolve().parent
KEY = ROOT / ".local" / "api429_key"
LIMIT = 65536
NAMES = {
    "OPENAI_API_BASE_URL", "OPENAI_API_BASE_URLS", "OPENAI_API_KEY", "OPENAI_API_KEYS",
    "OPENAI_BASE_URL", "OPENAI_API_BASE", "ENABLE_OPENAI_API", "WEBUI_AUTH",
    "ENABLE_FORWARD_USER_INFO_HEADERS", "ENABLE_OPENAI_API_PASSTHROUGH",
    "ENABLE_PERSISTENT_CONFIG",
}


class Problem(Exception):
    """Only constant messages are safe to print."""


def valid_key(key):
    return (0 < len(key) <= 4096 and key.isascii() and key.isprintable()
            and not re.search(r'[\s;$<>"\x27]', key)
            and key.lower() not in {"replace-me", "your_api_key", "changeme", "your_api429_key"})


def private_directory(path):
    metadata = path.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        raise Problem("E_DIRECTORY  Require a private directory owned by you (mode 700).")


def setup(path):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    private_directory(path.parent)
    if path.exists() or path.is_symlink():
        raise Problem("E_EXISTS  A key already exists. No changes made.")
    if not sys.stdin.isatty():
        raise Problem("E_TERMINAL  Use an interactive terminal for setup.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("API429 key (hidden): ")
    if not valid_key(key):
        raise Problem("E_KEY  Paste one raw key without spaces, quotes or a Bearer prefix.")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Problem("E_EXISTS  Refusing to overwrite a file.") from None
    with os.fdopen(fd, "wb") as target:
        target.write((key + "\n").encode("ascii"))


def check(path):
    private_directory(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise Problem("E_PERMISSIONS  Require a private regular key file (mode 600), no links.")
    with path.open("rb") as f:
        data = f.read(4098)
    if len(data) > 4097 or not valid_key(data.decode("ascii").removesuffix("\n")):
        raise Problem("E_KEY  Expected one raw key. Run setup in a fresh directory.")


def parse_env(raw):
    # A restricted format avoids evaluating shell syntax or expanding variables.
    if len(raw) > LIMIT:
        raise Problem("E_SIZE  Input exceeds 64 KiB.")
    found = {}
    for line in raw.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", name.strip()):
            raise Problem("E_FORMAT  Use plain NAME=value lines.")
        name, value = name.strip(), value.strip()
        if name not in NAMES:
            continue
        if name in found:
            raise Problem("E_DUPLICATE  Remove duplicate Open WebUI settings.")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise Problem("E_FORMAT  Check closing quotes.")
            value = value[1:-1]
        found[name] = value
    return found


def diagnose(env):
    errors = []
    if "OPENAI_BASE_URL" in env or "OPENAI_API_BASE" in env:
        errors.append("E_ALIAS  Replace SDK URL aliases with OPENAI_API_BASE_URLS.")
    for key in ("OPENAI_API_BASE_URL", "OPENAI_API_KEY"):
        if env.get(key) and env.get(key + "S"):
            errors.append("E_SHADOW  A plural setting overrides a singular setting. Keep one.")
    base = env.get("OPENAI_API_BASE_URLS") or env.get("OPENAI_API_BASE_URL", "")
    keys = env.get("OPENAI_API_KEYS") or env.get("OPENAI_API_KEY", "")
    if ";" in base or ";" in keys:
        if len(base.split(";")) != len(keys.split(";")):
            errors.append("E_PAIRS  URL and key counts differ. Check semicolon separators.")
        if any(not part.strip() for part in base.split(";")):
            errors.append("E_EMPTY_URL  Empty URL slots may select the default provider.")
        errors.append("E_MULTIPLE  This kit expects a single provider and key.")
    if base != BASE:
        errors.append("E_URL  Use https://gateway.api429.com/v1 without a trailing slash or method.")
    if not valid_key(keys):
        errors.append("E_KEY  Set OPENAI_API_KEYS to one raw key without a Bearer prefix.")
    for flag, expected in {
        "WEBUI_AUTH": True,
        "ENABLE_OPENAI_API": True,
        "ENABLE_FORWARD_USER_INFO_HEADERS": False,
        "ENABLE_OPENAI_API_PASSTHROUGH": False,
    }.items():
        if flag in env and env[flag].lower() != str(expected).lower():
            errors.append(f"E_POLICY  Set {flag}={expected} for this profile.")
    if env.get("ENABLE_PERSISTENT_CONFIG", "True").lower() != "false":
        errors.append("W_SAVED  Saved settings may take precedence. Verify the active connection in Admin.")
    return errors


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Usage error. Run python3 kit.py --help.\n")


def main():
    parser = Parser(prog="kit.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=["setup", "check", "check-env"])
    parser.add_argument("file", nargs="?", help="check-env only, plain settings file or - for stdin")
    args = parser.parse_args()
    if bool(args.file) != (args.command == "check-env"):
        parser.error("invalid file usage")
    try:
        if args.command == "check-env":
            if args.file == "-":
                raw = sys.stdin.buffer.read(LIMIT + 1)
            else:
                with Path(args.file).open("rb") as stream:
                    raw = stream.read(LIMIT + 1)
            findings = diagnose(parse_env(raw))
            for issue in findings:
                print(issue)
            if any(issue.startswith("E_") for issue in findings):
                return 1
        else:
            if args.command == "setup":
                setup(KEY)
            check(KEY)
    except Problem as error:
        print(error, file=sys.stderr)
        return 1
    except (OSError, UnicodeError, EOFError, getpass.GetPassWarning, KeyboardInterrupt):
        print("E_INPUT  Check the terminal, file and permissions. Run setup before check.", file=sys.stderr)
        return 2
    print("Local checks passed. No connection attempted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
