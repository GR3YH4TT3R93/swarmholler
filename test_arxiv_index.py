import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import arxiv_index


class IndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "mock.db"
        self.enterContext(patch.object(arxiv_index, "DB", path))
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            create table papers(id text,title text,author text,year int);
            insert into papers values('math/0211159','The entropy formula','Grisha Perelman',2002);
            insert into papers values('1706.03762','Attention Is All You Need','Ashish Vaswani',2017);
            create virtual table terms using fts5(title,author,content='papers',detail=column,columnsize=0);
            insert into terms(terms) values('rebuild');
            """)

    def test_fields(self):
        hits = arxiv_index.search(title="attent*", author="vaswani")
        self.assertEqual(hits[0]["source_id"], "arxiv:1706.03762")
        self.assertFalse(arxiv_index.search(title="vaswani"))
        self.assertFalse(arxiv_index.search("---"))
        self.assertFalse(arxiv_index.search("attention", offset=1))

    def test_ids(self):
        row = arxiv_index.search("arXiv:math/0211159v1")[0]
        self.assertEqual(row["year"], 2002)
        self.assertEqual(
            arxiv_index.search("https://arxiv.org/pdf/1706.03762.pdf")[0]["title"],
            "Attention Is All You Need",
        )
