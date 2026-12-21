"""Explicit, user-initiated downloads for the loopback interface."""

import re
import subprocess
import threading
from pathlib import Path

import open_papers
import retrieval
import scimag_fetch
from federation import sources
from manifests import infohash
from releases import cached_manifest

DOWNLOADS = Path(__file__).resolve().parent / "downloads"
CAPACITY = threading.BoundedSemaphore(2)


def mapped(args, search):
    digest = args["md5"]
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{32}", digest):
        raise ValueError("Invalid catalog MD5")
    choices = [
        r for r in sources(search, digest) if str(r["source_id"]) == str(args["id"])
    ]
    if len(choices) != 1:
        raise ValueError("No unique local mapping for this edition")
    return choices[0]


def manifest(args, search):
    """Return (filename, bytes) of the verified .torrent holding one edition."""
    hit = mapped(args, search)
    data = cached_manifest(hit).read_bytes()
    if infohash(data) != hit["btih"]:
        raise ValueError("Torrent infohash mismatch")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(hit["name"]).name).strip("._")
    if not name.endswith(".torrent"):
        name = (name or hit["btih"]) + ".torrent"
    return name, data


def save(args, search):
    mode = args.get("mode")
    if not CAPACITY.acquire(blocking=False):
        return {"error": "Two transfers are already running."}
    try:
        if mode == "open":
            path = open_papers.download(args["doi"], DOWNLOADS)
        elif mode == "scimag":
            from scimag import lookup

            hits = lookup(args["doi"])
            if len(hits) != 1 or hits[0]["md5"] != args["md5"]:
                raise ValueError("No unique file matching this edition")
            path = scimag_fetch.download(args["doi"], DOWNLOADS)
        elif mode == "file":
            hit = mapped(args, search)
            path = retrieval.download(cached_manifest(hit), hit, DOWNLOADS)
        else:
            raise ValueError("Unknown retrieval method")
        return {"path": str(path)}
    except subprocess.TimeoutExpired:
        return {"error": "Transfer timed out. Try again later."}
    except subprocess.SubprocessError:
        return {"error": "Transfer failed. Check aria2c and peer availability."}
    except (ValueError, FileExistsError, OSError) as exc:
        return {"error": str(exc)}
    finally:
        CAPACITY.release()
