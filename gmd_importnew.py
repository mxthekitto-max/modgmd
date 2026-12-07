#!/usr/bin/env python3
"""
Import .gmd level files into Geometry Dash WITHOUT any mods.

It edits your local levels save file (CCLocalLevels.dat) directly:
the new level is added to the top of My Levels as an editable level.

Works on Windows and Android saves (XOR-encoded). Close the game first!

Usage:
    python gmd_import.py level.gmd [more.gmd ...]
    python gmd_import.py level.gmd --dat "C:\\path\\to\\CCLocalLevels.dat"
"""
import argparse
import base64
import gzip
import os
import re
import shutil
import sys
import time
from pathlib import Path

XOR_KEY = 11
TOKEN = re.compile(r"<d>|</d>")
EMPTY_SAVE = (
    '<?xml version="1.0"?><plist version="1.0" gjver="2.0"><dict>'
    "<k>LLM_01</k><d><k>_isArr</k><t /></d><k>LLM_02</k><i>35</i></dict></plist>"
)


def default_dat():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "GeometryDash" / "CCLocalLevels.dat"
    return None


def decode_save(raw: bytes) -> str:
    data = bytes(b ^ XOR_KEY for b in raw.rstrip(b"\x00"))
    data += b"=" * (-len(data) % 4)
    return gzip.decompress(base64.urlsafe_b64decode(data)).decode("utf-8")


def encode_save(text: str) -> bytes:
    packed = base64.urlsafe_b64encode(gzip.compress(text.encode("utf-8"), mtime=0))
    return bytes(b ^ XOR_KEY for b in packed)


def level_bodies(list_body: str):
    """Split the LLM_01 array body into the inner text of each level dict."""
    bodies, depth, start = [], 0, 0
    for m in TOKEN.finditer(list_body):
        if m.group() == "<d>":
            if depth == 0:
                start = m.end()
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                bodies.append(list_body[start:m.start()])
    return bodies


def prepare_level(gmd_text: str) -> str:
    body = gmd_text.strip().lstrip("\ufeff")
    # Real .gmd files are a full plist: <?xml?><plist><dict> ...level data... </dict></plist>.
    # Only the inside of the <dict> belongs in the save file.
    m = re.search(r"<dict>(.*)</dict>", body, re.DOTALL)
    if m:
        body = m.group(1)
    elif body.startswith("<d>") and body.endswith("</d>"):
        body = body[3:-4]
    body = body.strip()
    if "<plist" in body or "<?xml" in body or "<dict" in body:
        raise ValueError("couldn't cleanly unwrap this .gmd file")
    if "<k>k4</k>" not in body:
        raise ValueError("no level data (k4) found - is this a real .gmd file?")
    # Make it a fresh local level: no online ID, editor level type.
    body = re.sub(r"<k>k1</k><i>-?\d+</i>", "<k>k1</k><i>0</i>", body)
    if re.search(r"<k>k21</k><i>-?\d+</i>", body):
        body = re.sub(r"<k>k21</k><i>-?\d+</i>", "<k>k21</k><i>2</i>", body)
    else:
        body += "<k>k21</k><i>2</i>"
    return body


def add_levels(save_xml: str, new_bodies):
    marker = "<k>LLM_01</k><d>"
    idx = save_xml.find(marker)
    if idx == -1:
        raise ValueError("couldn't find the level list in the save file")
    start = idx + len(marker)
    depth, end = 1, None
    for m in TOKEN.finditer(save_xml, start):
        depth += 1 if m.group() == "<d>" else -1
        if depth == 0:
            end = m.start()
            break
    if end is None:
        raise ValueError("save file looks corrupted (unbalanced tags)")

    existing = level_bodies(save_xml[start:end])
    all_bodies = list(new_bodies) + existing  # newest first, like in-game
    rebuilt = "<k>_isArr</k><t />" + "".join(
        f"<k>k_{i}</k><d>{b}</d>" for i, b in enumerate(all_bodies)
    )
    return save_xml[:start] + rebuilt + save_xml[end:], len(existing)


def main():
    ap = argparse.ArgumentParser(description="Import .gmd files into Geometry Dash (no mods).")
    ap.add_argument("gmd", nargs="*", help=".gmd file(s) to import")
    ap.add_argument("--dat", help="path to CCLocalLevels.dat (auto-detected on Windows)")
    args = ap.parse_args()

    if not args.gmd:
        # Started by double-click: ask for the file (you can drag it into this window).
        typed = input("Drag your .gmd file into this window, then press Enter: ").strip()
        args.gmd = [typed.strip('"')] if typed else []
        if not args.gmd:
            sys.exit("No file given.")

    dat = Path(args.dat) if args.dat else default_dat()
    if not dat:
        sys.exit("Couldn't auto-detect your save folder. Pass --dat /path/to/CCLocalLevels.dat")

    new_bodies = []
    for g in args.gmd:
        try:
            text = Path(g).read_text(encoding="utf-8", errors="replace")
            new_bodies.append(prepare_level(text))
        except Exception as e:
            sys.exit(f"{g}: {e}")

    if dat.exists():
        try:
            save_xml = decode_save(dat.read_bytes())
        except Exception as e:
            sys.exit(
                f"Couldn't read {dat} ({e}).\n"
                "On Mac the save is encrypted differently, which this script doesn't support."
            )
        backup = dat.with_name(f"{dat.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(dat, backup)
        print(f"Backup saved: {backup}")
    else:
        print(f"No existing save at {dat}, creating a new one.")
        save_xml = EMPTY_SAVE
        dat.parent.mkdir(parents=True, exist_ok=True)

    new_xml, old_count = add_levels(save_xml, new_bodies)
    dat.write_bytes(encode_save(new_xml))
    print(f"Done: added {len(new_bodies)} level(s) on top of your {old_count} existing level(s).")
    print("Start Geometry Dash and look at the top of My Levels.")


def run():
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(f"\nError: {e.code}")
    except Exception as e:
        print(f"\nUnexpected error: {e}")
    # Launched by drag-and-drop or double-click (no terminal prompt): keep the window open.
    if os.name == "nt" and "PROMPT" not in os.environ:
        input("\nPress Enter to close...")


if __name__ == "__main__":
    run()
