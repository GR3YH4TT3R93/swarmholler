import gzip
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aa_dois


class Membership(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "sample.dat.gz"
        self.enterContext(patch.object(aa_dois, "DB", self.root / "sample.db"))

    def test_escaped(self):
        self.assertIsNone(aa_dois.contains("10.1016/demo"))
        self.assertFalse(aa_dois.status()["available"])
        with gzip.open(self.source, "wb") as f:
            f.write(
                b'"doi"\n"\\0\\010.1016/DEMO"\n"10.0001/part\\,two"\n"10.1111/x\\\\y"\n"10.1000/q\\"x"\n"invalid"\n'
            )
            for i in range(10000):
                f.write(f'"10.1234/{i}"\n'.encode())
        stats = aa_dois.build(self.source)
        self.assertEqual(stats["rows"], 10005)
        self.assertEqual(stats["escaped"], 4)
        self.assertEqual(stats["indexed"], 10004)
        for doi in (
            "10.1016/demo",
            "https://doi.org/10.1016/demo",
            "doi:10.0001/part,two",
            "10.1111/x\\y",
            '10.1000/q"x',
            "10.1234/9999",
            "10.1234/0",
        ):
            self.assertTrue(aa_dois.contains(doi), doi)
        for doi in ("10.1016/demo2", "10.1234/10000", "10.1016/dem", "invalid"):
            self.assertFalse(aa_dois.contains(doi), doi)
        with self.assertRaises(FileExistsError):
            aa_dois.build(self.source)

    def test_failed_build(self):
        with gzip.open(self.source, "wb") as f:
            f.write(b'"wrong"\n')
        with self.assertRaises(ValueError):
            aa_dois.build(self.source)
        self.assertFalse(aa_dois.status()["available"])
