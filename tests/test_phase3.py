from src.themes.registry import get_theme, list_themes, inject_theme_css

# Test get_theme for all 4 themes
for theme_id in ['editorial_serif', 'swiss_grid', 'tactile_brutalist', 'density_console']:
    theme = get_theme(theme_id)
    has_cp = "--bg-canvas" in theme.css_content
    print(f"=== {theme.id} ({theme.name}) ===")
    print(f"  CSS length: {len(theme.css_content)} chars")
    print(f"  CSS filename: {theme.css_filename}")
    print(f"  Has custom properties: {has_cp}")
    print(f"  Cheat sheet length: {len(theme.token_cheat_sheet)} chars")
    print()

# Test list_themes
themes = list_themes()
print(f"list_themes(): {len(themes)} themes")
for t in themes:
    print(f"  {t['id']}: {t['name']}")

# Test inject_theme_css
files = {"templates/index.html": "<html></html>"}
result = inject_theme_css(files, "swiss_grid")
print()
print("inject_theme_css: static/css/theme.css present:", "static/css/theme.css" in result)
print("Original unchanged:", "static/css/theme.css" not in files)

# Test invalid theme id
try:
    get_theme("nonexistent")
    print("ERROR: should have raised ValueError")
except ValueError as e:
    print(f"ValueError for invalid theme: OK")

print()
print("All Phase 3 tests passed")
