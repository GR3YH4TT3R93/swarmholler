"""Build a literal, field-aware FTS5 query shared by the offline catalogs."""

import re


def match_expression(q, title, author):
    clauses = []
    for prefix, text in [("", q), ("title:", title), ("author:", author)]:
        for token in re.findall(r"[^\W_]+\*?", text[:256])[:20]:
            suffix = "*" if token.endswith("*") else ""
            clauses.append(prefix + '"' + token.rstrip("*") + '"' + suffix)
    return " AND ".join(clauses)
