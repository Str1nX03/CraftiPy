"""Theme registry for CraftiPy's anti-AI-slop design system.

Loads all 4 theme CSS files once at import time and provides lookup,
listing, and CSS injection utilities.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class ThemeSpec(BaseModel):
    """A single theme specification."""

    id: str
    name: str
    description: str
    css_filename: str
    css_content: str
    token_cheat_sheet: str


# Directory containing this file and the CSS assets
_THEME_DIR = Path(__file__).parent

# Map theme id -> css filename
_CSS_FILES: dict[str, str] = {
    "editorial_serif": "editorial_serif.css",
    "swiss_grid": "swiss_grid.css",
    "tactile_brutalist": "tactile_brutalist.css",
    "density_console": "density_console.css",
}

# Theme metadata (id -> name, description, cheat sheet)
_THEME_META: dict[str, dict[str, str]] = {
    "editorial_serif": {
        "name": "Editorial Serif",
        "description": "Warm paper editorial print aesthetic. Best for landing pages, blogs, portfolios.",
        "token_cheat_sheet": (
            "Use CSS vars: --bg-canvas (#FAF8F5), --bg-surface (#FFF), "
            "--text-primary (#1A1917), --text-muted (#6E655E), --accent (#8A6D3B), "
            "--border-hairline (#D8D3CB), --font-display (serif), --font-body (serif), "
            "--radius (0.25rem), --space-1..--space-10. Utility classes: .surface, .btn, "
            ".hairline, .muted, .serif. Serif display headings, sans body, hairline borders, "
            "generous spacing, warm paper background."
        ),
    },
    "swiss_grid": {
        "name": "Swiss Grid",
        "description": "High-contrast monochrome + vermilion/cobalt accent. Best for dashboards, structured forms.",
        "token_cheat_sheet": (
            "Use CSS vars: --bg-canvas (#FFF), --bg-surface (#F5F5F5), "
            "--text-primary (#111), --text-muted (#666), --accent-vermilion (#C41E3A), "
            "--accent-cobalt (#0047AB), --border (#111), --font-display (mono), --font-body (sans), "
            "--radius (0). Grid: .grid with .col-1..col-12. Tabular nums: .tabular-nums. "
            "Utility: .surface, .btn, .tabular, .accent. Mono display, sans body, 12-col grid, "
            "zero radius, crisp 1px rules, monochrome + single accent."
        ),
    },
    "tactile_brutalist": {
        "name": "Tactile Brutalist",
        "description": "Bold 2px borders, hard offset shadows, high-saturation accents. Best for developer tools, creative utilities.",
        "token_cheat_sheet": (
            "Use CSS vars: --bg-canvas (#F0F0F0), --bg-surface (#FFF), "
            "--text-primary (#111), --text-muted (#555), --accent (#FF0055), --border (#111), "
            "--border-width (2px), --shadow-offset (4px), --shadow-color (#111), "
            "--font-display (mono), --font-body (sans), --radius (0). Utility: .surface, .btn, "
            ".badge, .accent, .border. Bold 2px borders, hard offset shadows (4px 4px 0 #111), "
            "monospace badges, tactile :active press states, high-saturation accents."
        ),
    },
    "density_console": {
        "name": "Density Console",
        "description": "Dark slate/obsidian IDE-grade surface. Best for admin panels, API explorers.",
        "token_cheat_sheet": (
            "Use CSS vars: --bg-canvas (#0D1117), --bg-surface (#161B22), "
            "--text-primary (#C9D1D9), --text-muted (#8B949E), --accent (#58A6FF), "
            "--border (#30363D), --border-width (1px), --font-display (mono), --font-body (sans), "
            "--radius (0.25rem), --status-ok (#3FB950), --status-warn (#D29922), --status-err (#F85149). "
            "Utility: .surface, .btn, .btn-accent, .mono, .status-ok, .status-warn, .status-err, .border. "
            "Dark IDE surface, monospace metrics, compact padding, semantic status colors."
        ),
    },
}

# Load all CSS files once at import time
_THEMES: dict[str, ThemeSpec] = {}

for _theme_id, _css_filename in _CSS_FILES.items():
    _css_path = _THEME_DIR / _css_filename
    _css_content = _css_path.read_text(encoding="utf-8") if _css_path.exists() else ""
    _meta = _THEME_META.get(_theme_id, {})
    _THEMES[_theme_id] = ThemeSpec(
        id=_theme_id,
        name=_meta.get("name", _theme_id),
        description=_meta.get("description", ""),
        css_filename=_css_filename,
        css_content=_css_content,
        token_cheat_sheet=_meta.get("token_cheat_sheet", ""),
    )


def get_theme(theme_id: str) -> ThemeSpec:
    """Return a ThemeSpec by id. Raises ValueError on invalid id."""
    if theme_id not in _THEMES:
        valid = ", ".join(sorted(_THEMES.keys()))
        raise ValueError(f"Unknown theme id: {theme_id!r}. Valid themes: {valid}")
    return _THEMES[theme_id]


def list_themes() -> list[dict[str, str]]:
    """Return a list of theme metadata dicts for rendering theme cards."""
    return [
        {
            "id": theme.id,
            "name": theme.name,
            "description": theme.description,
            "css_filename": theme.css_filename,
        }
        for theme in _THEMES.values()
    ]


def inject_theme_css(files: dict[str, str], theme_id: str) -> dict[str, str]:
    """Guarantee `static/css/theme.css` is present in the in-memory `files` dict.

    If the LLM omitted or tried to override it, this forces the correct theme
    CSS content. Returns a new dict (does not mutate the input).
    """
    theme = get_theme(theme_id)
    merged = {**files}
    merged["static/css/theme.css"] = theme.css_content
    return merged
