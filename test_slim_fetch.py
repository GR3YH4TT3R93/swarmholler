import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

try:
    import duckdb
except ImportError:
    duckdb = None

import slim_fetch

QUERY = "select zlibrary_id,title,author,year,language,extension,md5,pilimi_torrent from read_parquet(?) order by zlibrary_id"


class LocalRemote:
    """Serves range reads from a local file in place of the Hub."""

    requests: ClassVar[list] = []

    def __init__(self, source):
        self.data = Path(source).read_bytes()
        self.size = len(self.data)

    def get(self, start, end):
        LocalRemote.requests.append((start, end))
        return self.data[start:end]


@unittest.skipUnless(duckdb, "Install DuckDB for the Parquet tests")
class SlimFetch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.full = self.dir / "full.parquet"
        # A wide unused column in many row groups, like the real descriptions.
        duckdb.sql(f"""copy (select i::bigint as zlibrary_id, 'title ' || i as title, 'author ' || (i % 97) as author,
            (1900 + i % 120)::varchar as "year", 'en' as "language", 'epub' as extension, md5(i::varchar) as md5,
            case when i % 3 = 0 then 'pilimi-zlib-' || (i // 1000) || '.torrent' end as pilimi_torrent,
            repeat(md5(i::varchar), 40) as description
            from range(200000) t(i)) to '{self.full}' (format parquet, row_group_size 20000, compression snappy, write_bloom_filter false)""")
        self.pin = slim_fetch.local_pin(self.full)
        self.meta = {"sha": "x"}
        self.entry = {"rfilename": "full.parquet", "slim": self.pin}
        self.enterContext(patch.object(slim_fetch, "Remote", LocalRemote))
        self.enterContext(
            patch.object(slim_fetch, "url", lambda meta, f: str(self.full))
        )
        LocalRemote.requests = []

    def rows(self, path):
        return duckdb.execute(QUERY, [str(path)]).fetchall()

    def test_sparse_copy_matches_original(self):
        slim = self.dir / "slim.parquet"
        fetched = slim_fetch.fetch(self.meta, self.entry, slim, workers=4)
        self.assertEqual(self.rows(slim), self.rows(self.full))
        self.assertLess(fetched, self.full.stat().st_size / 3)
        self.assertEqual(slim.stat().st_size, self.full.stat().st_size)
        self.assertLess(
            slim.stat().st_blocks * 512, self.full.stat().st_blocks * 512 / 2
        )
        self.assertTrue(LocalRemote.requests)
        self.assertFalse(slim.with_suffix(".part").exists())

    def test_full_copy_passes_the_same_pins(self):
        slim_fetch.verify(self.full, self.pin)

    def test_tampered_bytes_are_rejected(self):
        spans = slim_fetch.chunk_ranges(self.full)
        data = bytearray(self.full.read_bytes())
        data[spans[3][0] + 10] ^= 1
        bad = self.dir / "bad.parquet"
        bad.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Column hash"):
            slim_fetch.verify(bad, self.pin)
        data = bytearray(self.full.read_bytes())
        data[-20] ^= 1
        bad.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Footer hash"):
            slim_fetch.verify(bad, self.pin)

    def test_wrong_footer_pin_stops_before_any_chunk(self):
        entry = dict(self.entry, slim=dict(self.pin, footer_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "Footer hash"):
            slim_fetch.fetch(self.meta, entry, self.dir / "x.parquet")
        self.assertEqual(len(LocalRemote.requests), 2)

    def test_coalesce(self):
        self.assertEqual(
            slim_fetch.coalesce([(0, 10), (12, 20), (100, 120)], gap=5),
            [(0, 20), (100, 120)],
        )


if __name__ == "__main__":
    unittest.main()
