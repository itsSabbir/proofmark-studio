"""Keep the editor's text, focus and form controls legible in both hub themes."""
import re
from pathlib import Path

import pytest

CSS = Path(__file__).resolve().parents[1] / "proofmark_studio/static/editor/editor.css"


def luminance(color: str) -> float:
    if len(color) == 4:
        color = "#" + "".join(digit * 2 for digit in color[1:])
    components = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in components]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_editor_contrast(theme: str) -> None:
    css = CSS.read_text(encoding="utf-8")
    roots = re.findall(r":root(?:\[data-theme=.light.\])?\s*\{([^}]+)\}", css)
    assert len(roots) == 2
    declarations = roots[0] if theme == "dark" else "".join(roots)
    tokens = dict(re.findall(r"--([\w-]+):\s*(#(?:[\da-fA-F]{3}){1,2})\b", declarations))
    for bg in ("bg", "surface", "hover", "accent"):
        pairs = {"on-accent": 4.5} if bg == "accent" else {
            "ink": 4.5, "soft": 4.5, "accent": 4.5, "danger": 4.5,
            "control": 3.0, "outline": 3.0,
        }
        for fg, minimum in pairs.items():
            lo, hi = sorted(luminance(tokens[key]) for key in (fg, bg))
            assert (hi + 0.05) / (lo + 0.05) >= minimum, (theme, fg, bg)
