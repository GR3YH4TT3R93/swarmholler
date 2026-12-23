import concurrent.futures
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import slim_fetch

meta = json.loads(Path("source.json").read_text())
files = [f for f in meta["siblings"] if f["rfilename"].endswith(".parquet")]
# By default fetch only the pinned column chunks the importers read.
# --full keeps every column, for example to explore descriptions.
FULL = "--full" in sys.argv


def fetch(f):
    name = f["rfilename"]
    path = Path(name)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".part")
    slim = "slim" in f and not FULL
    if not path.exists() and slim:
        if shutil.disk_usage(".").free < 2 * 1024**3:
            raise RuntimeError("Low disk space")
        # Three files run at once, so keep total connections near 16.
        slim_fetch.fetch(meta, f, path, workers=6)
        st = path.stat()
        if st.st_blocks * 512 > 0.9 * st.st_size:
            print(
                "warning: this filesystem stored skipped columns as zeros;"
                " slim fetch saved bandwidth but not disk space",
                file=sys.stderr,
            )
    elif not path.exists():
        if shutil.disk_usage(".").free < 6 * 1024**3:
            raise RuntimeError("Low disk space")
        url = f"https://huggingface.co/datasets/P1ayer-1/annas-archive-index/resolve/{meta['sha']}/{name}"
        subprocess.run(
            ["curl", "-fsSL", "--retry", "3", "--max-time", "420", "-o", tmp, url],
            check=True,
        )
    target = path if path.exists() else tmp
    if "slim" in f and not FULL:
        # Holds for slim and full copies: it covers every byte the importers read.
        slim_fetch.verify(target, f["slim"])
    else:
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != f["lfs"]["sha256"]:
                raise ValueError(
                    f"{name} is not a complete copy. Move it aside to fetch it again."
                )
    if not path.exists():
        tmp.rename(path)
    print("verified", name, flush=True)


if __name__ == "__main__":
    pg = Path("gutenberg.csv.gz")
    if not pg.exists():
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                "-o",
                "gutenberg.part",
                "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz",
            ],
            check=True,
        )
        Path("gutenberg.part").rename(pg)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, files))
