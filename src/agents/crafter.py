"""LangGraph Crafter & refinement stream for CraftiPy.

Orchestrates backend parsing, LLM generation/refinement streaming, and
theme injection + validation. All file content stays in memory (dict[str, str]).
"""

import asyncio
import json
import re
import time
from typing import AsyncIterator, Literal, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from typing_extensions import TypedDict

from src.agents.prompts import (
    GENERATE_SYSTEM_PROMPT,
    REFINE_SYSTEM_PROMPT,
    build_generate_user_message,
    build_refine_user_message,
)
from src.core.config import (
    get_alternate_groq_client,
    get_fallback_client,
    get_llm_client,
    get_settings,
)
from src.core.rate_guard import RateGuard, estimate_tokens
from src.exception import GenerationValidationError
from src.parser.backend_ast import (
    BackendContract,
    extract_backend_contract,
    format_contract_for_prompt,
)
from src.themes.registry import get_theme, inject_theme_css
from src.agents.stream_parser import FileStreamParser, StreamEvent
from src.utils import build_preview_srcdoc, validate_generated_files


# ---------------------------------------------------------------------------
# Generated asset guarantees (HTML links + mandatory JS)
# ---------------------------------------------------------------------------

APP_JS_PATH = "static/js/app.js"
ENTRY_HTML_PATH = "templates/index.html"

_THEME_CSS_RE = re.compile(r"theme\.css", re.IGNORECASE)
_APP_CSS_RE = re.compile(r"app\.css", re.IGNORECASE)
_APP_JS_TAG_RE = re.compile(
    r'<script[^>]*src=["\'][^"\']*static/js/app\.js["\']', re.IGNORECASE
)

_FALLBACK_APP_JS = """/* CraftiPy fallback interactions */
(function () {
  "use strict";

  function init() {
    // Mobile navigation toggles
    document
      .querySelectorAll("[aria-controls], .nav-toggle, .menu-toggle, .hamburger")
      .forEach(function (btn) {
        btn.addEventListener("click", function () {
          var id = btn.getAttribute("aria-controls");
          var target =
            (id && document.getElementById(id)) ||
            btn.closest("nav") ||
            btn.nextElementSibling;
          if (!target) return;
          target.classList.toggle("open");
          target.classList.toggle("is-open");
          var isOpen = target.classList.contains("open") || target.classList.contains("is-open");
          btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        });
      });

    // Reveal-on-scroll animations
    var targets = document.querySelectorAll(
      "main > section, main article, .card, .feature, .service, .menu-item"
    );
    if ("IntersectionObserver" in window && targets.length) {
      var style = document.createElement("style");
      style.textContent =
        ".craftipy-reveal{opacity:0;transform:translateY(18px);transition:opacity .55s ease,transform .55s ease}" +
        ".craftipy-reveal.is-visible{opacity:1;transform:none}";
      document.head.appendChild(style);
      var io = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              io.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.12 }
      );
      targets.forEach(function (el) {
        el.classList.add("craftipy-reveal");
        io.observe(el);
      });
    }

    // Smooth anchor scrolling
    document.querySelectorAll('a[href^="#"]').forEach(function (link) {
      link.addEventListener("click", function (event) {
        var target = document.querySelector(link.getAttribute("href"));
        if (target) {
          event.preventDefault();
          target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    });

    // Accessible form feedback
    document.querySelectorAll("form").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        if (!form.checkValidity()) {
          form.reportValidity();
          return;
        }
        var status = form.querySelector("[role='status'], .form-status");
        if (status) status.textContent = "Thanks \u2014 your message has been received.";
        form.reset();
      });
    });

    // Auto-update year placeholders
    document.querySelectorAll("[data-year], #year").forEach(function (el) {
      el.textContent = String(new Date().getFullYear());
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
"""


def _needs_app_js(files: dict[str, str]) -> bool:
    """True when static/js/app.js is missing or not substantive enough."""
    content = files.get(APP_JS_PATH, "")
    meaningful_lines = [
        line
        for line in content.splitlines()
        if line.strip() and not line.strip().startswith("//")
    ]
    return len(content.strip()) < 80 or len(meaningful_lines) < 5


def _ensure_html_assets(files: dict[str, str]) -> dict[str, str]:
    """Guarantee templates link theme.css, app.css, and app.js."""
    updated = dict(files)
    for path, content in list(updated.items()):
        if not (path.startswith("templates/") and path.endswith(".html")):
            continue
        html = content
        head_tags: list[str] = []
        if not _THEME_CSS_RE.search(html):
            head_tags.append(
                '  <link rel="stylesheet" href="/static/css/theme.css">\n'
            )
        if not _APP_CSS_RE.search(html):
            head_tags.append(
                '  <link rel="stylesheet" href="/static/css/app.css">\n'
            )
        if head_tags:
            head_add = "".join(head_tags)
            if re.search(r"</head>", html, re.IGNORECASE):
                html = re.sub(
                    r"</head>",
                    head_add + "</head>",
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
            else:
                html = head_add + html
        if not _APP_JS_TAG_RE.search(html):
            script_tag = '  <script src="/static/js/app.js"></script>\n'
            if re.search(r"</body>", html, re.IGNORECASE):
                html = re.sub(
                    r"</body>",
                    script_tag + "</body>",
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
            else:
                html += "\n" + script_tag
        updated[path] = html
    return updated


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class CrafterState(TypedDict):
    user_prompt: str
    theme_id: str
    backend_files: dict[str, str]
    backend_contract: BackendContract | None
    generated_files: dict[str, str]
    validation_errors: list[str]
    retry_count: int


# ---------------------------------------------------------------------------
# LangGraph nodes (return state updates, not generators)
# ---------------------------------------------------------------------------

async def parse_backend_node(state: CrafterState) -> CrafterState:
    """Run extract_backend_contract() if backend_files were provided."""
    backend_files = state.get("backend_files") or {}
    if backend_files:
        contract = extract_backend_contract(backend_files)
        return {**state, "backend_contract": contract}
    return {**state, "backend_contract": None}


async def validate_and_inject_theme_node(state: CrafterState) -> CrafterState:
    """Inject theme.css and validate generated files."""
    generated_files = state.get("generated_files") or {}
    theme_id = state["theme_id"]

    files_with_theme = inject_theme_css(generated_files, theme_id)

    try:
        validated = validate_generated_files(files_with_theme)
        return {
            **state,
            "generated_files": validated,
            "validation_errors": [],
        }
    except GenerationValidationError as exc:
        retry_count = state.get("retry_count", 0) + 1
        return {
            **state,
            "generated_files": files_with_theme,
            "validation_errors": exc.violations,
            "retry_count": retry_count,
        }


def _should_repair(state: CrafterState) -> Literal["repair", "end"]:
    """Conditional edge: retry validation once, then end."""
    if state.get("validation_errors") and state.get("retry_count", 0) < 1:
        return "repair"
    return "end"


def build_crafter_graph() -> StateGraph:
    """Build the LangGraph crafter graph."""
    graph = StateGraph(CrafterState)

    graph.add_node("parse_backend", parse_backend_node)
    graph.add_node("validate_and_inject_theme", validate_and_inject_theme_node)

    graph.add_edge("__start__", "parse_backend")
    graph.add_edge("parse_backend", END)  # generation happens in run_generation_stream
    graph.add_edge("validate_and_inject_theme", END)

    return graph


# ---------------------------------------------------------------------------
# Streaming helpers
# ---------------------------------------------------------------------------

_IDLE_TIMEOUT_S = 60.0
_FIRST_CONTENT_TIMEOUT_S = 150.0
_TOTAL_TIMEOUT_S = 480.0


def _extract_text(content: object) -> str:
    """Extract plain text from a LangChain message chunk's content."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)


async def _run_stream_attempt(
    client: BaseChatModel,
    provider: str,
    messages: list,
    parser: FileStreamParser,
    rate_guard: RateGuard,
) -> AsyncIterator[StreamEvent]:
    """Stream one provider attempt. Yields parser events; on failure yields
    a single ``error`` event and returns."""
    stream = None
    reasoning_text = ""
    last_thinking_status = 0.0
    emitted_content_notice = False
    started = time.monotonic()
    deadline = started + _TOTAL_TIMEOUT_S
    content_deadline = started + _FIRST_CONTENT_TIMEOUT_S
    try:
        stream = client.astream(messages)

        while True:
            now = time.monotonic()
            remaining = deadline - now
            if remaining <= 0:
                raise asyncio.TimeoutError()
            if not emitted_content_notice and now >= content_deadline:
                raise asyncio.TimeoutError()

            wait_timeout = min(_IDLE_TIMEOUT_S, remaining)
            if not emitted_content_notice:
                wait_timeout = min(wait_timeout, max(0.05, content_deadline - now))

            try:
                chunk = await asyncio.wait_for(
                    stream.__anext__(), timeout=wait_timeout
                )
            except StopAsyncIteration:
                break

            token = _extract_text(getattr(chunk, "content", None))
            if not token:
                # NVIDIA Nemotron streams its reasoning in `reasoning_content`
                # before emitting the actual answer. Surface it as throttled
                # status updates so the UI shows live activity while thinking.
                ak = getattr(chunk, "additional_kwargs", None) or {}
                reasoning = (
                    ak.get("reasoning_content")
                    or ak.get("reasoning")
                    or ak.get("thinking")
                )
                if isinstance(reasoning, str) and reasoning:
                    reasoning_text += reasoning
                    now = time.monotonic()
                    if now - last_thinking_status >= 0.6:
                        last_thinking_status = now
                        tail = " ".join(reasoning_text[-180:].split())
                        yield StreamEvent(
                            event="status",
                            data={
                                "message": f"{provider} is thinking… {tail}",
                                "preview": tail,
                                "provider": provider,
                                "kind": "thinking",
                                "thinking_chars": len(reasoning_text),
                            },
                        )
                continue

            if not emitted_content_notice:
                emitted_content_notice = True
                yield StreamEvent(
                    event="status",
                    data={
                        "message": f"{provider} is writing code…",
                        "provider": provider,
                    },
                )

            chunk_tokens = estimate_tokens(token)
            if chunk_tokens > 0:
                await rate_guard.preflight_check(chunk_tokens)

            for ev in parser.feed(token):
                yield ev

    except asyncio.TimeoutError:
        now = time.monotonic()
        if (
            not emitted_content_notice
            and now >= content_deadline - 0.5
            and now < deadline - 0.5
        ):
            message = (
                f"{provider} thought for {int(_FIRST_CONTENT_TIMEOUT_S)}s "
                "without writing code"
            )
            code = "reasoning_timeout"
        elif now >= deadline - 0.5:
            message = (
                f"{provider} exceeded {int(_TOTAL_TIMEOUT_S)}s total"
            )
            code = "timeout"
        else:
            message = (
                f"{provider} timed out (no data for {int(_IDLE_TIMEOUT_S)}s)"
            )
            code = "timeout"
        yield StreamEvent(
            event="error",
            data={
                "message": message,
                "code": code,
                "provider": provider,
            },
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        yield StreamEvent(
            event="error",
            data={
                "message": f"{provider} error: {exc}",
                "code": "generation_error",
                "provider": provider,
            },
        )
    finally:
        if stream is not None:
            aclose = getattr(stream, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:  # noqa: BLE001
                    pass


async def _stream_llm_tokens(
    system_prompt: str,
    user_message: str,
    parser: FileStreamParser,
    rate_guard: RateGuard,
) -> AsyncIterator[StreamEvent]:
    """Stream tokens from LLM (NVIDIA primary, Groq fallback) through RateGuard + FileStreamParser.

    Tries the primary provider (NVIDIA Nemotron) first. If it fails, resets
    the parser and transparently retries with the other configured provider
    (Groq) so generation never silently dies.
    """
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_message),
    ]

    try:
        primary_client, primary_provider = get_llm_client()
    except Exception as exc:  # noqa: BLE001
        yield StreamEvent(
            event="error",
            data={"message": str(exc), "code": "configuration_error"},
        )
        return

    yield StreamEvent(
        event="status",
        data={
            "message": f"Generating with {primary_provider}…",
            "provider": primary_provider,
        },
    )

    primary_error: Optional[StreamEvent] = None
    async for ev in _run_stream_attempt(
        primary_client, primary_provider, messages, parser, rate_guard
    ):
        if ev.event == "error":
            primary_error = ev
            break
        yield ev

    if primary_error is None:
        # A reasoning model can burn its whole completion budget thinking and
        # finish with no file markers at all. Treat that as a provider failure
        # so we can transparently retry on the fallback provider.
        has_code = any(
            content.strip() for content in parser.files.values()
        )
        if has_code:
            return
        primary_error = StreamEvent(
            event="error",
            data={
                "message": f"{primary_provider} returned no code",
                "code": "empty_stream",
                "provider": primary_provider,
            },
        )

    # ---- Fallback to the other provider ----
    fallback = get_fallback_client(exclude_provider=primary_provider)
    if fallback is None:
        yield StreamEvent(
            event="error",
            data={
                "message": (
                    f"{primary_error.data.get('message', 'Primary provider failed')} "
                    "— no fallback provider configured (set GROQ_API_KEY)."
                ),
                "code": "generation_error",
                "provider": primary_provider,
            },
        )
        return

    fallback_client, fallback_provider = fallback
    parser.reset()

    primary_code = primary_error.data.get("code", "")
    if primary_code == "empty_stream":
        reason = "returned no code"
    elif primary_code == "reasoning_timeout":
        reason = "timed out while thinking"
    else:
        reason = "failed"
    yield StreamEvent(
        event="status",
        data={
            "message": (
                f"{primary_provider} {reason} — "
                f"falling back to {fallback_provider}…"
            ),
            "provider": fallback_provider,
        },
    )

    fallback_error: Optional[StreamEvent] = None
    async for ev in _run_stream_attempt(
        fallback_client, fallback_provider, messages, parser, rate_guard
    ):
        if ev.event == "error":
            fallback_error = ev
            break
        yield ev

    if fallback_error is None:
        has_code = any(content.strip() for content in parser.files.values())
        if has_code:
            return
        fallback_error = StreamEvent(
            event="error",
            data={
                "message": f"{fallback_provider} returned no code",
                "code": "empty_stream",
                "provider": fallback_provider,
            },
        )

    # If Groq's configured model is unavailable (e.g. blocked at the project
    # level), retry once on the smaller gpt-oss-20b model before surfacing an
    # error.
    if fallback_provider == "groq":
        fallback_model = str(getattr(fallback_client, "model_name", "") or "")
        alternate = get_alternate_groq_client(exclude_model=fallback_model)
        if alternate is not None:
            alt_client, alt_provider = alternate
            parser.reset()
            yield StreamEvent(
                event="status",
                data={
                    "message": (
                        f"{fallback_provider} failed — retrying with "
                        f"{getattr(alt_client, 'model_name', 'alternate model')}…"
                    ),
                    "provider": alt_provider,
                },
            )
            async for ev in _run_stream_attempt(
                alt_client, alt_provider, messages, parser, rate_guard
            ):
                yield ev
            return

    yield fallback_error


def _sse(event: StreamEvent) -> str:
    """Format a StreamEvent as an SSE-formatted string."""
    return f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"


def _format_violations(
    violations: list[str], max_items: int = 6, max_len: int = 300
) -> str:
    """Format validation violations into a compact, bounded message."""
    parts: list[str] = []
    for violation in violations[:max_items]:
        text = " ".join(str(violation).split())
        if len(text) > max_len:
            text = text[:max_len] + "…"
        parts.append(text)
    if len(violations) > max_items:
        parts.append(f"…and {len(violations) - max_items} more")
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Stream entry points
# ---------------------------------------------------------------------------

async def run_generation_stream(
    prompt: str,
    theme_id: str,
    backend_files: dict[str, str] | None = None,
) -> AsyncIterator[str]:
    """Run the generation pipeline and yield SSE-formatted strings.

    Yields strings like:
        event: file_start\ndata: {"path": "templates/index.html"}\n\n
    """
    settings = get_settings()
    theme = get_theme(theme_id)

    try:
        # Step 1: Parse backend (if files provided)
        backend_contract: BackendContract | None = None
        contract_summary: str | None = None
        if backend_files:
            backend_contract = extract_backend_contract(backend_files)
            contract_summary = format_contract_for_prompt(backend_contract)

        # Step 2: Build user message
        user_message = build_generate_user_message(
            prompt=prompt,
            theme_cheat_sheet=theme.token_cheat_sheet,
            backend_contract_summary=contract_summary,
        )

        # Step 3: Preflight token check
        estimated = estimate_tokens(user_message)
        rate_guard = RateGuard()
        await rate_guard.preflight_check(estimated)

        # Step 4: Stream tokens through parser
        parser = FileStreamParser()
        had_error = False
        async for ev in _stream_llm_tokens(
            GENERATE_SYSTEM_PROMPT,
            user_message,
            parser,
            rate_guard,
        ):
            yield _sse(ev)
            if ev.event == "error":
                had_error = True

        # Step 5: Finalize parser
        for ev in parser.finalize():
            yield _sse(ev)

        if had_error:
            return

        # Step 6: Collect parsed files
        generated_files = dict(parser.files)
        if not generated_files:
            yield _sse(
                StreamEvent(
                    event="error",
                    data={
                        "message": (
                            "The model did not return any files in the expected "
                            "<<<FILE:path>>> format. Please try again."
                        ),
                        "code": "empty_generation",
                    },
                )
            )
            return

        # Step 7: Guarantee a substantive static/js/app.js
        if _needs_app_js(generated_files):
            yield _sse(
                StreamEvent(
                    event="status",
                    data={
                        "message": "Adding interactions: generating static/js/app.js…",
                        "kind": "phase",
                    },
                )
            )
            js_parser = FileStreamParser()
            js_message = build_refine_user_message(
                instruction=(
                    "Emit ONLY static/js/app.js with substantive vanilla JavaScript "
                    "(40+ lines) that adds real interactions and animations to the "
                    "existing page: mobile nav/menu toggle, IntersectionObserver "
                    "scroll-reveal animations, smooth anchor scrolling, interactive "
                    "tabs/accordions/modals/counters where relevant, and form "
                    "validation with inline feedback. Do not re-emit HTML or CSS."
                ),
                current_files=generated_files,
                theme_cheat_sheet=theme.token_cheat_sheet,
                backend_contract_summary=contract_summary,
            )
            js_stream_error = False
            async for ev in _stream_llm_tokens(
                REFINE_SYSTEM_PROMPT,
                js_message,
                js_parser,
                rate_guard,
            ):
                if ev.event == "error":
                    js_stream_error = True
                    continue
                if ev.event in ("file_start", "file_chunk", "file_end"):
                    if ev.data.get("path") != APP_JS_PATH:
                        continue
                yield _sse(ev)
            for ev in js_parser.finalize():
                if ev.data.get("path") != APP_JS_PATH:
                    continue
                if not js_stream_error:
                    yield _sse(ev)

            js_content = ""
            if not js_stream_error:
                js_content = js_parser.files.get(APP_JS_PATH, "").strip()
                if not js_content:
                    for path, content in js_parser.files.items():
                        if path.startswith("static/js/") and content.strip():
                            js_content = content.strip()
                            break
            if js_content:
                generated_files[APP_JS_PATH] = js_content

            if _needs_app_js(generated_files):
                generated_files[APP_JS_PATH] = _FALLBACK_APP_JS
                yield _sse(
                    StreamEvent(
                        event="status",
                        data={
                            "message": (
                                "Added built-in interactions for static/js/app.js"
                                if js_stream_error or not js_content
                                else "Using built-in interactions for static/js/app.js"
                            ),
                            "kind": "phase",
                        },
                    )
                )
                yield _sse(
                    StreamEvent(
                        event="file_start",
                        data={"path": APP_JS_PATH},
                    )
                )
                yield _sse(
                    StreamEvent(
                        event="file_chunk",
                        data={"path": APP_JS_PATH, "chunk": _FALLBACK_APP_JS},
                    )
                )
                yield _sse(
                    StreamEvent(
                        event="file_end",
                        data={"path": APP_JS_PATH},
                    )
                )

        # Step 8: Ensure HTML links theme.css, app.css, app.js; inject theme + validate
        generated_files = _ensure_html_assets(generated_files)
        files_with_theme = inject_theme_css(generated_files, theme_id)
        try:
            validated = validate_generated_files(files_with_theme)
        except GenerationValidationError as exc:
            yield _sse(
                StreamEvent(
                    event="error",
                    data={
                        "message": _format_violations(exc.violations),
                        "code": "validation_error",
                    },
                )
            )
            return

        # Step 9: Build srcdoc and emit done
        srcdoc = build_preview_srcdoc(validated)
        yield _sse(
            StreamEvent(
                event="done",
                data={"files": validated, "srcdoc": srcdoc},
            )
        )
    except Exception as exc:  # noqa: BLE001
        yield _sse(
            StreamEvent(
                event="error",
                data={
                    "message": f"Unexpected generation error: {exc}",
                    "code": "generation_error",
                },
            )
        )


async def run_refinement_stream(
    instruction: str,
    current_files: dict[str, str],
    theme_id: str,
    backend_files: dict[str, str] | None = None,
) -> AsyncIterator[str]:
    """Run the refinement pipeline and yield SSE-formatted strings.

    Streams surgical <<<FILE:path>>> updates, merges onto current files,
    re-injects theme.css, validates, and emits a final done event.
    """
    theme = get_theme(theme_id)

    try:
        backend_contract: BackendContract | None = None
        contract_summary: str | None = None
        if backend_files:
            backend_contract = extract_backend_contract(backend_files)
            contract_summary = format_contract_for_prompt(backend_contract)

        user_message = build_refine_user_message(
            instruction=instruction,
            current_files=current_files,
            theme_cheat_sheet=theme.token_cheat_sheet,
            backend_contract_summary=contract_summary,
        )

        # Preflight token check
        settings = get_settings()
        estimated = estimate_tokens(user_message)
        rate_guard = RateGuard()
        await rate_guard.preflight_check(estimated)

        parser = FileStreamParser()

        had_error = False
        async for ev in _stream_llm_tokens(
            REFINE_SYSTEM_PROMPT,
            user_message,
            parser,
            rate_guard,
        ):
            yield _sse(ev)
            if ev.event == "error":
                had_error = True

        for ev in parser.finalize():
            yield _sse(ev)

        if had_error:
            return

        # Merge updated files onto current files
        updated_files = dict(parser.files)
        if not updated_files:
            yield _sse(
                StreamEvent(
                    event="error",
                    data={
                        "message": (
                            "The model did not return any changed files. "
                            "Please try again."
                        ),
                        "code": "empty_refinement",
                    },
                )
            )
            return

        merged = {**current_files, **updated_files}
        if _needs_app_js(merged):
            merged[APP_JS_PATH] = _FALLBACK_APP_JS
        merged = _ensure_html_assets(merged)
        updated_paths = list(updated_files.keys())

        # Re-inject theme.css and validate
        merged_with_theme = inject_theme_css(merged, theme_id)
        try:
            validated = validate_generated_files(merged_with_theme)
        except GenerationValidationError as exc:
            yield _sse(
                StreamEvent(
                    event="error",
                    data={
                        "message": _format_violations(exc.violations),
                        "code": "validation_error",
                    },
                )
            )
            return

        # Build srcdoc and emit done
        srcdoc = build_preview_srcdoc(validated)
        yield _sse(
            StreamEvent(
                event="done",
                data={
                    "files": validated,
                    "updated_paths": updated_paths,
                    "srcdoc": srcdoc,
                },
            )
        )
    except Exception as exc:  # noqa: BLE001
        yield _sse(
            StreamEvent(
                event="error",
                data={
                    "message": f"Unexpected refinement error: {exc}",
                    "code": "generation_error",
                },
            )
        )
