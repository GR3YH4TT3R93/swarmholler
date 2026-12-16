"""Explicit network lookup via the Scry MCP endpoint."""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path


def scry_sql(sql, max_seconds):
    key = os.environ.get("SCRY_API_KEY", "").strip()
    path = Path.home() / ".scry-key"
    if not key and path.is_file():
        key = path.read_text().strip()
    if not key:
        raise SystemExit("Set SCRY_API_KEY for online lookup.")
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "sql",
            "arguments": {"sql": sql, "max_seconds": max_seconds},
        },
    }
    req = urllib.request.Request(
        "https://mcp.scry.io",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read().decode()
    if not raw.lstrip().startswith("{"):
        raw = next(
            line[5:].strip() for line in raw.splitlines() if line.startswith("data:")
        )
    obj = json.loads(raw)
    if "error" in obj or obj["result"].get("isError"):
        raise SystemExit(
            "Scry rejected the query. Check your account and search terms."
        )
    return obj["result"]["content"][0]["text"]


def lookup(q, title, author, limit):
    conditions = ["family='files'"]
    if re.fullmatch("[0-9a-fA-F]{32}", q):
        conditions.append(f"record_id='md5:{q.lower()}'")
        q = ""
    # Use only Unicode letters and numbers for generated SQL literals.
    tokens = []
    for field, text in [("search_text_lc", q), ("title", title), ("author", author)]:
        for word in re.findall(r"[^\W_]+", text.lower())[:16]:
            if not word.isalnum():
                continue
            if re.search("[\u3040-\u30ff\u3400-\u9fff]", word):
                if len(word) < 2:
                    raise ValueError("Use at least two CJK characters")
                conditions.append(f"search_text_cjk LIKE '%{word}%'")
            else:
                tokens.append(word)
            if field != "search_text_lc":
                conditions.append(f"positionCaseInsensitiveUTF8({field},'{word}')>0")
    if tokens:
        conditions.append(
            "hasAllTokens(search_text_lc,tokens('" + " ".join(tokens) + "'))"
        )
    if len(conditions) == 1:
        return []
    sql = (
        """SELECT title, author, year, arrayStringConcat(language_codes,','), extension, substring(record_id,5)
    FROM books.catalog WHERE """
        + " AND ".join(conditions)
        + f" LIMIT {min(int(limit), 100)}"
    )
    result = json.loads(scry_sql(sql, max_seconds=10))
    if result.get("deadline_partial"):
        print("Scry timed out. Results may be incomplete.", file=sys.stderr)
    return [
        dict(
            zip(("title", "author", "year", "lang", "format", "md5"), row),
            source_id="Scry",
        )
        for row in result["rows"]
    ]
