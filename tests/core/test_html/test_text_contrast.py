"""Viewer text contrast against its background, in every theme.

A text colour is a theme token the templates name as ``var(--token)``. Each
declaration block that sets one is paired with the background the same block
sets, or, where it sets none, with every surface the text can sit on. The
WCAG 2 contrast ratio of each pair is computed from the theme's own values,
so a theme edit that drops a pair below the level AA ratio for normal text
fails here naming the pair.
"""

from __future__ import annotations

import re
from importlib import resources

import pytest

from elspais.html.theme import get_catalog

_MINIMUM_RATIO = 4.5

# The backgrounds a text colour set without its own background can sit on.
_SURFACES = (
    "body-bg",
    "panel-bg",
    "surface-bg",
    "card-bg",
    "card-header-bg",
    "card-stack-bg",
    "card-assertion-bg",
    "card-child-bg",
)

_STYLE_ATTRIBUTE = re.compile(r"""style\s*=\s*(?P<quote>["'])(?P<body>.*?)(?P=quote)""", re.S)
_RULE_BODY = re.compile(r"\{([^{}]*)\}")
_TEXT_COLOR_TOKEN = re.compile(r"(?<![-\w])color\s*:\s*var\(--([\w-]+)")
_TEXT_COLOR_LITERAL = re.compile(r"(?<![-\w])color\s*:\s*(#[0-9a-fA-F]{3,8})\b")
_BACKGROUND_TOKEN = re.compile(r"(?<![-\w])background(?:-color)?\s*:\s*var\(--([\w-]+)")
_BACKGROUND_LITERAL = re.compile(
    r"(?<![-\w])background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\))"
)


def _template_texts() -> dict[str, str]:
    root = resources.files("elspais.html").joinpath("templates")
    texts: dict[str, str] = {}

    def _walk(node, prefix: str) -> None:
        for child in node.iterdir():
            name = f"{prefix}{child.name}"
            if child.is_dir():
                _walk(child, f"{name}/")
            elif child.name.endswith(".j2"):
                texts[name] = child.read_text(encoding="utf-8")

    _walk(root, "")
    return texts


def _declaration_blocks(text: str) -> list[str]:
    """Every block of declarations: inline style attributes, then CSS rule bodies.

    Style attributes are taken out first, so one written inside a script's
    function body is its own block rather than part of the function's.
    """
    blocks = [m.group("body") for m in _STYLE_ATTRIBUTE.finditer(text)]
    remainder = _STYLE_ATTRIBUTE.sub("", text)
    blocks.extend(m.group(1) for m in _RULE_BODY.finditer(remainder))
    return blocks


def _parse_colour(value: str) -> tuple[tuple[float, float, float], float]:
    value = value.strip()
    functional = re.fullmatch(r"rgba?\(([^)]*)\)", value)
    if functional:
        parts = [float(p) for p in functional.group(1).split(",")]
        return (parts[0], parts[1], parts[2]), (parts[3] if len(parts) > 3 else 1.0)
    digits = value.removeprefix("#")
    if len(digits) in (3, 4):
        digits = "".join(c * 2 for c in digits)
    channels = tuple(float(int(digits[i : i + 2], 16)) for i in (0, 2, 4))
    alpha = int(digits[6:8], 16) / 255 if len(digits) == 8 else 1.0
    return channels, alpha  # type: ignore[return-value]


def _over(colour: str, beneath: tuple[float, float, float]) -> tuple[float, float, float]:
    rgb, alpha = _parse_colour(colour)
    return tuple(rgb[i] * alpha + beneath[i] * (1 - alpha) for i in range(3))  # type: ignore[return-value]


def _luminance(rgb: tuple[float, float, float]) -> float:
    def _channel(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _contrast(fg: tuple[float, float, float], bg: tuple[float, float, float]) -> float:
    lighter, darker = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _text_pairs() -> set[tuple[str, str, str]]:
    """(template, text token, background) for every text colour a template sets.

    A background naming a token is spelled ``--token``; a literal is spelled
    as written.
    """
    pairs: set[tuple[str, str, str]] = set()
    for name, text in _template_texts().items():
        for block in _declaration_blocks(text):
            texts = _TEXT_COLOR_TOKEN.findall(block)
            if not texts:
                continue
            backgrounds = [f"--{t}" for t in _BACKGROUND_TOKEN.findall(block)]
            backgrounds += _BACKGROUND_LITERAL.findall(block)
            if not backgrounds:
                backgrounds = [f"--{s}" for s in _SURFACES]
            for token in texts:
                for background in backgrounds:
                    pairs.add((name, token, background))
    return pairs


def _is_grey(value: str) -> bool:
    """A colour of near-equal channels strictly between black and white."""
    rgb, _alpha = _parse_colour(value)
    return max(rgb) - min(rgb) <= 24 and max(rgb) < 255 and min(rgb) > 0


def _themes():
    return [pytest.param(theme, id=theme.name) for theme in get_catalog().themes]


class TestViewerTextContrast:
    """Verifies REQ-p00006-E: viewer text meets the 4.5:1 contrast ratio
    against its background in every theme the viewer offers."""

    # Verifies: REQ-p00006-E
    @pytest.mark.parametrize("theme", _themes())
    def test_REQ_p00006_E_every_text_token_meets_the_ratio(self, theme):
        tokens = theme.tokens
        page = _over(tokens["body-bg"], (255.0, 255.0, 255.0))
        pairs = _text_pairs()
        assert pairs, "no template sets a text colour from a theme token"

        failures: list[str] = []
        checked = 0
        for template, token, background in sorted(pairs):
            if token not in tokens:
                continue
            if background.startswith("--"):
                if background[2:] not in tokens:
                    continue
                bg_value = tokens[background[2:]]
            else:
                bg_value = background
            bg = _over(bg_value, page)
            fg = _over(tokens[token], bg)
            ratio = _contrast(fg, bg)
            checked += 1
            if ratio < _MINIMUM_RATIO:
                failures.append(
                    f"{template}: --{token} {tokens[token]} on {background} {bg_value} "
                    f"is {ratio:.2f}:1"
                )

        assert checked, f"no text colour could be paired in theme {theme.name!r}"
        assert not failures, (
            f"text below {_MINIMUM_RATIO}:1 in theme {theme.name!r}:\n" + "\n".join(failures)
        )

    # Verifies: REQ-p00006-E
    def test_REQ_p00006_E_no_template_hard_codes_a_grey_text_colour(self):
        """A grey written into a template does not follow the theme, so it is
        judged against no background the reader actually sees. A literal colour
        is allowed only beside a literal background: a box whose contrast is
        fixed whatever the theme."""
        offenders: list[str] = []
        for name, text in sorted(_template_texts().items()):
            for block in _declaration_blocks(text):
                if _BACKGROUND_LITERAL.search(block):
                    continue
                for value in _TEXT_COLOR_LITERAL.findall(block):
                    if _is_grey(value):
                        offenders.append(f"{name}: color: {value} in {{{block.strip()[:80]}}}")

        assert not offenders, "templates set text to a literal grey:\n" + "\n".join(offenders)
