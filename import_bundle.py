"""Import the July 2025 annas-torrents archive, intersecting by v1 infohash.

Uses the libtorrent Python bindings as an offline parser. No peer session.
"""

import argparse
import hashlib
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

import archive_map
from mirror_manifests import CACHE, INVENTORY, RESERVE, releases

SHA256 = "6b5157cab0e842e8beb820425567395b0d0701469fea52741164959c5bef505c"
NAME_HASH = re.compile(r"(?<![a-f0-9])([0-9a-f]{32})(?![a-f0-9])", re.I)
EXT = re.compile(r"[.]([a-z0-9]{1,12})$", re.I)


def mapped_files(torrent, release):
    files = torrent.files()
    for i in range(torrent.num_files()):
        name = files.file_name(i)
        hits = NAME_HASH.findall(name)
        if len(hits) == 1:
            ext = EXT.search(name)
            yield (
                bytes.fromhex(hits[0]),
                release,
                i + 1,
                files.file_size(i),
                ext[1].lower() if ext else "",
            )


def publish(data, h):
    target = CACHE / (h + ".torrent")
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=CACHE) as tmp:
            tmp.write(data)
            tmp.flush()
            try:
                os.link(tmp.name, target)
            except FileExistsError:
                pass
    return target


def stream(source, db, records, parser):
    done = {r[0] for r in db.execute("select btih from releases")}
    checked = added = paths = outside = failed = 0
    flush = time.monotonic()
    with tarfile.open(fileobj=source, mode="r|xz", bufsize=1024 * 1024) as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith(".torrent"):
                continue
            if member.size > 128 * 1024**2:
                raise ValueError("Oversize torrent")
            if checked % 100 == 0 and shutil.disk_usage(CACHE).free < RESERVE:
                raise OSError("Low disk space")
            # Member paths never reach the filesystem. Cache names are hashes.
            with tar.extractfile(member) as inp:
                data = inp.read()
            checked += 1
            try:
                torrent = parser(data)
                h = str(torrent.info_hashes().v1)
            except (RuntimeError, ValueError, OverflowError) as e:
                print("Invalid torrent", member.name, repr(e), flush=True)
                failed += 1
                continue
            row = records.get(h)
            if not row:
                outside += 1
                continue
            target = publish(data, h)
            if h in done:
                continue
            if target.stat().st_size != len(data) or target.read_bytes() != data:
                torrent = parser(target.read_bytes())
                if str(torrent.info_hashes().v1) != h:
                    raise ValueError("Invalid cache entry " + h)
            cursor = db.execute(
                "insert or ignore into releases(btih,name,group_name,url) values(?,?,?,?)",
                (h, row["display_name"], row["group_name"], row["url"]),
            )
            if cursor.rowcount:
                paths += db.executemany(
                    "insert into files values(?,?,?,?,?)",
                    mapped_files(torrent, cursor.lastrowid),
                ).rowcount
                added += 1
            done.add(h)
            if time.monotonic() - flush >= 3 or checked % 500 == 0:
                db.commit()
                print(
                    "Read",
                    checked,
                    "added",
                    added,
                    "MD5 paths",
                    paths,
                    "outside inventory",
                    outside,
                    "errors",
                    failed,
                    flush=True,
                )
                flush = time.monotonic()
    db.commit()
    return dict(
        checked=checked, added=added, paths=paths, outside=outside, errors=failed
    )


def run(path):
    import libtorrent as lt

    records = releases(INVENTORY)
    CACHE.mkdir(exist_ok=True)
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != SHA256:
            raise ValueError("Archive checksum does not match the July 2025 release")
        print("Bundle SHA-256 verified", flush=True)
        src.seek(0)
        archive_map.build(INVENTORY, [])
        with closing(sqlite3.connect(archive_map.DB, timeout=60)) as db:
            db.execute("pragma journal_mode=wal")
            db.execute("pragma synchronous=normal")
            db.execute("pragma cache_size=-393216")
            return stream(src, db, records, lt.torrent_info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    print(run(parser.parse_args().bundle))
