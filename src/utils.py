"""In-memory validation, srcdoc preview builder, and ZIP packager for CraftiPy.

Zero-disk runtime: nothing is written to server disk. All file content lives
in `dict[str, str]` and is packaged via `io.BytesIO`.
"""

import io
import re
import zipfile
from html import escape

from src.exception import GenerationValidationError


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _normalize_path(path: str) -> str:
    """Normalize a file path: forward slashes, strip leading ./ or /."""
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    while p.startswith("/"):
        p = p[1:]
    return p


def _is_safe_path(path: str) -> bool:
    """Return True if the path contains no traversal or absolute-path escapes."""
    if ".." in path.split("/"):
        return False
    if "\\" in path:
        return False
    if path.startswith("/"):
        return False
    return True


def _is_allowed_path(path: str) -> bool:
    """Return True if the path is under an allowed directory with an allowed extension."""
    allowed_prefixes = ("templates/", "static/css/", "static/js/", "static/assets/")
    if not any(path.startswith(prefix) for prefix in allowed_prefixes):
        return False

    if path.startswith("templates/") and not path.endswith(".html"):
        return False
    if path.startswith("static/css/") and not path.endswith(".css"):
        return False
    if path.startswith("static/js/") and not path.endswith(".js"):
        return False
    if path.startswith("static/assets/") and not path.lower().endswith(".svg"):
        return False
    return True


# ---------------------------------------------------------------------------
# Anti-slop patterns
# ---------------------------------------------------------------------------

_TAILWIND_CDN_RE = re.compile(r'<script[^>]*src=["\']https?://cdn\.tailwindcss\.com', re.IGNORECASE)
_FRAMEWORK_IMPORT_RE = re.compile(
    r"""
    (?:
        \bfrom\s*['"](?:react|react-dom|vue|next|svelte)(?:/[^'"]*)?['"]
      | \bimport\s*['"](?:react|react-dom|vue|next|svelte)(?:/[^'"]*)?['"]
      | \brequire\s*\(\s*['"](?:react|react-dom|vue|next|svelte)(?:/[^'"]*)?['"]\s*\)
      | \bfrom\s+(?:react|react-dom|vue|next|svelte)\s+import\b
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
_FRAMEWORK_CREATE_RE = re.compile(r"\b(createApp|createReactApp|createBrowserRouter)\b", re.IGNORECASE)
_EXTERNAL_CDN_RE = re.compile(r'<script[^>]*src=["\']https?://', re.IGNORECASE)


def _check_anti_slop(content: str, path: str) -> list[str]:
    """Return a list of anti-slop violations found in file content."""
    violations: list[str] = []
    if _TAILWIND_CDN_RE.search(content):
        violations.append(f"{path}: Tailwind CDN script detected")
    if _FRAMEWORK_IMPORT_RE.search(content):
        violations.append(f"{path}: React/Vue/Next/Svelte import detected")
    if _FRAMEWORK_CREATE_RE.search(content):
        violations.append(f"{path}: React/Vue/Next/Svelte framework call detected")
    # Allow external CDN only for the theme.css we inject ourselves; flag others
    for m in _EXTERNAL_CDN_RE.finditer(content):
        tag_start = m.start()
        tag_end = content.find(">", tag_start)
        tag = content[tag_start:tag_end + 1] if tag_end != -1 else content[tag_start:]
        if "theme.css" not in tag:
            violations.append(f"{path}: external framework CDN detected: {tag[:80]}")
    return violations


# ---------------------------------------------------------------------------
# Phase 4.1: File Validation
# ---------------------------------------------------------------------------

def validate_generated_files(files: dict[str, str]) -> dict[str, str]:
    """Validate and normalize a dict of {path: content}.

    Returns a new dict with normalized paths. Raises GenerationValidationError
    if any rule fails.
    """
    violations: list[str] = []
    normalized: dict[str, str] = {}

    for raw_path, content in files.items():
        path = _normalize_path(raw_path)

        # Path traversal guard
        if not _is_safe_path(path):
            violations.append(f"{raw_path}: path traversal or absolute path detected")
            continue

        # Allowed directory/extension guard
        if not _is_allowed_path(path):
            violations.append(f"{path}: disallowed path or extension")
            continue

        # Anti-slop / vanilla-only guard
        violations.extend(_check_anti_slop(content, path))

        normalized[path] = content

    # Entry point guard: require at least templates/index.html or one .html under templates/
    has_entry = any(
        p == "templates/index.html" or (p.startswith("templates/") and p.endswith(".html"))
        for p in normalized
    )
    if not has_entry:
        violations.append("entry point guard: no templates/*.html found (expected templates/index.html)")

    if violations:
        raise GenerationValidationError(violations=violations)

    return normalized


# ---------------------------------------------------------------------------
# Phase 4.2: Sandboxed Preview Builder
# ---------------------------------------------------------------------------

_STATIC_LINK_RE = re.compile(
    r'<link[^>]*href=["\'](/static/[^"\']+)["\'][^>]*>',
    re.IGNORECASE,
)
_STATIC_SCRIPT_RE = re.compile(
    r'<script[^>]*src=["\'](/static/[^"\']+)["\'][^>]*></script>',
    re.IGNORECASE | re.DOTALL,
)
_JINJA_EXTENDS_RE = re.compile(r"{%\s*extends\s+[^%]+%}")
_JINJA_BLOCK_RE = re.compile(r"{%\s*block\s+\w+\s*%}")
_JINJA_END_BLOCK_RE = re.compile(r"{%\s*endblock\s*%}")
_JINJA_URL_FOR_RE = re.compile(
    r"\{\{\s*url_for\(['\"]static['\"]\s*,\s*filename=['\"]([^'\"]+)['\"]\s*\)\s*\}\}"
)


def _escape_script_close(content: str) -> str:
    """Escape the close-script sequence inside inline script blocks."""
    return content.replace("</script>", "<\\/script>")


def build_preview_srcdoc(
    files: dict[str, str],
    entry_template: str = "templates/index.html",
) -> str:
    """Build a self-contained srcdoc HTML string for sandboxed iframe preview.

    Reads entry_template (falls back to first templates/*.html), inlines all
    /static/... CSS and JS references, strips Jinja2 template syntax, and
    injects a lightweight navigation/API-stub interceptor script.
    """
    # Determine entry template
    entry = entry_template
    if entry not in files:
        html_files = sorted(
            p for p in files if p.startswith("templates/") and p.endswith(".html")
        )
        if html_files:
            entry = html_files[0]
        else:
            raise GenerationValidationError(
                violations=["build_preview_srcdoc: no templates/*.html available"]
            )

    html = files[entry]

    # Strip Jinja2 template syntax
    html = _JINJA_EXTENDS_RE.sub("", html)
    html = _JINJA_BLOCK_RE.sub("", html)
    html = _JINJA_END_BLOCK_RE.sub("", html)

    # Resolve {{ url_for('static', filename='css/theme.css') }} -> /static/css/theme.css
    def _replace_url_for(m: re.Match) -> str:
        filename = m.group(1)
        return f"/static/{filename}"

    html = _JINJA_URL_FOR_RE.sub(_replace_url_for, html)

    # Inline CSS links
    def _inline_css(m: re.Match) -> str:
        href = m.group(1)
        path = _normalize_path(href)
        content = files.get(path, "")
        if content:
            return f"<style>\n{content}\n</style>"
        return ""

    html = _STATIC_LINK_RE.sub(_inline_css, html)

    # Inline JS scripts
    def _inline_js(m: re.Match) -> str:
        src = m.group(1)
        path = _normalize_path(src)
        content = files.get(path, "")
        if content:
            escaped = _escape_script_close(content)
            return f"<script>\n{escaped}\n</script>"
        return ""

    html = _STATIC_SCRIPT_RE.sub(_inline_js, html)

    # Inject navigation / API-stub interceptor
    interceptor = """
    <script>
    (function() {
      // Prevent internal link clicks from navigating away in srcdoc preview
      document.addEventListener('click', function(e) {
        var a = e.target.closest && e.target.closest('a');
        if (a && a.getAttribute('href')) {
          e.preventDefault();
        }
      }, true);
      // Stub form submissions
      document.addEventListener('submit', function(e) {
        e.preventDefault();
      }, true);
    })();
    </script>
    """
    # Insert before closing </head> or at end of <body>
    if "</head>" in html:
        html = html.replace("</head>", interceptor + "</head>")
    elif "</body>" in html:
        html = html.replace("</body>", interceptor + "</body>")
    else:
        html = html + interceptor

    return html


# ---------------------------------------------------------------------------
# Phase 4.3: In-Memory ZIP Builder
# ---------------------------------------------------------------------------

def create_zip_bytes(files: dict[str, str]) -> bytes:
    """Build a ZIP archive in memory from a dict of {path: content}.

    Returns the ZIP as bytes. Re-runs path-safety check before writing.
    Zero-disk: uses io.BytesIO only, never tempfile or os.makedirs.
    """
    # Re-run path safety check
    for raw_path in files:
        path = _normalize_path(raw_path)
        if not _is_safe_path(path):
            raise GenerationValidationError(
                violations=[f"{raw_path}: path traversal detected before ZIP write"]
            )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(files.keys()):
            safe_path = _normalize_path(path)
            content = files[path]
            zf.writestr(safe_path, content.encode("utf-8"))

    return buffer.getvalue()
