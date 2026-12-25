# CraftiPy — Phase-by-Phase Engineering Plan & Task Tracker

> **Architecture Principle — Zero-Disk Runtime:**  
> Generated websites are **never** written to server disk. All initial generation and post-generation refinement operate strictly in RAM (`dict[str, str]` and `io.BytesIO`), stream over SSE into browser memory (`window.craftFiles`), render inside `<iframe sandbox="allow-scripts allow-forms" srcdoc="...">`, and export as an in-memory `.zip`.

---

## Phase 0: Environment, Configuration & Domain Exceptions
**Goal:** Establish project hygiene, environment contracts, typed settings, singleton SDK clients, and domain-specific exception hierarchy.

### 0.1 Environment & Repo Hygiene
- [x] **`.env.example`**: Document all required environment variables without secrets:
  - `NEON_DATABASE_URL=`
  - `NVIDIA_API_KEY=`
  - `GROQ_API_KEY=`
  - `LANGCHAIN_API_KEY=`, `LANGCHAIN_PROJECT=craftipy`, `LANGCHAIN_ENDPOINT=https://api.smith.langchain.com`, `LANGCHAIN_TRACING_V2=true`
  - Optional tuning vars: `GROQ_MODEL=openai/gpt-oss-120b`, `NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`, `DAILY_GENERATION_LIMIT=`, `MAX_UPLOAD_BYTES=`
- [x] **`.gitignore`**: Ignore `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ipynb_checkpoints/`, and OS artifacts (`.DS_Store`, `Thumbs.db`).
- [x] **`requirements.txt`**: Verify pinned/compatible versions for `fastapi`, `uvicorn[standard]`, `jinja2`, `python-multipart`, `langgraph`, `langchain-core`, `langchain-nvidia-ai-endpoints`, `langchain-groq`, `langsmith`, `pydantic`, `pydantic-settings`, `python-dotenv`, `psycopg[binary]`, `pytest`.

### 0.2 Domain Exceptions (`src/exception.py`)
- [x] Implement base exception `CraftiPyError(Exception)` with `message: str`, `status_code: int`, and `details: dict | None = None`.
- [x] Implement `RateLimitExceededError(CraftiPyError)` (HTTP `429`) carrying `retry_after: float` and `limit_type: str` (`"tpm" | "rpm" | "daily_quota"`).
- [x] Implement `ASTParseError(CraftiPyError)` (HTTP `422`) carrying `filename: str` and `lineno: int | None`.
- [x] Implement `GenerationValidationError(CraftiPyError)` (HTTP `422`) carrying `violations: list[str]` (e.g., forbidden frameworks, path traversal, missing entry HTML).

### 0.3 Settings & Singleton Clients (`src/core/config.py`)
- [x] Implement `class Settings(BaseSettings)` using `pydantic_settings.SettingsConfigDict(env_file=".env", extra="ignore")`:
  - Required fields: `GROQ_API_KEY`
  - Optional fields with defaults: `NEON_DATABASE_URL`, `NVIDIA_API_KEY`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT: str = "craftipy"`, `LANGCHAIN_ENDPOINT: str = "https://api.smith.langchain.com"`, `LANGCHAIN_TRACING_V2: str = "true"`, `GROQ_MODEL: str = "openai/gpt-oss-120b"`, `NVIDIA_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"`
- [x] Implement `@lru_cache(maxsize=1) def get_settings() -> Settings`
- [x] Implement `get_llm_client()` (NVIDIA Nemotron primary via `ChatNVIDIA`, `temperature=1`, `top_p=0.95`, `max_completion_tokens=16384`, `seed=42`; no `streaming` kwarg — `.astream()` streams by default) and `get_fallback_client(exclude_provider)` returning `ChatGroq` (`streaming=True`, `temperature=0.2`, `GROQ_API_KEY`) when NVIDIA fails; `get_alternate_groq_client()` retries `openai/gpt-oss-20b` if the configured Groq model is blocked (403)
- [x] **Edge Cases:**
  - Fail fast on startup if required keys are missing or empty.
  - Ensure `LANGCHAIN_TRACING_V2` is only enabled if `LANGCHAIN_API_KEY` is non-empty so local dev without LangSmith does not crash.

### Phase 0 Verification
- [x] Run `python -c "from src.core.config import get_settings; print(get_settings().GROQ_MODEL)"` and confirm clean load from `.env`.
- [x] Confirm `get_settings() is get_settings()` (singleton identity).

---

## Phase 1: LLM Rate Guard
**Goal:** Protect LLM endpoints with pre-flight token estimation, and reactive 429/header tracking. (Auth and daily quota skipped for personal use.)

### 1.1 Token Estimator & Rate Guard (`src/core/rate_guard.py`)
- [x] Implement `def estimate_tokens(text: str) -> int` (conservative heuristic: `max(1, len(text) // 3)` or `ceil(len(text) / 3.5)` to avoid undercounting code/HTML).
- [x] Implement `class RateGuard` (thread/async-safe with `asyncio.Lock`):
  - Track `remaining_requests: int | None`, `remaining_tokens: int | None`, `reset_at: float`.
  - `def update_from_headers(self, headers: Mapping[str, str]) -> None` parsing `x-ratelimit-remaining-requests`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-requests`, `x-ratelimit-reset-tokens`.
  - `async def preflight_check(self, estimated_input_tokens: int) -> None`: if `remaining_tokens` is known and `< estimated_input_tokens`, sleep until `reset_at` (if `< 10s`) or raise `RateLimitExceededError(retry_after=...)`.
  - `async def handle_429(self, retry_after_header: str | None) -> float`: parse `retry-after` and enforce jittered backoff or raise `RateLimitExceededError`.
- [x] **Edge Cases:**
  - Groq header durations can be formatted like `"1m12.5s"` or `"450ms"` or float seconds — write a dedicated `parse_duration_seconds(val: str) -> float` helper.
  - Never block the FastAPI event loop with `time.sleep()`; always use `await asyncio.sleep()`.

### Phase 1 Verification
- [x] Unit test `parse_duration_seconds()` against `"450ms"`, `"12s"`, `"1m5.2s"`, and `"30"`.
- [x] Unit test `RateGuard.preflight_check()` raises `RateLimitExceededError` when `remaining_tokens < estimated_input_tokens` and reset window exceeds threshold.

---

## Phase 2: Backend AST Extractor (`src/parser/backend_ast.py`)
**Goal:** Parse uploaded Flask or FastAPI `.py` files using Python's standard-library `ast` module (never `exec`/`eval`) to extract exact routes, HTTP methods, path/query params, and Pydantic/form schemas.

### 2.1 Data Contracts
- [x] Define Pydantic models:
  - `FieldSchema(name: str, type_hint: str, required: bool = True, default: str | None = None)`
  - `EndpointSpec(method: str, path: str, function_name: str, path_params: list[str], query_params: list[FieldSchema], body_schema: list[FieldSchema], response_hint: str | None = None)`
  - `BackendContract(framework: Literal["fastapi", "flask", "unknown"], endpoints: list[EndpointSpec], models: dict[str, list[FieldSchema]])`

### 2.2 AST Extraction Logic
- [x] Implement `def extract_backend_contract(files: dict[str, str]) -> BackendContract`:
  - Parse each `.py` file with `ast.parse(source, filename=path)`.
  - On `SyntaxError`, raise `ASTParseError(filename=path, lineno=e.lineno)`.
  - First pass: collect `class Foo(BaseModel)` definitions and their annotated fields (`ast.AnnAssign`), resolving `Optional[T]`, `list[T]`, `int`, `str`, `bool`, `float`, and default values.
  - Second pass: inspect `ast.FunctionDef` and `ast.AsyncFunctionDef` decorators:
    - **FastAPI:** `@app.get(...)`, `@router.post(...)`, `@api.put(...)`, `@app.delete(...)`, `@app.patch(...)`, `@app.api_route(..., methods=[...])`.
    - **Flask:** `@app.route(..., methods=[...])`, `@bp.route(...)`, `@app.get(...)` / `@app.post(...)` (Flask 2.0+).
  - Extract path parameters from route strings (both `{id}` and `<int:id>` / `<id>`).
  - Map function parameters to `path_params`, `body_schema` (if type matches a collected `BaseModel`), or `query_params`.
- [x] Implement `def format_contract_for_prompt(contract: BackendContract) -> str`:
  - Produce a compact, token-efficient summary (e.g., `POST /api/todos -> body: {title: str, done: bool = false}`) for injection into the LLM user message.
- [x] **Edge Cases:**
  - Multi-file uploads (`app.py` + `schemas.py` + `routes.py`): collect `BaseModel` schemas across all files before resolving endpoint signatures.
  - Router prefixes (`APIRouter(prefix="/api")` or `Blueprint("api", __name__, url_prefix="/api")`): detect and prepend prefix when `include_router` / `register_blueprint` is present.
  - Non-Python or empty files: skip non-`.py` files cleanly; reject binary/undecodable payloads with `ASTParseError`.

### Phase 2 Verification
- [x] Pytest against a sample FastAPI file (with `BaseModel`, `GET`, `POST`, path param `{item_id}`) and a sample Flask file (`@app.route("/login", methods=["POST"])`).
- [x] Verify `SyntaxError` in uploaded `.py` raises `ASTParseError` with exact `filename` and `lineno`.

---

## Phase 3: Anti-AI-Slop Theme Registry (`src/themes/`)
**Goal:** Provide four opinionated, high-craft CSS design systems (`editorial_serif`, `swiss_grid`, `tactile_brutalist`, `density_console`) with full CSS files and ~150-token LLM variable cheat sheets so generated sites avoid generic Tailwind/gradient slop.

### 3.1 Theme CSS Files
- [x] **`src/themes/editorial_serif.css`**: Warm paper (`#FAF8F5`), ink (`#1A1917`), serif display + clean sans body typography scale, hairline borders, generous editorial spacing, CSS custom properties (`--bg-canvas`, `--bg-surface`, `--text-primary`, `--text-muted`, `--accent`, `--border-hairline`, `--font-display`, `--font-body`, `--radius`, `--space-*`).
- [x] **`src/themes/swiss_grid.css`**: High-contrast monochrome + single vermilion/cobalt accent, strict 12-column CSS Grid helpers, tabular numerals, zero border-radius, crisp 1px rules.
- [x] **`src/themes/tactile_brutalist.css`**: Bold 2px solid borders, hard offset shadows (`4px 4px 0 #111`), high-saturation primary accents, monospace metadata badges, tactile `:active` press states.
- [x] **`src/themes/density_console.css`**: Dark slate/obsidian IDE-grade surface (`#0D1117`), `1px` subtle borders, compact data-dense padding, monospace metrics, status semantic tokens (`--status-ok`, `--status-warn`, `--status-err`).

### 3.2 Theme Registry (`src/themes/registry.py`)
- [x] Define `ThemeSpec(id: str, name: str, description: str, css_filename: str, css_content: str, token_cheat_sheet: str)`.
- [x] Load all 4 CSS files once at import/startup via `Path(__file__).parent` (never on per-request hot path).
- [x] Author a **~150-token** `token_cheat_sheet` per theme listing exact CSS custom properties, utility classes, and typography rules the LLM must use (without wasting context on full CSS).
- [x] Implement:
  - `def get_theme(theme_id: str) -> ThemeSpec` (raises `ValueError` on invalid ID).
  - `def list_themes() -> list[dict[str, str]]` (for rendering theme cards in `home.html` and `product.html`).
  - `def inject_theme_css(files: dict[str, str], theme_id: str) -> dict[str, str]`: guarantees `static/css/theme.css` is present in the in-memory `files` dict even if the LLM omitted or tried to override it.

### Phase 3 Verification
- [x] Verify each `token_cheat_sheet` is under ~200 tokens using `estimate_tokens()`.
- [x] Verify `get_theme()` returns non-empty CSS and valid custom properties for all 4 theme IDs.

---

## Phase 4: In-Memory Validator, Srcdoc Preview & ZIP Packager (`src/utils.py`)
**Goal:** Enforce strict security/stack rules on generated files, assemble a self-contained `srcdoc` HTML string for sandboxed `<iframe>` preview, and package RAM-only ZIP downloads.

### 4.1 File Validation (`validate_generated_files`)
- [x] Implement `def validate_generated_files(files: dict[str, str]) -> dict[str, str]`:
  - Normalize paths (forward slashes, strip leading `./` or `/`).
  - **Path traversal guard:** Reject any path containing `..`, backslashes escaping root, or absolute paths.
  - **Allowed directory/extension guard:** Only permit files under `templates/*.html` or `static/css/*.css`, `static/js/*.js` (and `static/assets/*` if SVG).
  - **Anti-slop / vanilla-only guard:** Reject `<script src="https://cdn.tailwindcss.com"`, React/Vue/Next/Svelte imports (`from 'react'`, `createApp(`), or unrequested external framework CDNs.
  - **Entry point guard:** Require at least `templates/index.html` (or one `.html` file under `templates/`).
  - Raise `GenerationValidationError(violations=...)` if any rule fails.

### 4.2 Sandboxed Preview Builder (`build_preview_srcdoc`)
- [x] Implement `def build_preview_srcdoc(files: dict[str, str], entry_template: str = "templates/index.html") -> str`:
  - Read `entry_template` (fallback to first `templates/*.html` if `index.html` absent).
  - Strip Jinja2 template syntax (`{% extends ... %}`, `{{ url_for('static', filename='...') }}`, `{% block ... %}`) or resolve static `<link href="/static/...">` and `<script src="/static/...">` references into **inlined `<style>` and `<script>` blocks** so `<iframe sandbox="allow-scripts allow-forms" srcdoc="...">` renders with zero network fetches.
  - Inject a lightweight navigation/API-stub interceptor script in preview mode so clicking internal links or submitting forms in `srcdoc` doesn't break the iframe.
  - **Edge Cases:**
    - Handle both `/static/css/theme.css` and `{{ url_for('static', filename='css/theme.css') }}` formats.
    - Ensure `</script>` inside inlined JS is escaped (`<\/script>`) so it doesn't prematurely close the HTML `<script>` tag.

### 4.3 In-Memory ZIP Builder (`create_zip_bytes`)
- [x] Implement `def create_zip_bytes(files: dict[str, str]) -> bytes`:
  - Use `io.BytesIO()` + `zipfile.ZipFile(..., mode="w", compression=zipfile.ZIP_DEFLATED)`.
  - Sort filenames deterministically; write UTF-8 encoded content.
  - Re-run path-safety check before writing into ZIP archive.
  - **Zero-Disk Check:** Confirmed no `tempfile`, `open(..., "w")`, or `os.makedirs` in `src/utils.py`.

### Phase 4 Verification
- [x] Test `validate_generated_files()` rejects `../etc/passwd`, `package.json`, and `cdn.tailwindcss.com`.
- [x] Test `build_preview_srcdoc()` inlines `static/css/theme.css` and `static/js/app.js` into `<style>` / `<script>`.
- [x] Test `create_zip_bytes()` produces a valid ZIP readable by `zipfile.ZipFile(io.BytesIO(data))` with identical file contents.

---

## Phase 5: Prompts, Stateful Stream Parser & LangGraph Crafter (`src/agents/`)
**Goal:** Build prefix-cached prompts, a zero-flicker `<<<FILE:path>>>` stateful SSE parser, and the LangGraph generation + iterative refinement pipeline.

### 5.1 Prefix-Cached Prompts (`src/agents/prompts.py`)
- [x] Define `GENERATE_SYSTEM_PROMPT: str` (100% static — zero dynamic interpolation so Groq prompt caching hits 100% of the system prefix):
  - Enforce vanilla HTML5, CSS3, ES6+ JS only; strict `templates/` and `static/` directory layout.
  - Enforce anti-AI-slop rules (no generic purple-blue gradients, no Tailwind CDN, no placeholder "Lorem ipsum", semantic HTML, accessible contrast, keyboard focus states).
  - Specify exact output grammar:
    ```text
    <<<FILE:templates/index.html>>>
    ...
    <<<END_FILE>>>
    ```
  - Require `templates/index.html` to link `/static/css/theme.css` and `/static/css/app.css` (and `/static/js/app.js`).
- [x] Define `REFINE_SYSTEM_PROMPT: str` (100% static):
  - Instruct the LLM to perform **surgical edits**: emit **only** the `<<<FILE:path>>>` blocks that changed or were added, preserving untouched files and existing backend endpoint bindings.
- [x] Implement `def build_generate_user_message(prompt: str, theme_cheat_sheet: str, backend_contract_summary: str | None) -> str`
- [x] Implement `def build_refine_user_message(instruction: str, current_files: dict[str, str], theme_cheat_sheet: str, backend_contract_summary: str | None) -> str`

### 5.2 Stateful Stream Parser (`src/agents/stream_parser.py`)
- [x] Define SSE event dataclass/TypedDict: `StreamEvent(event: Literal["file_start", "file_chunk", "file_end", "status", "error", "done"], data: dict)`.
- [x] Implement `class FileStreamParser`:
  - Internal `self._buffer: str`, `self._current_file: str | None`, `self.files: dict[str, str]`.
  - `def feed(self, token_chunk: str) -> list[StreamEvent]`:
    - Handle marker tags (`<<<FILE:path>>>` and `<<<END_FILE>>>`) even when **split across arbitrary token boundaries** (e.g., `"<<<FI"` + `"LE:templates/index.html>>>"`).
    - Hold back a trailing partial marker prefix (up to `len("<<<FILE:")` / `len("<<<END_FILE>>>")`) in `self._buffer` until disambiguated so raw marker text never leaks into `file_chunk` events.
    - Accumulate each file's complete content into `self.files[path]`.
  - `def finalize(self) -> list[StreamEvent]`:
    - Flush any remaining buffer; if `_current_file` was left open (truncated stream), emit `file_end` cleanly and flag truncation if needed.
- [x] **Edge Cases:**
  - Multiple files in one chunk.
  - Marker split character-by-character across 10+ chunks.
  - Markdown code fences accidentally emitted around markers (strip leading/trailing ` ```html ` if present inside a file block, or handle gracefully).

### 5.3 LangGraph Crafter & Refinement Stream (`src/agents/crafter.py`)
- [x] Define `class CrafterState(TypedDict)`:
  - `user_prompt: str`
  - `theme_id: str`
  - `backend_files: dict[str, str]`
  - `backend_contract: BackendContract | None`
  - `generated_files: dict[str, str]`
  - `validation_errors: list[str]`
  - `retry_count: int`
- [x] Implement LangGraph nodes & graph for initial generation:
  - `parse_backend_node(state)` -> runs `extract_backend_contract()` if `backend_files` provided.
  - `validate_and_inject_theme_node(state)` -> calls `inject_theme_css()` + `validate_generated_files()`.
  - Conditional edge: if `validation_errors` and `retry_count < 1`, route to a repair pass; otherwise end.
- [x] Implement `async def run_generation_stream(prompt: str, theme_id: str, backend_files: dict[str, str] | None = None) -> AsyncIterator[str]` (yielding SSE-formatted `event: ...\ndata: ...\n\n` strings).
- [x] Implement `async def run_refinement_stream(instruction: str, current_files: dict[str, str], theme_id: str, backend_files: dict[str, str] | None = None) -> AsyncIterator[str]`:
  - Stream surgical `<<<FILE:path>>>` updates from `REFINE_SYSTEM_PROMPT`.
  - Merge updated files onto `copy.deepcopy(current_files)` (`merged = {**current_files, **parsed_updates}`), re-inject `theme.css`, validate merged dict, and emit final `done` event containing `{"files": merged, "updated_paths": list(parsed_updates.keys()), "srcdoc": build_preview_srcdoc(merged)}`.
- [x] **Edge Cases:**
  - Client disconnect (`asyncio.CancelledError`) mid-stream: close LLM stream cleanly without leaking tasks.
  - Empty or unparseable LLM response: emit structured `event: error` SSE event so frontend recovers cleanly.
  - NVIDIA streams reasoning in `reasoning_content`; surface throttled `status` (`kind="thinking"`) events. Idle timeout 60s, first-content/reasoning cap 150s, total cap 480s; empty or reasoning-timeout primary automatically falls back to Groq (then `openai/gpt-oss-20b` if configured Groq model is blocked).
  - Missing/thin `static/js/app.js` triggers a follow-up JS-only generation pass, with built-in vanilla JS interactions as a final fallback.

### Phase 5 Verification
- [x] Unit test `FileStreamParser` with adversarial chunk splits (1-char chunks, split `<<<FILE:` tags, split `<<<END_FILE>>>` tags).
- [x] Unit test surgical merge: refining `static/css/app.css` preserves `templates/index.html` and `static/js/app.js` byte-for-byte.

---

## Phase 6: FastAPI Application & Endpoints (`app.py`)
**Goal:** Wire static mounts, Jinja2 HTML routes, SSE generation/refinement endpoints, and in-memory ZIP download.

### 6.1 App Setup & Routes (`app.py`)
- [x] Initialize `FastAPI(title="CraftiPy")` with `StaticFiles(directory="static")` mounted at `/static` and `Jinja2Templates(directory="templates")`.
- [x] Register exception handlers for `CraftiPyError`, `RateLimitExceededError` (include `Retry-After` header), `ASTParseError`, and `GenerationValidationError`.
- [x] `GET /` -> render `templates/home.html` with `themes=list_themes()`.
- [x] `GET /studio` -> render `templates/product.html` with `themes=list_themes()`.
- [x] `POST /api/generate`:
  - Accept `multipart/form-data` (`prompt`, `theme_id`, `files`).
  - Enforce `MAX_UPLOAD_BYTES` and `.py`-only upload check.
  - No auth or quota (personal use).
  - Return `StreamingResponse(run_generation_stream(...), media_type="text/event-stream", ...)`.
- [x] `POST /api/refine`:
  - Accept JSON body `RefineRequest`.
  - No auth or quota (personal use).
  - Return `StreamingResponse(run_refinement_stream(...), media_type="text/event-stream", ...)`.
- [x] `POST /api/download`:
  - Accept JSON body `DownloadRequest`.
  - Validate files via `validate_generated_files(req.files)`.
  - Return ZIP with sanitized `Content-Disposition` filename.
- [x] **Edge Cases:**
  - Sanitize `project_name` in `Content-Disposition` (strip non-alphanumeric/dash/underscore).
  - Reject empty `prompt` or empty `current_files` on `/api/refine` with `422`.

### Phase 6 Verification
- [x] Use FastAPI `TestClient` to verify `GET /`, `GET /studio`, `POST /api/download` (validating returned ZIP bytes), and `422` on invalid `/api/refine` payload.

---

## Phase 7: CraftiPy Frontend & Studio UI (`templates/` & `static/`)
**Goal:** Build CraftiPy's own anti-AI-slop landing page and split-pane Studio UI with live SSE streaming, undo history, refinement loop, and RAM-only ZIP export.

### 7.1 Landing Page (`templates/home.html`) & Styles (`static/css/style.css`, `static/js/animation.js`)
- [x] Build `templates/home.html`: hero section with typewriter effect, architectural zero-disk explanation, interactive showcase of the 4 anti-slop themes with live hover previews, CTA linking to `/studio`.
- [x] Style `static/css/style.css` with CraftiPy's own high-craft editorial/swiss aesthetic (responsive split-pane layout, accessible contrast, custom scrollbars, clean code viewer, button ripple effects).
- [x] Implement `static/js/animation.js` for subtle entrance/scroll reveals, theme preview transitions with crossfade, typewriter hero headline, and button ripple effects (respecting `prefers-reduced-motion`).

### 7.2 Studio UI (`templates/product.html`) & Client State (`static/js/studio.js`)
- [x] Build `templates/product.html` split-pane workspace:
  - Left Pane: Prompt textarea with Cmd+Enter shortcut, `.py` multi-file drag-and-drop/uploader (showing filenames + sizes), 4-theme selector, "Generate UI" button with Stop, post-generation Refinement input bar, status banner.
  - Right Pane: Toolbar (Preview/Code tabs, live streaming status badge with provider indicator, Download .zip button), full-height landscape iframe preview, code viewer with in-panel live status + model thinking preview, copy button, compact file-tree strip.
- [x] Implement `static/js/studio.js`:
  - `window.craftFiles = {}` and `window.craftHistory = []` (max 15 snapshots).
  - `fetch()` + `ReadableStream` SSE parser consuming `file_start`, `file_chunk`, `file_end`, `status`, `error`, `done`.
  - **Live coding during generation:** stays in Code mode; surfaces throttled `kind="thinking"` reasoning status + live indicator inside the code panel, then updates the code view on every `file_chunk` with auto-scroll.
  - **Auto-preview on done:** when generation finishes, switch from code mode to preview mode and render the final inlined `iframe.srcdoc` filling the whole preview pane.
  - **Mandatory interactions:** prompts require `static/js/app.js`; crafter runs a follow-up generation pass if the model omits it and falls back to built-in vanilla JS interactions if that fails, guaranteeing HTML + CSS + JS.
  - `undoLastRefinement()` (Cmd+Z) and `downloadZip()`.
  - NVIDIA provider fallback status messages.
- [x] Edge Cases:
  - Disable buttons during SSE; AbortController "Stop" button.
  - Handle `429` rate-limit with `retry-after` countdown.
  - Cap `window.craftHistory` at 15 snapshots.
  - Keyboard shortcuts: Cmd+Enter to generate/refine, Cmd+Z to undo.

### Phase 7 Verification
- [ ] Manual browser check: load `/`, navigate to `/studio`, upload a sample `.py` file, trigger generation, inspect `window.craftFiles`, run a refinement, click `Undo`, verify downloaded `.zip` opens cleanly.

---

## Phase 8: Automated Test Suite & Documentation (`tests/backend_connection.py` & `README.md`)
**Goal:** Lock down core invariants with automated `pytest` coverage and finalize developer documentation.

### 8.1 Pytest Suite (`tests/backend_connection.py`)
- [x] **AST Parser Tests:** FastAPI routes + `BaseModel` extraction, Flask `@app.route` extraction, `SyntaxError` -> `ASTParseError`.
- [x] **Stream Parser Tests:** Split-token `<<<FILE:path>>>` and `<<<END_FILE>>>` boundary handling, truncated stream `finalize()`.
- [x] **Surgical Merge & Refinement Tests:** Verify unchanged files are preserved and `theme.css` is re-injected.
- [x] **Validator & ZIP Tests:** Path traversal rejection, Tailwind/React rejection, `build_preview_srcdoc()` inlining, `create_zip_bytes()` round-trip.
- [x] **Live Connectivity Tests (marked `@pytest.mark.integration`):** Verify NVIDIA primary round-trip, Groq fallback round-trip (including automatic `openai/gpt-oss-20b` retry when the configured model is blocked), and Neon PostgreSQL client connectivity when `.env` credentials are present (skip gracefully if unconfigured; deselected by default via `pytest.ini`).
- [x] **Studio Guarantee Tests:** Reasoning `status(kind="thinking")` events, substantive `static/js/app.js` skipping the follow-up pass, and built-in fallback JS when the follow-up returns nothing.

### 8.2 Documentation (`README.md` & `research.ipynb`)
- [x] Write `README.md` covering architecture diagram, Zero-Disk Runtime principle, local setup (`.venv`, `.env`, `uvicorn app:app --reload`), and running `pytest tests/backend_connection.py`.
- [x] Keep `research.ipynb` for any prompt/AST experiments without committing secrets.

### Phase 8 Verification
- [x] Run `pytest tests/backend_connection.py -v` and confirm 100% pass on unit tests (`28 passed, 3 deselected`).
