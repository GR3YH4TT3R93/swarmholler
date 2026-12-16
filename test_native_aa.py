import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import native_aa as aa


class NativeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(aa, "DB", self.root / "test.db"))
        self.sample = {
            "_id": "md5:" + "c" * 32,
            "_source": {
                "file_unified_data": {
                    "title_best": "Algebra",
                    "author_best": "Noether",
                    "identifiers_unified": {"doi": ["10.1234/Test", "10.1234/alt"]},
                },
                "additional_SLOW_DATA_IMPORTS_FOR_DUMPS": {
                    "torrent_paths": [
                        {
                            "torrent_path": "foo.torrent",
                            "file_level1": "a.zip",
                            "file_level2": "b.pdf",
                            "byte_offset": 42,
                        }
                    ]
                },
            },
        }

    def shard(self, text):
        path = self.root / "data.gz"
        path.write_bytes(gzip.compress(text.encode()))
        return path

    def test_lookup(self):
        p = self.shard(json.dumps(self.sample) + "\n")
        self.assertEqual(aa.add(p), 1)
        self.assertEqual(aa.add(p), 0)
        hit = aa.search(title="alg*", author="Noether")[0]
        self.assertEqual(hit["md5"], "c" * 32)
        self.assertEqual(hit["torrent_paths"][0]["byte_offset"], 42)
        for term in (
            "https://doi.org/10.1234/TEST",
            "10.1234/ALT",
            "c" * 32,
            self.sample["_id"],
        ):
            self.assertEqual(aa.search(term), [hit])
        self.sample["_id"] = "doi:10.5666/abc"
        self.assertEqual(aa.add(self.shard(json.dumps([self.sample]))), 1)
        self.assertEqual(aa.search("10.5666/abc")[0]["md5"], "")
        self.assertEqual(len(aa.search("Algebra", offset=1)), 1)

    def test_rollback(self):
        bad = self.shard(json.dumps(self.sample) + "\n{")
        with self.assertRaises(ValueError):
            aa.add(bad)
        self.assertFalse(aa.DB.exists())
        aa.add(self.shard(json.dumps(self.sample)))
        self.sample["_id"] = "md5:" + "a" * 32
        with self.assertRaises(ValueError):
            aa.add(self.shard(json.dumps(self.sample) + "\n{"))
        self.assertEqual(len(aa.search("Algebra")), 1)

    def test_hash_bound_links(self):
        src = self.sample["_source"]
        del src["additional_SLOW_DATA_IMPORTS_FOR_DUMPS"]
        src["file_unified_data"]["classifications_unified"] = {
            "torrent": ["a/demo.torrent", "a/other.torrent"]
        }
        src["source_records"] = [
            {
                "source_type": "lgli_file",
                "source_record": {"md5": "c" * 32, "scimag_id": 2430694},
            },
            {
                "source_type": "lgli_file",
                "source_record": {"md5": "b" * 32, "scimag_id": 123},
            },
            {
                "source_type": "aac_zlib3_book",
                "source_record": {
                    "md5": "c" * 32,
                    "file_data_folder": "demo",
                    "file_aacid": "chosen",
                },
            },
            {
                "source_type": "aac_zlib3_book",
                "source_record": {
                    "md5_reported": "c" * 32,
                    "file_data_folder": "other",
                    "file_aacid": "not-verified",
                },
            },
        ]
        aa.add(self.shard(json.dumps(self.sample)))
        row = aa.search("c" * 32)[0]
        self.assertEqual(row["scimag_id"], 2430694)
        self.assertEqual(
            [t["file_level1"] for t in row["torrent_paths"]], ["chosen", ""]
        )

    def test_independent_shards(self):
        for idx in range(2):
            f = self.root / f"aarecords_journals__{idx}.json.gz"
            self.sample["_id"] = "md5:" + str(idx) * 32
            f.write_bytes(gzip.compress(json.dumps(self.sample).encode() + b"\n"))
            self.assertEqual(aa.import_shard(f), 1)
        self.assertEqual(len(aa.search("Algebra")), 2)
        self.assertEqual(aa.search("Algebra", offset=1, limit=1)[0]["md5"], "1" * 32)
        self.assertEqual(len(aa.search("10.1234/alt")), 2)
        self.assertEqual(len(aa.search("0" * 32)), 1)
        f = self.root / "aarecords_journals__2.json.gz"
        f.write_bytes(b"broken")
        with self.assertRaises((ValueError, OSError, EOFError)):
            aa.import_shard(f)
        self.assertEqual(len(list(aa.databases())), 2)

    def test_nested_source_files_require_hash_agreement(self):
        digest = "e" * 32
        src = {
            "source_records": [
                {
                    "source_type": "ia_record",
                    "source_record": {
                        "requested_key": "md5",
                        "requested_value": digest,
                        "aa_ia_file": {
                            "data_folder": "collection/ia",
                            "aacid": "ia-file",
                        },
                    },
                },
                {
                    "source_type": "aac_upload",
                    "source_record": {
                        "md5": digest,
                        "files": [
                            {
                                "aacid": "correct",
                                "data_folder": "upload",
                                "metadata": {"md5": digest},
                            },
                            {
                                "aacid": "different",
                                "data_folder": "upload",
                                "metadata": {"md5": "f" * 32},
                            },
                        ],
                    },
                },
                {
                    "source_type": "aac_hathi",
                    "source_record": {
                        "requested_key": "md5_reported",
                        "requested_value": digest,
                        "aac_file": {"aacid": "skip", "data_folder": "hathi"},
                    },
                },
            ]
        }
        _, files = aa.source_links(src, bytes.fromhex(digest))
        self.assertEqual(
            files, {"ia.torrent": {"ia-file"}, "upload.torrent": {"correct"}}
        )
