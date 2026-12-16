import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import scimag


class SciMag(unittest.TestCase):
    def test_lookup(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(scimag, "INDEX", Path(tmp) / "db"),
        ):
            self.assertFalse(scimag.status()["ready"])
            self.assertEqual(scimag.lookup("10.1234/foo"), [])
            scimag.INDEX.mkdir()
            data = io.StringIO()
            writer = csv.writer(data, delimiter="\t")
            writer.writerow(["ID", "DOI"] + [""] * 14 + ["MD5"])
            digest = "0123456789abcdef" * 2
            writer.writerow(
                [44768452, "10.1234/Foo", "line\nbreak\ttab"] + [""] * 13 + [digest]
            )
            writer.writerow([44768453, "10.1234/foo"] + [""] * 15)
            writer.writerow([44768454, ""] + [""] * 15)
            data.seek(0)
            scimag._index(data, scimag.INDEX)
            self.assertEqual(
                scimag.status(), dict(ready=True, count=2, missing_doi=1, missing_md5=1)
            )
            rows = scimag.lookup("https://doi.org/10.1234/foo")
            self.assertEqual(
                rows[0],
                dict(
                    scimag_id=44768452,
                    md5=digest,
                    name="sm_44700000-44799999.torrent",
                    zip_name="libgen.scimag44768000-44768999.zip",
                ),
            )
            self.assertEqual(rows[1]["md5"], "")
            self.assertEqual(scimag.lookup(" DOI: 10.1234/FOO  "), rows)
            self.assertFalse(scimag.lookup("10.1234/not-present"))
