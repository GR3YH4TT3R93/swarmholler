import gzip
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import libgen


class TestLibgen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(libgen, "DB", self.root / "libgen.db"))
        for table in ("updated", "fiction"):
            with gzip.open(
                self.root / f"allthethings.libgenrs_{table}.00000.dat.gz", "wt"
            ) as stream:
                stream.write("ID,Title,Author,Year,Language,Extension,MD5\n")
                stream.write(
                    '7,"Café, winter",Alice,1950,French,PDF,' + "A" * 32 + "\n"
                )

    def test_import(self):
        libgen.build(self.root)
        rows = libgen.search(title="cafe", author="ali*")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["source_id"], "libgenrs:nonfiction:7")
        self.assertEqual(rows, libgen.search("A" * 32))
        self.assertEqual(rows[1:], libgen.search("cafe", offset=1, limit=1))
        self.assertEqual(rows[:1], libgen.search("libgenrs:fiction:7"))
        self.assertFalse(libgen.search("md5:" + "A" * 32, title="missing"))
        with self.assertRaises(FileExistsError):
            libgen.build(self.root)

    def test_no_partial_db(self):
        (self.root / "allthethings.libgenrs_updated.00000.dat.gz").unlink()
        with self.assertRaises(FileNotFoundError):
            libgen.build(self.root)
        self.assertFalse(libgen.DB.exists())
