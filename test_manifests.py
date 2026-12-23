import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import manifests
from manifests import retrieve, verify


@unittest.skipUnless(shutil.which("aria2c"), "aria2c is optional")
class ManifestTest(unittest.TestCase):
    def test_infohash(self):
        info = (
            b"d6:lengthi3e4:name4:demo12:piece lengthi16384e6:pieces20:"
            + hashlib.sha1(b"abc").digest()
            + b"e"
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "demo.torrent"
            p.write_bytes(b"d4:info" + info + b"e")
            verify(p, hashlib.sha1(info).hexdigest())
            with self.assertRaises(ValueError):
                verify(p, "0" * 40)


class RetrieveFilenameTest(unittest.TestCase):
    def test_accepts_timestamped_aacid_release_names(self):
        name = "annas_archive_data__aacid__zlib3_files__20230808T051503Z--20230808T051504Z.torrent"
        btih = "a" * 40
        seen_urls = []

        def fake_run(cmd, check=False):
            out = Path(cmd[cmd.index("-o") + 1])
            seen_urls.append(cmd[-1])
            out.write_bytes(b"dummy-torrent")

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(manifests.subprocess, "run", side_effect=fake_run),
            patch.object(manifests, "verify"),
        ):
            got = retrieve(btih, Path(d), name, peers=False)
            self.assertEqual(got, Path(d) / (btih + ".torrent"))
            self.assertTrue(got.is_file())
            self.assertTrue(
                seen_urls[0].endswith("/managed_by_aa/annas_archive_data__aacid/" + name)
            )
            with self.assertRaises(ValueError):
                retrieve("b" * 40, Path(d), "../bad.torrent", peers=False)
