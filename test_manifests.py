import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path

from manifests import verify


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
