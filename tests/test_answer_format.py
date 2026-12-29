"""python3 tests/test_answer_format.py [FILE with model answers]"""
import html.parser, random, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bot"))
from func.answer_format import LIMIT, messages


class Check(html.parser.HTMLParser):
    """Telegram refuses tags it does not know or that are not closed in order."""
    def __init__(self): super().__init__(convert_charrefs=False); self.open = []
    def handle_starttag(self, t, a): assert t in ("b", "i", "a", "code", "pre"), t; self.open.append(t)
    def handle_endtag(self, t): assert self.open and self.open.pop() == t, t


def valid(text):
    for shown, plain in messages(text):
        assert 0 < len(shown) <= LIMIT and len(plain) <= LIMIT, (len(shown), len(plain))
        c = Check(); c.feed(shown); c.close(); assert not c.open, c.open


one = lambda t: messages(t)[0][0]
assert one("### 1. **Kafka** & co") == "<b>1. Kafka &amp; co</b>"
assert one("* **Bold:** text") == "• <b>Bold:</b> text"
assert one("2 * 3 * 4 = 24") == "2 * 3 * 4 = 24"
assert one("a < b, `x**2**` and *so*") == "a &lt; b, <code>x**2**</code> and <i>so</i>"
assert one("snake_case_name") == "snake_case_name"
assert one("[docs](https://example.com/a?b=1&c=2)") == '<a href="https://example.com/a?b=1&amp;c=2">docs</a>'
assert one("```py\nif a < b:\n  pass\n```") == "<pre>if a &lt; b:\n  pass</pre>"
assert one("```\nnot closed") == "<pre>not closed</pre>"
assert messages("  \n") == []
long = messages("Uma linha com **negrito** & mais.\n" * 600); assert len(long) > 4
assert sum(p.count("Uma linha") for _, p in long) == 600          # nothing lost
assert "".join(p for _, p in messages("x" * 20000)).replace("\n", "") == "x" * 20000
for t in ("&" * 9000, "**a**" * 3000, "`a`" * 3000, "```\n" + "<" * 9000): valid(t)
random.seed(1); bits = ["**", "*", "`", "```", "\n", "#", "# ", "- ", "<b>", "&", " ", "a", "ção", "[x](http://a.b/\"c)", "[x](https://a.b)", "_", "\x00", "0"]
for _ in range(20000): valid("".join(random.choice(bits) for _ in range(random.randint(1, 60))))
if len(sys.argv) > 1: valid(open(sys.argv[1], encoding="utf-8").read())
print("all right")
