"""Index Zhihu questions and Xiaohongshu notes from pinned public datasets.

Zhihu: 2.2 million question titles and descriptions through October 2026 (ODC-BY).
Xiaohongshu: a 10,427-note research sample from September 2026.
Nothing is requested from either site. DuckDB is only needed for the build.
"""

import argparse
import datetime as dt
import hashlib
import re
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "chinese_web.db"
HUB = "https://huggingface.co/datasets/"
SOURCES = {
    "zhihu": (
        HUB
        + "KrisTHL181/zhihu-qa/resolve/0b617c7fb65b2e56a0eb082d50506596bf07d0ff/meta/questions.jsonl.zst",
        "670cff8d5842b69ac9c94fa06cf82238479952020e86aa37944a5480dbd99b39",
        """select id,coalesce(title,''),strftime(make_timestamp(created_time*1000000),'%Y-%m-%d'),
        'https://www.zhihu.com/question/'||id,left(coalesce(description,''),2000)
        from read_json(?,format='newline_delimited',compression='zstd',
        columns={id:'VARCHAR',title:'VARCHAR',created_time:'BIGINT',description:'VARCHAR'})""",
    ),
    "xiaohongshu": (
        HUB
        + "FreshCrawl/rednote-xiaohongshu-notes/resolve/2efa6bb50ad8dc2234ec00bb6bea632185199676/rednote_notes.csv",
        "b11f56342279d6eed5efc905343f92ac018b1cf7772698e938659b3050414342",
        """select note_id,coalesce(title,''),published_at,note_url,
        concat_ws(' ',post_text,tags,search_keyword)
        from read_csv(?,header=true,all_varchar=true)""",
    ),
}
# Chinese is written without spaces, so FTS5 would index a whole clause as one
# word. Index single characters instead and search for them as a phrase.
CJK = re.compile("([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])")
LINK = re.compile(r"!?\[([^\]\n]*)\]\([^)\s]*\)|https?://\S+")


def segment(text):
    return " ".join(CJK.sub(r" \1 ", text).split())


def expression(q="", title="", author=""):
    if author.strip():
        return ""  # Neither dataset names its authors.
    clauses = []
    for prefix, text in (("", q), ("title:", title)):
        for token in re.findall(r"[^\W_]+\*?", text[:256])[:20]:
            suffix = "*" if token.endswith("*") else ""
            clauses.append(f'{prefix}"{segment(token.rstrip("*"))}"{suffix}')
    return " AND ".join(clauses)


def fetch(url, digest, folder):
    path = folder / url.rsplit("/", 1)[1]
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--proto",
            "=https",
            "--retry",
            "3",
            "--max-time",
            "1800",
            "-o",
            str(path),
            url,
        ],
        check=True,
    )
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Checksum failed for " + path.name)
    return path


def build(files=None):
    """files maps a source name to a local copy. The rest are downloaded."""
    import duckdb

    if shutil.disk_usage(ROOT).free < 4 * 1024**3:
        raise OSError("Allow 4 GiB of free space")
    counts = {}
    with tempfile.TemporaryDirectory(dir=DB.parent) as tmp:
        folder = Path(tmp)
        output = folder / DB.name
        with (
            closing(sqlite3.connect(output)) as db,
            closing(duckdb.connect(config={"threads": 2})) as reader,
        ):
            db.executescript("""
                pragma journal_mode=off;
                pragma synchronous=off;
                create table posts(id integer primary key,source text,key text,title text,date text,url text);
                create virtual table words using fts5(title,body,content='',tokenize='unicode61 remove_diacritics 2');
            """)
            row = 0
            for source, (url, digest, query) in SOURCES.items():
                path = (files or {}).get(source) or fetch(url, digest, folder)
                cur = reader.execute(query, [str(path)])
                first = row
                while batch := cur.fetchmany(20000):
                    posts, words = [], []
                    for key, title, date, link, body in batch:
                        body = " ".join(LINK.sub(r"\1", body or "").split())
                        title = " ".join(title.split()) or body[:60]
                        if not title:
                            continue
                        row += 1
                        posts.append((row, source, key, title, date, link))
                        words.append((row, segment(title), segment(body[:500])))
                    db.executemany("insert into posts values(?,?,?,?,?,?)", posts)
                    db.executemany(
                        "insert into words(rowid,title,body) values(?,?,?)", words
                    )
                    db.commit()
                counts[source] = row - first
            db.execute(
                "create table built as select ? as day", (dt.date.today().isoformat(),)
            )
            db.execute("insert into words(words) values('optimize')")
            db.commit()
        output.replace(DB)
    return counts


def search(q="", title="", author="", offset=0, limit=40):
    match = expression(q, title, author)
    if not match or not DB.is_file():
        return []
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        # Title matches count for more than the description.
        rows = db.execute(
            """select source,key,title,date,url from
            (select rowid as id,bm25(words,5.0,1.0) as score from words where words match ?
            order by score limit ? offset ?) join posts using(id) order by score""",
            (match, limit, offset),
        )
        return [
            dict(
                source_id=f"{source}:{key}",
                title=name,
                author="",
                year=(date or "")[:4],
                lang="zh",
                format=source,
                md5="",
                url=url,
            )
            for source, key, name, date, url in rows
        ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build"])
    parser.parse_args()
    for name, count in build().items():
        print(f"{count:,} from {name}")
