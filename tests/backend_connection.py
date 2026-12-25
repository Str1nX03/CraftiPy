"""CraftiPy backend invariant + connectivity tests.

Run the unit suite (fast, no network):

    pytest tests/backend_connection.py -v

Run the live connectivity checks (NVIDIA, Groq, Neon; skipped if unconfigured):

    pytest tests/backend_connection.py -v -m integration
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agents import crafter
from src.agents.stream_parser import FileStreamParser
from src.core.config import get_settings
from src.exception import ASTParseError, GenerationValidationError
from src.parser.backend_ast import extract_backend_contract
from src.themes.registry import get_theme
from src.utils import (
    build_preview_srcdoc,
    create_zip_bytes,
    validate_generated_files,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _collect(async_gen) -> list:
    """Drain an async generator synchronously."""

    async def run():
        items = []
        async for item in async_gen:
            items.append(item)
        return items

    return asyncio.run(run())


def _parse_sse(chunks: list[str]) -> list[tuple[str, dict]]:
    """Parse SSE formatted strings into (event, data) pairs."""
    events: list[tuple[str, dict]] = []
    for chunk in chunks:
        for block in chunk.split("\n\n"):
            block = block.strip()
            if not block:
                continue
            event_name = None
            data_lines: list[str] = []
            for line in block.splitlines():
                if line.startswith("event:"):
                    event_name = line[len("event:") :].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:") :].strip())
            if event_name:
                payload = "\n".join(data_lines)
                events.append((event_name, json.loads(payload) if payload else {}))
    return events


def _file_block(path: str, content: str) -> str:
    return f"<<<FILE:{path}>>>{content}<<<END_FILE>>>\n"


class FakeChunk:
    def __init__(self, content: str = "", reasoning: str | None = None):
        self.content = content
        self.additional_kwargs = {}
        if reasoning:
            self.additional_kwargs["reasoning_content"] = reasoning


class ScriptedChat:
    """Fake chat model that yields scripted responses split into small chunks."""

    def __init__(self, responses: list[str], chunk_size: int = 7):
        self.responses = list(responses)
        self.chunk_size = chunk_size
        self.calls = 0

    async def astream(self, messages):
        index = self.calls
        self.calls += 1
        payload = self.responses[index] if index < len(self.responses) else ""
        for start in range(0, len(payload), self.chunk_size):
            yield FakeChunk(payload[start : start + self.chunk_size])


class ReasoningThenCodeChat:
    """Fake reasoning model: streams reasoning_content first, then code."""

    def __init__(self, payload: str):
        self.payload = payload
        self.calls = 0

    async def astream(self, messages):
        self.calls += 1
        yield FakeChunk("", reasoning="Let me plan the layout and colors first.")
        for start in range(0, len(self.payload), 11):
            yield FakeChunk(self.payload[start : start + 11])


def _patch_stream_runtime(monkeypatch, client, provider: str = "nvidia") -> None:
    """Isolate crafter streams from .env settings and the real network."""
    monkeypatch.setattr(crafter, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(crafter, "get_llm_client", lambda: (client, provider))
    monkeypatch.setattr(
        crafter, "get_fallback_client", lambda exclude_provider="": None
    )
    monkeypatch.setattr(
        crafter, "get_alternate_groq_client", lambda exclude_model="": None
    )


def _settings_or_skip():
    try:
        return get_settings()
    except Exception as exc:  # noqa: BLE001 - configuration may be absent
        pytest.skip(f"Live integration test skipped: settings unavailable ({exc})")


async def _stream_reply(client) -> str:
    from langchain_core.messages import HumanMessage

    parts: list[str] = []
    stream = client.astream(
        [HumanMessage(content="Reply with exactly one word: OK")]
    )
    try:
        async for chunk in stream:
            text = crafter._extract_text(getattr(chunk, "content", None))
            if text:
                parts.append(text)
    finally:
        aclose = getattr(stream, "aclose", None)
        if callable(aclose):
            await aclose()
    return "".join(parts)


def _run_with_timeout(coro, timeout: float):
    async def runner():
        return await asyncio.wait_for(coro, timeout=timeout)

    return asyncio.run(runner())


# ---------------------------------------------------------------------------
# 1. AST parser tests
# ---------------------------------------------------------------------------

FASTAPI_SOURCE = '''
from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

app = FastAPI()
router = APIRouter(prefix="/api")


class ItemCreate(BaseModel):
    title: str
    done: bool = False


@router.post("/items")
async def create_item(item: ItemCreate):
    return {"ok": True}


@router.get("/items/{item_id}")
def get_item(item_id: int, verbose: bool = False) -> dict:
    return {}


@app.get("/health")
def health():
    return {"status": "ok"}
'''

FLASK_SOURCE = '''
from flask import Flask, request

app = Flask(__name__)


@app.route("/books/<int:book_id>", methods=["GET"])
def get_book(book_id):
    return {}


@app.route("/search")
def search():
    return request.args.get("q", "")
'''


def test_fastapi_routes_and_models_extracted():
    contract = extract_backend_contract({"api.py": FASTAPI_SOURCE})

    assert contract.framework == "fastapi"
    assert set(contract.models) == {"ItemCreate"}
    fields = {f.name: f for f in contract.models["ItemCreate"]}
    assert fields["title"].type_hint == "str"
    assert fields["title"].required is True
    assert fields["done"].type_hint == "bool"
    assert fields["done"].required is False
    assert fields["done"].default == "False"

    endpoints = {(e.method, e.path): e for e in contract.endpoints}
    assert set(endpoints) == {
        ("POST", "/api/items"),
        ("GET", "/api/items/{item_id}"),
        ("GET", "/health"),
    }

    create = endpoints[("POST", "/api/items")]
    assert create.function_name == "create_item"
    assert [f.name for f in create.body_schema] == ["title", "done"]
    assert create.query_params == []

    detail = endpoints[("GET", "/api/items/{item_id}")]
    assert detail.path_params == ["item_id"]
    assert [f.name for f in detail.query_params] == ["verbose"]
    assert detail.query_params[0].default == "False"
    assert detail.response_hint == "dict"

    health = endpoints[("GET", "/health")]
    assert health.function_name == "health"
    assert health.response_hint is None


def test_flask_routes_extracted():
    contract = extract_backend_contract({"server.py": FLASK_SOURCE})

    assert contract.framework == "flask"
    endpoints = {(e.method, e.path): e for e in contract.endpoints}
    assert set(endpoints) == {
        ("GET", "/books/{book_id}"),
        ("GET", "/search"),
    }
    book = endpoints[("GET", "/books/{book_id}")]
    assert book.function_name == "get_book"
    assert book.path_params == ["book_id"]
    assert endpoints[("GET", "/search")].function_name == "search"


def test_syntax_error_raises_ast_parse_error():
    with pytest.raises(ASTParseError) as exc_info:
        extract_backend_contract({"broken.py": "def oops(:\n    pass\n"})

    assert exc_info.value.filename == "broken.py"
    assert exc_info.value.lineno == 1
    assert "Syntax error in broken.py" in str(exc_info.value)


def test_non_python_files_are_ignored():
    contract = extract_backend_contract({"notes.txt": "not python at all {{"})
    assert contract.framework == "unknown"
    assert contract.endpoints == []
    assert contract.models == {}


# ---------------------------------------------------------------------------
# 2. Stream parser tests (split markers + truncated stream)
# ---------------------------------------------------------------------------


def test_stream_parser_split_markers_char_by_char():
    html = "<!DOCTYPE html>\n<html><body><h1>Hello</h1></body></html>"
    css = "body { color: #111; }\n/* literal <<< stays */\n"
    payload = (
        _file_block("templates/index.html", html)
        + _file_block("static/css/app.css", css)
    )

    parser = FileStreamParser()
    events = []
    for ch in payload:
        events.extend(parser.feed(ch))
    events.extend(parser.finalize())

    assert parser.files["templates/index.html"] == html
    assert parser.files["static/css/app.css"] == css.strip()
    assert "literal <<< stays" in parser.files["static/css/app.css"]

    names = [e.event for e in events]
    assert names.count("file_start") == 2
    assert names.count("file_end") == 2
    assert names[0] == "file_start"
    assert events[0].data == {"path": "templates/index.html"}

    # Streamed chunks must never leak raw marker text (literal `<<<` content is OK).
    for event in events:
        if event.event == "file_chunk":
            assert "<<<FILE:" not in event.data["chunk"]
            assert "<<<END_FILE" not in event.data["chunk"]

    # Concatenated chunks must reconstruct the final file contents.
    rebuilt = {}
    for event in events:
        if event.event == "file_chunk":
            rebuilt[event.data["path"]] = (
                rebuilt.get(event.data["path"], "") + event.data["chunk"]
            )
    assert rebuilt["templates/index.html"] == html
    assert rebuilt["static/css/app.css"] == css


def test_stream_parser_truncated_stream_finalize_closes_file():
    parser = FileStreamParser()
    events = []
    # No <<<END_FILE>>> marker before the stream ends.
    for ch in "<<<FILE:templates/index.html>>>\n<section>cut off":
        events.extend(parser.feed(ch))
    events.extend(parser.finalize())

    assert parser._current_file is None
    assert parser.files["templates/index.html"].strip() == "<section>cut off"
    assert [e.event for e in events][-1] == "file_end"
    assert events[-1].data == {"path": "templates/index.html"}


def test_stream_parser_strips_markdown_fences_on_finalize():
    payload = (
        "<<<FILE:static/js/app.js>>>\n"
        "```javascript\n"
        "console.log('hi');\n"
        "```\n"
        "<<<END_FILE>>>"
    )
    parser = FileStreamParser()
    for ch in payload:
        parser.feed(ch)
    parser.finalize()
    assert parser.files["static/js/app.js"] == "console.log('hi');"


# ---------------------------------------------------------------------------
# 3. Surgical merge + refinement tests
# ---------------------------------------------------------------------------

ORIGINAL_HTML = (
    "<!DOCTYPE html>\n"
    "<html>\n"
    "<head>\n"
    '  <link rel="stylesheet" href="/static/css/theme.css">\n'
    '  <link rel="stylesheet" href="/static/css/app.css">\n'
    "</head>\n"
    "<body>\n"
    "  <h1>Studio</h1>\n"
    '  <script src="/static/js/app.js"></script>\n'
    "</body>\n"
    "</html>"
)
ORIGINAL_CSS = "body { color: #111; }"
ORIGINAL_JS = "\n".join(
    [
        "(function () {",
        '  "use strict";',
        '  document.querySelectorAll(".card").forEach(function (card) {',
        '    card.addEventListener("click", function () {',
        '      card.classList.toggle("is-active");',
        "    });",
        "  });",
        "})();",
    ]
)
REFINED_CSS = "body { color: #222; background: #fafafa; }"


def test_refinement_preserves_untouched_files_and_reinjects_theme(monkeypatch):
    current_files = {
        "templates/index.html": ORIGINAL_HTML,
        "static/css/theme.css": "/* stale theme that must be replaced */",
        "static/css/app.css": ORIGINAL_CSS,
        "static/js/app.js": ORIGINAL_JS,
        "static/assets/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
    }
    response = _file_block("static/css/app.css", REFINED_CSS)
    fake = ScriptedChat([response], chunk_size=5)
    _patch_stream_runtime(monkeypatch, fake)

    raw = _collect(
        crafter.run_refinement_stream(
            "Make the background brighter",
            current_files,
            "swiss_grid",
        )
    )
    events = _parse_sse(raw)

    done = [payload for name, payload in events if name == "done"]
    assert len(done) == 1
    assert not [name for name, _ in events if name == "error"]

    result = done[0]
    assert result["updated_paths"] == ["static/css/app.css"]
    files = result["files"]

    # Untouched files survive byte-for-byte.
    assert files["templates/index.html"] == ORIGINAL_HTML
    assert files["static/js/app.js"] == ORIGINAL_JS
    assert files["static/assets/logo.svg"] == current_files["static/assets/logo.svg"]
    assert files["static/css/app.css"] == REFINED_CSS

    # theme.css is force-replaced with the selected theme stylesheet.
    expected_theme = get_theme("swiss_grid").css_content
    assert files["static/css/theme.css"] == expected_theme
    assert files["static/css/theme.css"] != current_files["static/css/theme.css"]

    # Preview contains the updated inline CSS and original inline JS.
    assert REFINED_CSS in result["srcdoc"]
    assert ORIGINAL_JS.splitlines()[0] in result["srcdoc"]
    assert "/static/css/app.css" not in result["srcdoc"]
    assert "/static/js/app.js" not in result["srcdoc"]


# ---------------------------------------------------------------------------
# 3b. HTML + CSS + JS guarantee (new Studio requirement)
# ---------------------------------------------------------------------------


def test_generation_guarantees_substantive_app_js_via_fallback(monkeypatch):
    html_without_theme = (
        "<!DOCTYPE html>\n<html>\n<head>\n"
        '  <link rel="stylesheet" href="/static/css/app.css">\n'
        "</head>\n<body>\n  <h1>No JS yet</h1>\n"
        '  <script src="/static/js/app.js"></script>\n'
        "</body>\n</html>"
    )
    first_pass = (
        _file_block("templates/index.html", html_without_theme)
        + _file_block("static/css/app.css", ORIGINAL_CSS)
    )
    # Second LLM call (follow-up JS) returns nothing -> built-in JS fallback.
    fake = ScriptedChat([first_pass, ""], chunk_size=9)
    _patch_stream_runtime(monkeypatch, fake)

    raw = _collect(crafter.run_generation_stream("Landing page", "swiss_grid"))
    events = _parse_sse(raw)

    done = [payload for name, payload in events if name == "done"]
    assert len(done) == 1
    assert not [name for name, _ in events if name == "error"]
    assert fake.calls == 2

    files = done[0]["files"]
    assert "static/js/app.js" in files
    js = files["static/js/app.js"]
    assert js.strip() == crafter._FALLBACK_APP_JS.strip()
    assert len(js.splitlines()) >= 40
    assert "IntersectionObserver" in js
    assert "/static/js/app.js" in files["templates/index.html"]
    assert "/static/css/theme.css" in files["templates/index.html"]
    assert files["static/css/theme.css"] == get_theme("swiss_grid").css_content
    assert "IntersectionObserver" in done[0]["srcdoc"]

    status_messages = [
        payload.get("message", "") for name, payload in events if name == "status"
    ]
    assert any("Adding interactions" in msg for msg in status_messages)


def test_generation_emits_thinking_status_and_skips_followup_with_real_js(
    monkeypatch,
):
    payload = (
        _file_block("templates/index.html", ORIGINAL_HTML)
        + _file_block("static/css/app.css", ORIGINAL_CSS)
        + _file_block("static/js/app.js", ORIGINAL_JS)
    )
    fake = ReasoningThenCodeChat(payload)
    _patch_stream_runtime(monkeypatch, fake)

    raw = _collect(crafter.run_generation_stream("Portfolio", "swiss_grid"))
    events = _parse_sse(raw)

    thinking = [
        payload
        for name, payload in events
        if name == "status" and payload.get("kind") == "thinking"
    ]
    assert thinking, "reasoning_content should surface as thinking status events"
    assert "plan the layout" in thinking[0]["preview"]

    done = [payload for name, payload in events if name == "done"]
    assert len(done) == 1
    assert fake.calls == 1, "substantive app.js should skip the follow-up pass"
    assert done[0]["files"]["static/js/app.js"] == ORIGINAL_JS


# ---------------------------------------------------------------------------
# 4. Validator, preview srcdoc, and in-memory ZIP tests
# ---------------------------------------------------------------------------


def _valid_files() -> dict[str, str]:
    return {
        "./templates/index.html": ORIGINAL_HTML,
        "static/css/app.css": ORIGINAL_CSS,
        "static/js/app.js": ORIGINAL_JS,
    }


def test_validator_normalizes_paths_and_accepts_valid_files():
    files = _valid_files()
    files["static\\assets\\logo.svg"] = "<svg></svg>"
    validated = validate_generated_files(files)

    assert "templates/index.html" in validated
    assert "static/css/app.css" in validated
    assert "static/js/app.js" in validated
    assert "static/assets/logo.svg" in validated


@pytest.mark.parametrize(
    "bad_path",
    [
        "../evil.html",
        "templates/../../evil.html",
        "static/js/../../../evil.js",
        "/etc/passwd",
        "app.py",
        "templates/page.txt",
        "static/js/app.ts",
        "static/assets/image.png",
    ],
)
def test_validator_rejects_traversal_and_disallowed_paths(bad_path):
    files = _valid_files()
    files[bad_path] = "x"
    with pytest.raises(GenerationValidationError) as exc_info:
        validate_generated_files(files)
    assert any(bad_path.replace("\\", "/") in v or "disallowed" in v or "traversal" in v for v in exc_info.value.violations)


def test_validator_requires_entry_html():
    with pytest.raises(GenerationValidationError) as exc_info:
        validate_generated_files({"static/css/app.css": ORIGINAL_CSS})
    assert any("entry point guard" in v for v in exc_info.value.violations)


@pytest.mark.parametrize(
    "snippet,expected",
    [
        (
            '<script src="https://cdn.tailwindcss.com"></script>',
            "Tailwind CDN",
        ),
        (
            '<script type="module">import React from "react";</script>',
            "React/Vue/Next/Svelte import",
        ),
        (
            "<script>const app = createApp({});</script>",
            "framework call",
        ),
        (
            '<script src="https://cdn.jsdelivr.net/npm/vue@3"></script>',
            "external framework CDN",
        ),
    ],
)
def test_validator_rejects_tailwind_react_and_external_frameworks(snippet, expected):
    files = _valid_files()
    files["templates/index.html"] = (
        "<!DOCTYPE html><html><head></head><body>"
        + snippet
        + "</body></html>"
    )
    with pytest.raises(GenerationValidationError) as exc_info:
        validate_generated_files(files)
    assert any(expected in v for v in exc_info.value.violations), exc_info.value.violations


def test_preview_srcdoc_inlines_css_js_and_cleans_jinja():
    html = (
        "{% extends 'base.html' %}\n{% block content %}\n"
        "<!DOCTYPE html><html><head>\n"
        '<link rel="stylesheet" href="{{ url_for(\'static\', filename=\'css/app.css\') }}">\n'
        "</head><body>\n"
        "<h1>Preview</h1>\n"
        '<script src="/static/js/app.js"></script>\n'
        "</body></html>\n{% endblock %}"
    )
    files = {
        "templates/index.html": html,
        "static/css/app.css": "body { color: #123456; }",
        "static/js/app.js": 'const x = "</script>";\nconsole.log("inlined-js");',
    }

    srcdoc = build_preview_srcdoc(files)

    assert "<style>" in srcdoc
    assert "body { color: #123456; }" in srcdoc
    assert "console.log(\"inlined-js\")" in srcdoc
    assert "<\\/script>" in srcdoc
    assert "/static/css/app.css" not in srcdoc
    assert "/static/js/app.js" not in srcdoc
    assert "{%" not in srcdoc and "{{" not in srcdoc
    assert "Prevent internal link clicks" in srcdoc
    assert "<h1>Preview</h1>" in srcdoc


def test_preview_srcdoc_falls_back_to_first_template():
    files = {
        "templates/about.html": "<!DOCTYPE html><html><body><p>About</p></body></html>",
    }
    srcdoc = build_preview_srcdoc(files)
    assert "<p>About</p>" in srcdoc


def test_zip_bytes_round_trip_is_in_memory():
    files = {
        "templates/index.html": ORIGINAL_HTML,
        "static/css/app.css": ORIGINAL_CSS,
        "static/js/app.js": ORIGINAL_JS,
        "static/assets/logo.svg": "<svg></svg>",
    }
    data = create_zip_bytes(files)

    assert isinstance(data, bytes) and len(data) > 0
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert sorted(zf.namelist()) == sorted(
            [
                "templates/index.html",
                "static/css/app.css",
                "static/js/app.js",
                "static/assets/logo.svg",
            ]
        )
        for name in zf.namelist():
            assert zf.read(name).decode("utf-8") == files[name]


def test_zip_bytes_rejects_path_traversal():
    with pytest.raises(GenerationValidationError):
        create_zip_bytes({"../escape.txt": "nope"})


# ---------------------------------------------------------------------------
# 5. Live connectivity tests (marked integration; deselected by default)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_nvidia_round_trip():
    settings = _settings_or_skip()
    if not settings.NVIDIA_API_KEY:
        pytest.skip("NVIDIA_API_KEY is not configured")

    from src.core.config import _build_nvidia_client

    client = _build_nvidia_client()
    if client is None:
        pytest.skip("NVIDIA client unavailable (missing key or package)")

    reply = _run_with_timeout(_stream_reply(client), timeout=180)
    assert "OK" in reply.upper(), f"Unexpected NVIDIA reply: {reply!r}"


@pytest.mark.integration
def test_groq_round_trip():
    settings = _settings_or_skip()
    if not settings.GROQ_API_KEY:
        pytest.skip("GROQ_API_KEY is not configured")

    from src.core.config import (
        get_alternate_groq_client,
        get_fallback_client,
    )

    primary = get_fallback_client(exclude_provider="nvidia")
    if primary is None:
        pytest.skip("Groq client could not be constructed")

    attempts = [primary]
    primary_model = str(getattr(primary[0], "model_name", "") or "")
    alternate = get_alternate_groq_client(exclude_model=primary_model)
    if alternate is not None:
        attempts.append(alternate)

    errors: list[str] = []
    for client, provider in attempts:
        model = getattr(client, "model_name", None) or type(client).__name__
        try:
            reply = _run_with_timeout(_stream_reply(client), timeout=90)
        except Exception as exc:  # noqa: BLE001 - try alternate model next
            errors.append(f"{provider}/{model}: {exc}")
            continue
        if "OK" in reply.upper():
            return
        errors.append(f"{provider}/{model}: unexpected reply {reply!r}")

    pytest.fail("Groq connectivity failed: " + " | ".join(errors))


@pytest.mark.integration
def test_neon_postgres_connectivity():
    settings = _settings_or_skip()
    if not settings.NEON_DATABASE_URL:
        pytest.skip("NEON_DATABASE_URL is not configured")

    try:
        import psycopg
    except Exception as exc:  # noqa: BLE001 - driver/libpq may be unavailable
        pytest.skip(f"psycopg driver unavailable: {exc}")

    with psycopg.connect(settings.NEON_DATABASE_URL, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            assert cur.fetchone()[0] == 1
