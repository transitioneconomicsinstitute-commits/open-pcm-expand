"""WCAG AA contrast (>= 4.5:1) for the text colours in the GUI page."""
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "open_pcm_expand" / "gui_page.html"


def _lum(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _css():
    html = PAGE.read_text(encoding="utf-8")
    return re.search(r"<style>(.*?)</style>", html, re.S).group(1)


def _prop(css, selector, prop):
    m = re.search(re.escape(selector) + r"\{[^}]*?(?<![-\w])" + prop + r":(#[0-9a-fA-F]{3,6})", css)
    assert m, (selector, prop)
    return m.group(1)


def test_text_colours_meet_aa():
    css = _css()
    white = "#ffffff"
    text = _prop(css, "body", "color")
    pairs = {
        "body text on white": (text, white),
        "body text on header": (text, _prop(css, "header", "background")),
        "body text on form": (text, _prop(css, "#form", "background")),
        "body text on active button": (text, _prop(css, "button.on", "background")),
        "message on white": (_prop(css, "#msg", "color"), white),
        "message on form": (_prop(css, "#msg", "color"), _prop(css, "#form", "background")),
    }
    for name, (fg, bg) in pairs.items():
        assert ratio(fg, bg) >= 4.5, (name, fg, bg, ratio(fg, bg))


def test_page_has_no_opacity_faded_text():
    assert not re.search(r"(?<![-\w])opacity:", _css())
