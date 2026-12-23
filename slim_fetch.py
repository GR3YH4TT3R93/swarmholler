"""Fetch only the Parquet column chunks the starter catalog reads.

build.py and map_torrents.py use 8 of the 22 columns in the pinned Z-Library
snapshot. Those chunks are about 18% of its 4.39 GB. This module downloads the
footer and those chunks with HTTP range requests and writes them at their
original offsets in a sparse file of the original length. DuckDB reads that file
like the original. The skipped columns stay as holes, which take no disk space
on filesystems with sparse file support.

Every byte the importers read is pinned. The footer has its own SHA-256 and is
checked before it is parsed. A second SHA-256 covers the file length and the
selected chunks in offset order, with offsets taken from that verified footer.
A full original file satisfies the same pins, so both kinds of input verify the
same way. `python3 slim_fetch.py pin` derives the pins from a full streamed
download and checks that download against the published whole-file SHA-256.
"""

import hashlib
import http.client
import json
import os
import struct
import sys
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import pairwise
from pathlib import Path

# Keep in step with the columns build.py and map_torrents.py select.
COLUMNS = (
    "zlibrary_id",
    "title",
    "author",
    "year",
    "language",
    "extension",
    "md5",
    "pilimi_torrent",
)
# Merge ranges separated by less than this, so small skipped columns
# cost a few bytes instead of another round trip.
GAP = 16 * 1024
SOURCE = Path(__file__).resolve().parent / "source.json"
BASE = "https://huggingface.co/datasets/P1ayer-1/annas-archive-index/resolve/"


def url(meta, f):
    return f"{BASE}{meta['sha']}/{f['rfilename']}"


def chunk_ranges(path):
    """Byte ranges of the selected column chunks, from a local footer."""
    import duckdb

    with closing(duckdb.connect()) as con:
        rows = con.execute(
            """select coalesce(dictionary_page_offset, data_page_offset), total_compressed_size,
            column_index_offset, offset_index_offset, bloom_filter_offset
            from parquet_metadata(?) where path_in_schema in ?""",
            [str(path), list(COLUMNS)],
        ).fetchall()
    if len(rows) % len(COLUMNS) or not rows:
        raise ValueError(f"Unexpected Parquet layout in {path}")
    if any(r[2] is not None or r[3] is not None or r[4] is not None for r in rows):
        # Page indexes and bloom filters live outside the chunks. Pin them first.
        raise ValueError(f"Parquet side structures are not pinned in {path}")
    spans = sorted((start, start + size) for start, size, *_ in rows)
    if any(a[1] > b[0] for a, b in pairwise(spans)) or spans[0][0] < 4:
        raise ValueError(f"Overlapping column chunks in {path}")
    return spans


def footer_start(size, tail):
    if len(tail) != 8 or tail[4:] != b"PAR1":
        raise ValueError("Not a Parquet file")
    start = size - 8 - int.from_bytes(tail[:4], "little")
    if start < 4:
        raise ValueError("Bad Parquet footer length")
    return start


def columns_digest(size, spans, read):
    digest = hashlib.sha256(size.to_bytes(8, "big"))
    for start, end in spans:
        digest.update(read(start, end))
    return digest.hexdigest()


def local_pin(path):
    """Pins for a full local copy, for tests and for files already on disk."""
    with path.open("rb") as stream:
        size = stream.seek(0, 2)

        def read(start, end):
            stream.seek(start)
            return stream.read(end - start)

        start = footer_start(size, read(size - 8, size))
        return {
            "footer_sha256": hashlib.sha256(read(start, size)).hexdigest(),
            "columns_sha256": columns_digest(size, chunk_ranges(path), read),
            "columns": list(COLUMNS),
        }


def verify(path, pin):
    """Check a full or sparse local file against its footer and column pins."""
    with path.open("rb") as stream:
        size = stream.seek(0, 2)

        def read(start, end):
            stream.seek(start)
            data = stream.read(end - start)
            if len(data) != end - start:
                raise ValueError(f"Short read in {path}")
            return data

        start = footer_start(size, read(size - 8, size))
        if hashlib.sha256(read(start, size)).hexdigest() != pin["footer_sha256"]:
            raise ValueError(f"Footer hash mismatch for {path}")
        # Parse only after the footer bytes are known.
        spans = chunk_ranges(path)
        if columns_digest(size, spans, read) != pin["columns_sha256"]:
            raise ValueError(f"Column hash mismatch for {path}")
    return spans


class Remote:
    """Range reads over one persistent HTTPS connection per thread."""

    def __init__(self, source):
        self.source = source
        self.local = threading.local()
        self.target, self.size = self.resolve()

    def resolve(self):
        # The Hub redirects to a signed CDN URL. Follow it once and reuse it.
        link = self.source
        for _ in range(5):
            parts = urllib.parse.urlsplit(link)
            if parts.scheme != "https":
                raise ValueError("Refusing a non-HTTPS redirect")
            con = http.client.HTTPSConnection(parts.netloc, timeout=60)
            path = parts.path + ("?" + parts.query if parts.query else "")
            con.request("HEAD", path)
            response = con.getresponse()
            response.read()
            con.close()
            if response.status in (301, 302, 303, 307, 308):
                link = urllib.parse.urljoin(link, response.getheader("Location"))
                continue
            if response.status != 200:
                raise OSError(f"HTTP {response.status} for {self.source}")
            return parts, int(response.getheader("Content-Length"))
        raise OSError("Too many redirects")

    def get(self, start, end):
        for attempt in range(4):
            con = getattr(self.local, "con", None)
            if con is None:
                con = self.local.con = http.client.HTTPSConnection(
                    self.target.netloc, timeout=60
                )
            try:
                con.request(
                    "GET",
                    self.target.path + "?" + self.target.query,
                    headers={"Range": f"bytes={start}-{end - 1}"},
                )
                response = con.getresponse()
                data = response.read()
                if response.status == 206 and len(data) == end - start:
                    return data
                if response.status == 403:
                    # Signed CDN links expire. Sign again and retry.
                    self.target, _ = self.resolve()
                error = OSError(f"HTTP {response.status} for bytes {start}-{end}")
            except (OSError, http.client.HTTPException) as exc:
                error = exc
            con.close()
            self.local.con = None
        raise error


def coalesce(spans, gap=GAP):
    merged = [list(spans[0])]
    for start, end in spans[1:]:
        if start - merged[-1][1] < gap:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    return [tuple(s) for s in merged]


def punch_holes(fd, size, spans):
    """Free the skipped ranges on macOS. Linux leaves them unallocated already.

    APFS allocates space around small scattered writes, which would otherwise
    double the size on disk.
    """
    if sys.platform != "darwin":
        return
    import fcntl

    block = os.fstat(fd).st_blksize
    pos = 0
    for start, end in [*spans, (size, size)]:
        first, last = -(-pos // block) * block, start // block * block
        if last > first:
            hole = struct.pack("=IIqq", 0, 0, first, last - first)
            try:
                fcntl.fcntl(fd, 99, hole)  # F_PUNCHHOLE
            except OSError:
                return  # Not APFS. The file is still correct, only larger.
        pos = end


def fetch(meta, f, path, workers=16):
    """Write a verified sparse copy of one Parquet file to path."""
    pin = f["slim"]
    remote = Remote(url(meta, f))
    size = remote.size
    tail = remote.get(size - 8, size)
    start = footer_start(size, tail)
    footer = remote.get(start, size)
    if hashlib.sha256(footer).hexdigest() != pin["footer_sha256"]:
        raise ValueError(f"Footer hash mismatch for {f['rfilename']}")
    part = path.with_suffix(".part")
    with part.open("w+b") as out:
        out.truncate(size)
        os.pwrite(out.fileno(), footer, start)
        out.flush()
        spans = chunk_ranges(part)
        fetched = 0

        def one(span):
            os.pwrite(out.fileno(), remote.get(*span), span[0])
            return span[1] - span[0]

        with ThreadPoolExecutor(workers) as pool:
            for n in pool.map(one, coalesce(spans)):
                fetched += n
        os.fsync(out.fileno())
        punch_holes(out.fileno(), size, [*coalesce(spans), (start, size)])
    verify(part, pin)
    part.rename(path)
    return fetched + len(footer) + 8


def pin(meta, f):
    """Derive pins from one streamed full download. Nothing is written to disk."""
    remote = Remote(url(meta, f))
    size = remote.size
    start = footer_start(size, remote.get(size - 8, size))
    footer = remote.get(start, size)
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".parquet") as probe:
        probe.truncate(size)
        os.pwrite(probe.fileno(), footer, start)
        probe.flush()
        spans = chunk_ranges(Path(probe.name))
    whole = hashlib.sha256()
    columns = hashlib.sha256(size.to_bytes(8, "big"))
    queue = iter(spans)
    span = next(queue, None)
    pos = 0
    con = http.client.HTTPSConnection(remote.target.netloc, timeout=120)
    con.request("GET", remote.target.path + "?" + remote.target.query)
    response = con.getresponse()
    if response.status != 200:
        raise OSError(f"HTTP {response.status}")
    while block := response.read(4 * 1024 * 1024):
        whole.update(block)
        end = pos + len(block)
        while span and span[0] < end:
            columns.update(block[max(span[0], pos) - pos : min(span[1], end) - pos])
            if span[1] > end:
                break
            span = next(queue, None)
        pos = end
    con.close()
    if pos != size or whole.hexdigest() != f["lfs"]["sha256"]:
        raise ValueError(f"Whole-file hash mismatch for {f['rfilename']}")
    if span is not None:
        raise ValueError("Stream ended before the last column chunk")
    return {
        "footer_sha256": hashlib.sha256(footer).hexdigest(),
        "columns_sha256": columns.hexdigest(),
        "columns": list(COLUMNS),
    }


if __name__ == "__main__":
    if sys.argv[1:] != ["pin"]:
        sys.exit(
            "usage: slim_fetch.py pin   (maintainers: refresh pins in source.json)"
        )
    meta = json.loads(SOURCE.read_text())
    for f in meta["siblings"]:
        if f.get("slim", {}).get("columns") == list(COLUMNS):
            continue
        f["slim"] = pin(meta, f)
        print("pinned", f["rfilename"], flush=True)
        SOURCE.write_text(json.dumps(meta, indent=2) + "\n")
