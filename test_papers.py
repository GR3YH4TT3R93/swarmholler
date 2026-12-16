import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import papers


class PaperTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        self.mirror = root / "mirror"
        self.pdf = self.mirror / "2025/7.pdf"
        self.pdf.parent.mkdir(parents=True)
        self.pdf.write_bytes(b"%PDF-test")
        self.src = self.mirror / ".git/eprint/2026-01-01/live.jsonl"
        self.src.parent.mkdir(parents=True)
        self.enterContext(patch.object(papers, "DB", root / "papers.db"))
        base = dict(
            title="Pairings", creators=["Éva Smith"], id="2025/007", local="2025/7.pdf"
        )
        self.src.write_text(
            "".join(
                json.dumps(r) + "\n"
                for r in [
                    base,
                    dict(base, id="2025/1001", local=None),
                    dict(base, id="2025/008", deleted=True),
                ]
            )
        )

    def test_search(self):
        self.assertEqual(papers.search("smith"), [])
        self.assertEqual(papers.build(self.mirror), (2, 1))
        self.assertEqual(
            papers.search(author="eva", title="pair*", limit=1)[0]["source_id"],
            "iacr:2025/1001",
        )
        self.assertFalse(papers.search(author="pairings"))
        row = papers.search("smith", offset=1)[0]
        self.assertEqual(row, papers.by_id("iacr:2025/007"))
        self.assertEqual(row["local_path"], str(self.pdf.resolve()))
        self.assertIsNone(papers.by_id("iacr:2025/008"))
        self.pdf.unlink()
        self.assertIsNone(papers.search("2025/7")[0]["local_path"])

    def test_escaped_and_mismatched_paths(self):
        self.assertIsNone(papers.local_pdf(self.mirror, "2025/008", "2025/7.pdf"))
        self.pdf.unlink()
        outside = self.mirror.parent / "other.pdf"
        outside.touch()
        self.pdf.symlink_to(outside)
        self.assertEqual(papers.build(self.mirror), (2, 0))

    def test_empty_update_preserves_old_index(self):
        papers.build(self.mirror)
        self.src.write_text("")
        with self.assertRaises(ValueError):
            papers.build(self.mirror)
        self.assertIsNotNone(papers.by_id("2025/007"))
