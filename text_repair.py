"""Undo reversible encoding damage in catalog titles and authors.

Some records hold UTF-8, GB2312 or Windows-1251 bytes that were decoded as
Latin-1, so 'День Астарты' is stored as 'Äåíü Àñòàðòû'. Re-encoding recovers the
bytes exactly. A field changes only when the result reads as text in that script.
Anything ambiguous, such as short or accented Latin text, is left alone.
"""

import re

SUSPECT = re.compile("[\x80-\xff]{2}")
HANZI = re.compile("[\u4e00-\u9fff]")
# INTRODUÇÃO and Íñigo hold pairs that are valid GB2312, but sit inside a word.
INSIDE_WORD = re.compile(
    "[A-Za-z][\x80-\xff]{2,3}(?![\x80-\xff])|(?<![\x80-\xff])[\x80-\xff]{2,3}[A-Za-z]"
)
CYRILLIC_WORD = re.compile("[А-ЯЁ]?[а-яё]+|[А-ЯЁ]+")


def _utf8(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text if text.isprintable() else None


def _chinese(raw):
    if INSIDE_WORD.search(raw.decode("latin-1")):
        return None
    try:
        text = raw.decode("gb2312")
    except UnicodeDecodeError:
        return None
    hanzi = HANZI.findall(text)
    # GB2312 puts its 3,755 everyday characters first, at lead bytes B0 to D7.
    # Text in another encoding lands on the rare ones about as often.
    common = sum(c.encode("gb2312")[0] <= 0xD7 for c in hanzi)
    return text if len(hanzi) >= 2 and common >= 0.8 * len(hanzi) else None


def _russian(raw):
    try:
        text = raw.decode("cp1251")
    except UnicodeDecodeError:
        return None
    if any(ord(c) > 127 and not re.match("[А-яЁё«»—–…„“”’\xa0]", c) for c in text):
        return None
    words = [w for w in re.findall(r"[^\W\d_]+", text) if not w.isascii()]
    letters = "".join(words)
    if len(letters) < 5 or not all(CYRILLIC_WORD.fullmatch(w) for w in words):
        return None
    if all("а" <= c <= "ъ" for c in letters):
        # Hebrew in Windows-1255 uses only these byte values.
        return None
    vowels = len(re.findall("[аеёиоуыэюя]", letters.lower()))
    lower = sum(c.islower() for c in letters)
    if lower < len(letters) / 2 or not 0.25 <= vowels / len(letters) <= 0.65:
        return None
    return text


def repair(text):
    if not text or not SUSPECT.search(text):
        return text
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        return text
    return _utf8(raw) or _russian(raw) or _chinese(raw) or text
