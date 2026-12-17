#!/usr/bin/env python3
"""Sort files into DEST/YYYY/MM-Month/ by capture date.

Preview:  python3 sort_photos.py SOURCE DEST
Copy:     python3 sort_photos.py SOURCE DEST --apply
Move:     python3 sort_photos.py SOURCE DEST --apply --move
"""
import argparse, csv, hashlib, json, re, shutil, subprocess, sys
from collections import Counter
from datetime import datetime
from pathlib import Path

MONTHS = ("January February March April May June July August "
          "September October November December").split()
TAGS = ["DateTimeOriginal", "CreationDate", "CreateDate", "MediaCreateDate"]
# YYYYMMDD or YYYY-MM-DD in names such as IMG_20230714_101500.jpg
NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})([-_.]?)(\d{2})\2(\d{2})(?!\d)")
SKIP = {".DS_Store", "Thumbs.db", "desktop.ini"}


def valid(y, m, d):
    try:
        date = datetime(int(y), int(m), int(d))
    except ValueError:
        return None
    return date if 1980 <= date.year and date <= datetime.now() else None


def metadata_dates(files):
    """Read embedded capture dates with exiftool, in batches."""
    found = {}
    for i in range(0, len(files), 500):
        cmd = ["exiftool", "-json", "-api", "QuickTimeUTC", "-d", "%Y-%m-%d"]
        cmd += [f"-{t}" for t in TAGS] + [str(f) for f in files[i:i + 500]]
        out = subprocess.run(cmd, capture_output=True, text=True, errors="replace").stdout
        for row in json.loads(out or "[]"):
            for tag in TAGS:
                parts = str(row.get(tag, "")).split("-")
                date = valid(*parts) if len(parts) == 3 else None
                if date:
                    found[Path(row["SourceFile"])] = date
                    break
        print(f"  read metadata: {min(i + 500, len(files))}/{len(files)}")
    return found


def date_for(path, meta):
    if path in meta:
        return meta[path], "metadata"
    match = NAME_DATE.search(path.name)
    if match:
        date = valid(match[1], match[3], match[4])
        if date:
            return date, "filename"
    return datetime.fromtimestamp(path.stat().st_mtime), "modified_time"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def transfer(src, folder, move):
    """Copy, verify, never overwrite. Delete the source only if move is set."""
    folder.mkdir(parents=True, exist_ok=True)
    digest = sha256(src)
    target, n = folder / src.name, 1
    while target.exists():
        if sha256(target) == digest:
            if move:
                src.unlink()
            return target, "duplicate"
        target = folder / f"{src.stem}_{n}{src.suffix}"
        n += 1
    temp = target.with_name(target.name + ".part")
    shutil.copy2(src, temp)
    if sha256(temp) != digest:
        temp.unlink()
        raise OSError("checksum mismatch")
    temp.rename(target)
    if move:
        src.unlink()
    return target, "moved" if move else "copied"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--apply", action="store_true", help="actually write files")
    ap.add_argument("--move", action="store_true", help="remove originals after verifying")
    args = ap.parse_args()
    source, dest = args.source.resolve(), args.dest.resolve()

    if not source.is_dir():
        sys.exit(f"Source folder not found: {source}")
    if dest == source or source in dest.parents or dest in source.parents:
        sys.exit("Source and destination must be separate, non-nested folders.")
    if not shutil.which("exiftool"):
        sys.exit("exiftool is missing: sudo apt install libimage-exiftool-perl")

    files = sorted(p for p in source.rglob("*")
                   if p.is_file() and not p.is_symlink() and p.name not in SKIP)
    print(f"Found {len(files)} files, {sum(f.stat().st_size for f in files) / 1e9:.1f} GB")
    meta = metadata_dates(files)

    dest.mkdir(parents=True, exist_ok=True)
    log_path = dest / f"sort_log_{datetime.now():%Y%m%d_%H%M%S}.csv"
    stats = Counter()
    with open(log_path, "w", newline="", encoding="utf-8", errors="replace") as log:
        writer = csv.writer(log)
        writer.writerow(["source", "target", "date_source", "status"])
        for i, src in enumerate(files, 1):
            how, target = "", ""
            try:
                date, how = date_for(src, meta)
                folder = dest / f"{date.year}" / f"{date.month:02d}-{MONTHS[date.month - 1]}"
                if args.apply:
                    target, status = transfer(src, folder, args.move)
                else:
                    target, status = folder / src.name, "preview"
            except Exception as e:
                status = f"ERROR: {e}"
                print(f"  {src}: {e}")
            stats["errors" if status.startswith("ERROR") else status] += 1
            stats[f"dated by {how}"] += 1
            writer.writerow([src, target, how, status])
            log.flush()
            if i % 250 == 0:
                print(f"  processed {i}/{len(files)}")

    print(dict(stats))
    print(f"Log: {log_path}")


if __name__ == "__main__":
    main()
