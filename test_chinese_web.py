import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chinese_web

try:
    import duckdb
except ImportError:
    duckdb = None


class Segment(unittest.TestCase):
    def test_mixed_text(self):
        self.assertEqual(chinese_web.segment("DeepSeek网页"), "DeepSeek 网 页")
        self.assertEqual(
            chinese_web.expression("学习 math*", title="数学"),
            '"学 习" AND "math"* AND title:"数 学"',
        )
        self.assertEqual(chinese_web.expression("数学", author="x"), "")


@unittest.skipUnless(duckdb, "Install DuckDB for the import test")
class Import(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.enterContext(patch.object(chinese_web, "DB", folder / "chinese_web.db"))
        questions = folder / "questions.jsonl.zst"
        duckdb.sql(f"""copy (select * from (values
            ('1','如何学习数学？',1446333720,'想看[书单](https://example.org/secret)'),
            ('2','学校的数量',1739589606,''),
            ('3','','1739589606',null)) t(id,title,created_time,description))
            to '{questions}' (format json, compression zstd)""")
        notes = folder / "notes.csv"
        notes.write_text(
            "note_id,title,post_text,tags,search_keyword,published_at,note_url\n"
            "a,,数学笔记分享,学习,考研,2026-09-03,https://www.xiaohongshu.com/a\n"
        )
        self.counts = chinese_web.build({"zhihu": questions, "xiaohongshu": notes})

    def test_search(self):
        self.assertEqual(self.counts, {"zhihu": 2, "xiaohongshu": 1})
        hits = chinese_web.search("数学")
        self.assertEqual(
            {h["source_id"] for h in hits}, {"zhihu:1", "xiaohongshu:a"}
        )
        # Both characters appear in question 2, but not as a word.
        self.assertEqual(chinese_web.search("学数"), [])
        hit = chinese_web.search(title="如何学习")[0]
        self.assertEqual(hit["url"], "https://www.zhihu.com/question/1")
        self.assertEqual(hit["year"], "2015")
        self.assertEqual(len(chinese_web.search("书单")), 1)
        self.assertEqual(chinese_web.search("secret"), [])
        self.assertEqual(len(chinese_web.search("数学", offset=1)), 1)


if __name__ == "__main__":
    unittest.main()
