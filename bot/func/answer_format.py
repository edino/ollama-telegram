"""Turns a model's Markdown into what Telegram can show, and cuts long answers into several messages.

Telegram knows only a few HTML tags and takes at most 4096 characters in one message.
"""
import html
import re

LIMIT = 4096
ROOM = 3500  # room for the tags


def _inline(text: str) -> str:
    kept = []

    def keep(match):
        kept.append(f"<code>{html.escape(match.group(1), quote=False)}</code>")
        return f"\x00{len(kept) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", keep, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)\"<>]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])", r"<i>\1</i>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)


def _line(line: str) -> str:
    title = re.match(r"\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
    if title:
        return f"<b>{re.sub('</?b>', '', _inline(title.group(1)))}</b>"
    if re.match(r"\s*([-*_])(\s*\1){2,}\s*$", line):
        return "———"
    point = re.match(r"(\s*)[-*+]\s+(.*)$", line)
    if point:
        return f"{point.group(1)}• {_inline(point.group(2))}"
    return _inline(line)


def _pieces(text: str):
    """Yields (is_code, text), each short enough for one message, cut at line ends."""
    code, block, size = False, [], 0
    for whole in text.split("\n"):
        if whole.strip().startswith("```"):
            if block:
                yield code, "\n".join(block)
            code, block, size = not code, [], 0
            continue
        for start in range(0, max(len(whole), 1), ROOM // 2):
            line = whole[start:start + ROOM // 2]
            cost = len(html.escape(line)) + 1
            if block and size + cost > ROOM:
                yield code, "\n".join(block)
                block, size = [], 0
            block.append(line)
            size += cost
    if block:
        yield code, "\n".join(block)


def messages(text: str):
    """Returns [(html, plain)]: send html; if Telegram refuses it, send plain."""
    out = []
    for code, piece in _pieces(text.replace("\x00", "")):
        if not piece.strip():
            continue
        plain = piece
        shown = f"<pre>{html.escape(piece, quote=False)}</pre>" if code else "\n".join(_line(x) for x in piece.split("\n")).strip("\n")
        if not shown.strip():
            continue
        if out and len(out[-1][0]) + len(shown) + 1 <= LIMIT and len(out[-1][1]) + len(plain) + 1 <= LIMIT:
            out[-1] = (f"{out[-1][0]}\n{shown}", f"{out[-1][1]}\n{plain}")
        elif len(shown) <= LIMIT:
            out.append((shown, plain))
        else:  # so many tags that it no longer fits: as plain text
            out.append((html.escape(plain, quote=False)[:LIMIT], plain))
    return out
