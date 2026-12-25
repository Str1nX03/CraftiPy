"""LangGraph Crafter & refinement stream for CraftiPy.

Orchestrates backend parsing, LLM generation/refinement streaming, and
theme injection + validation. All file content stays in memory (dict[str, str]).
"""

import asyncio
import json
import copy
from typing import AsyncIterator, Literal, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from typing_extensions import TypedDict

from src.agents.prompts import (
    GENERATE_SYSTEM_PROMPT,
    REFINE_SYSTEM_PROMPT,
    build_generate_user_message,
    build_refine_user_message,
)
from src.core.config import get_llm_client, get_llm_client_fresh, get_settings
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

async def _stream_llm_tokens(
    system_prompt: str,
    user_message: str,
    parser: FileStreamParser,
    rate_guard: RateGuard,
) -> AsyncIterator[StreamEvent]:
    """Stream tokens from LLM (NVIDIA primary, Groq fallback) through RateGuard + FileStreamParser.

    Tries the primary provider (NVIDIA Nemotron) first. If it fails with a
    non-cancelled error, transparently retries with Groq so generation never
    silently dies.
    """
    import asyncio

    primary_client, primary_provider = get_llm_client()

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_message),
    ]

    async def _run_with_timeout(
        client: BaseChatModel, provider: str, timeout_s: float = 120.0
    ):
        """Run the client stream with a hard timeout."""
        try:
            async with asyncio.timeout(timeout_s):
                async for chunk in client.astream(messages):
                    token = chunk.content or ""
                    if not token:
                        continue

                    chunk_tokens = estimate_tokens(token)
                    if chunk_tokens > 0:
                        await rate_guard.preflight_check(chunk_tokens)

                    new_events = parser.feed(token)
                    for ev in new_events:
                        yield ev
        except asyncio.TimeoutError:
            yield StreamEvent(
                event="error",
                data={
                    "message": f"{provider} timed out after {timeout_s}s",
                    "code": "timeout",
                    "provider": provider,
                },
            )
            return
        except asyncio.CancelledError:
            yield StreamEvent(
                event="error",
                data={"message": "Cancelled by client", "code": "client_disconnect"},
            )
            return
        except Exception as exc:  # noqa: BLE001
            yield StreamEvent(
                event="error",
                data={
                    "message": str(exc),
                    "code": "generation_error",
                    "provider": provider,
                },
            )
            return

    # ---- Try primary provider ----
    primary_error: Optional[StreamEvent] = None
    async for ev in _run_with_timeout(primary_client, primary_provider):
        if (
            ev.event == "error"
            and ev.data.get("code") != "client_disconnect"
        ):
            primary_error = ev
            break
        yield ev

    # ---- Fallback to Groq if primary failed ----
    if primary_error is not None:
        # Reset parser for a clean fallback attempt
        parser.files = {}
        parser._current_file = None
        parser._buffer = ""

        yield StreamEvent(
            event="status",
            data={
                "message": f"Primary provider ({primary_provider}) failed — falling back to Groq",
                "provider": primary_provider,
            },
        )

        fallback_client, fallback_provider = get_llm_client_fresh()
        async for ev in _run_with_timeout(fallback_client, fallback_provider):
            yield ev


def _sse(event: StreamEvent) -> str:
    """Format a StreamEvent as an SSE-formatted string."""
    return f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"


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
    async for ev in _stream_llm_tokens(
        GENERATE_SYSTEM_PROMPT,
        user_message,
        parser,
        rate_guard,
    ):
        yield _sse(ev)

    # Step 5: Finalize parser
    for ev in parser.finalize():
        yield _sse(ev)

    # Step 6: Inject theme + validate
    generated_files = dict(parser.files)
    files_with_theme = inject_theme_css(generated_files, theme_id)
    try:
        validated = validate_generated_files(files_with_theme)
    except GenerationValidationError as exc:
        yield _sse(
            StreamEvent(
                event="error",
                data={"message": "; ".join(exc.violations), "code": "validation_error"},
            )
        )
        return

    # Step 7: Build srcdoc and emit done
    srcdoc = build_preview_srcdoc(validated)
    yield _sse(
        StreamEvent(
            event="done",
            data={"files": validated, "srcdoc": srcdoc},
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

    async for ev in _stream_llm_tokens(
        REFINE_SYSTEM_PROMPT,
        user_message,
        parser,
        rate_guard,
    ):
        yield _sse(ev)

    for ev in parser.finalize():
        yield _sse(ev)

    # Merge updated files onto current files
    updated_files = dict(parser.files)
    merged = {**current_files, **updated_files}
    updated_paths = list(updated_files.keys())

    # Re-inject theme.css and validate
    merged_with_theme = inject_theme_css(merged, theme_id)
    try:
        validated = validate_generated_files(merged_with_theme)
    except GenerationValidationError as exc:
        yield _sse(
            StreamEvent(
                event="error",
                data={"message": "; ".join(exc.violations), "code": "validation_error"},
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
