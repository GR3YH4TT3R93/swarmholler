"""Opt-in metadata-only BitTorrent client. No book payloads."""

import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path


def _end(data, i):
    """Return the offset just past the bencoded value starting at i."""
    kind = data[i : i + 1]
    if kind == b"i":
        return data.index(b"e", i) + 1
    if kind in (b"l", b"d"):
        i += 1
        while data[i : i + 1] != b"e":
            if i >= len(data):
                raise ValueError("Truncated torrent")
            i = _end(data, i)
        return i + 1
    colon = data.index(b":", i)
    length = int(data[i:colon])
    if length < 0 or colon + 1 + length > len(data):
        raise ValueError("Truncated torrent")
    return colon + 1 + length


def infohash(data):
    """SHA-1 of the raw info dictionary, without aria2c."""
    if data[:1] != b"d":
        raise ValueError("Not a torrent")
    i = 1
    while data[i : i + 1] != b"e":
        key_end = _end(data, i)
        key = data[data.index(b":", i) + 1 : key_end]
        value_end = _end(data, key_end)
        if key == b"info" and data[key_end : key_end + 1] == b"d":
            return hashlib.sha1(data[key_end:value_end]).hexdigest()
        i = value_end
    raise ValueError("Torrent has no info dictionary")


def verify(path, btih):
    output = subprocess.check_output(
        ["aria2c", "--no-conf", "--show-files=true", str(path.resolve())],
        env={**os.environ, "LC_ALL": "C"},
        timeout=45,
    )
    hashes = re.findall(rb"^Info Hash: ([0-9a-fA-F]{40})$", output, re.M)
    if [h.decode().lower() for h in hashes] != [btih]:
        raise ValueError("Torrent infohash mismatch")

    return output


def retrieve(btih, folder, name, peers=False):
    if not re.fullmatch("[a-f0-9]{40}", btih):
        raise ValueError("Invalid infohash")
    folder.mkdir(exist_ok=True)
    result = folder / (btih + ".torrent")
    if result.exists():
        return result
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        if not peers:
            if re.fullmatch(r"pilimi-zlib2?-[0-9]+-[0-9]+[.]torrent", name):
                group = "zlib"
            elif re.fullmatch(
                r"annas_archive_data__aacid__[a-z0-9_TZ-]+[.]torrent", name
            ):
                group = "annas_archive_data__aacid"
            else:
                raise ValueError("Unknown archive filename")
            url = (
                "https://web.archive.org/web/20261210000000id_/https://annas-archive.gl/dyn/small_file/torrents/managed_by_aa/"
                + group
                + "/"
                + name
            )
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--proto",
                    "=https",
                    "--max-time",
                    "90",
                    "--max-filesize",
                    "134217728",
                    "-o",
                    str(Path(temp) / name),
                    url,
                ],
                check=True,
            )
        else:
            subprocess.run(
                [
                    "aria2c",
                    "--no-conf",
                    "--bt-metadata-only=true",
                    "--bt-save-metadata=true",
                    "--enable-dht=true",
                    "--seed-time=0",
                    "--summary-interval=0",
                    "--console-log-level=warn",
                    "--dir=" + temp,
                    "magnet:?xt=urn:btih:" + btih,
                ],
                check=True,
                timeout=90,
            )
        matches = list(Path(temp).glob("*.torrent"))
        if len(matches) != 1:
            raise ValueError("No unique manifest received")
        verify(matches[0], btih)
        matches[0].replace(result)
    return result
