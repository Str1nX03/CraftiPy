<div align="center">

# CraftiPy

**Agentic AI UI Architect for Python Backends — Zero-Disk, Anti-AI-Slop, Vanilla HTML/CSS/JS**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Agentic-1C3C3C?style=for-the-badge)](https://www.langchain.com/langgraph)
[![Groq](https://img.shields.io/badge/Groq-Fast%20Inference-F55036?style=for-the-badge)](https://groq.com/)
[![Supabase](https://img.shields.io/badge/Supabase-Auth%20%26%20Quota-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](LICENSE)

[Introduction](#what-is-craftipy) • [Approach](#the-craftipy-approach) • [Features](#key-features) • [Workflow](#system-workflow) • [Themes](#anti-ai-slop-themes) • [API](#api-reference) • [Quickstart](#quickstart)

</div>

---

## What is CraftiPy?

**CraftiPy** is an agentic AI frontend architect built specifically for **Python web developers**. Given a natural-language UI prompt—and optionally your **Flask** or **FastAPI** `.py` source files—CraftiPy generates a complete, responsive, production-clean frontend organized strictly into `templates/` and `static/` folders.

Instead of outputting disconnected mockups or heavy JavaScript framework boilerplate, CraftiPy inspects your actual Python backend routes and data models, wires every form and `fetch()` call to your real endpoints, streams the generated codebase into browser memory, and lets you preview, refine, and export the entire project as a `.zip` without ever writing a generated file to server disk.

---

## The CraftiPy Approach

- **Zero-Disk Runtime Architecture**  
  Generated websites **never** touch the server filesystem. All generation and refinement occur strictly in RAM (`dict[str, str]` and `io.BytesIO`), stream over Server-Sent Events (SSE) into browser memory (`window.craftFiles`), render inside `<iframe sandbox="allow-scripts allow-forms" srcdoc="...">`, and download via an in-memory `zipfile.ZipFile`.

- **AST-First Backend Wiring (Zero Code Execution)**  
  Uploaded `.py` files are parsed safely using Python's standard-library `ast` module—never `exec()` or `eval()`. CraftiPy extracts exact HTTP methods, route paths, path/query parameters, and Pydantic `BaseModel` schemas so the generated JavaScript calls your real API contracts.

- **Anti-AI-Slop Vanilla Stack**  
  CraftiPy strictly bans React/Vue/Next scaffolding, Tailwind CDNs, generic purple-blue gradients, and placeholder boilerplate. Every generated site uses clean, semantic HTML5, modern CSS3 custom properties, and vanilla ES6+ JavaScript.

- **Surgical Post-Generation Refinement**  
  Once a UI is generated, you don't start over to tweak it. CraftiPy's `/api/refine` pipeline emits **only** the `<<<FILE:path>>>` blocks that changed, merges them onto your current checkpoint, and pushes snapshots onto `window.craftHistory` for instant client-side undo.

---

## Key Features

### ⚡ Zero-Flicker SSE File Streaming
- Streams LLM output using a custom `<<<FILE:path>>> ... <<<END_FILE>>>` grammar.
- A stateful buffer (`FileStreamParser`) handles markers even when split across arbitrary token boundaries, emitting clean `file_start`, `file_chunk`, `file_end`, and `done` events.
- Live-updates the Studio file tree and code viewer in real time as files are written into `window.craftFiles`.

### 🔍 Static AST Route & Schema Extractor
- Supports both **FastAPI** (`@app.get`, `@router.post`, `APIRouter`, `BaseModel`) and **Flask** (`@app.route`, `@bp.route`, `Blueprint`, HTTP method lists).
- Resolves multi-file uploads (e.g., `app.py` + `schemas.py` + `routes.py`) into a unified `BackendContract` summary injected directly into the LLM context.
- Fails fast with line-accurate `ASTParseError` diagnostics if an uploaded `.py` file contains a syntax error.

### 🛡️ Sandboxed Live `srcdoc` Preview
- Automatically resolves `/static/...` and Jinja2 `url_for('static', ...)` references and inlines CSS/JS into a self-contained HTML `srcdoc` payload.
- Renders inside `<iframe sandbox="allow-scripts allow-forms">` with zero external network dependencies.

### 🔁 Iterative Refinement & Undo Stack
- Refine layout, copy, responsiveness, or interactions from the current UI state without losing existing backend bindings.
- `window.craftHistory` maintains deep-cloned snapshots before each refinement so you can step backward at any time.

### 🎨 Curated Anti-AI-Slop Design System
- Four built-in CSS design systems (`editorial_serif`, `swiss_grid`, `tactile_brutalist`, `density_console`).
- Injects only a **~150-token CSS variable cheat sheet** into the LLM prompt while guaranteeing the full `static/css/theme.css` stylesheet is bundled into the final output.

### 🔒 Production Guardrails & Rate Protection
- **Auth & Quotas**: Supabase JWT verification (`Authorization: Bearer <token>`) paired with per-user daily generation/refinement quotas.
- **Groq Rate Guard**: Pre-flight token estimation, `x-ratelimit-*` header tracking, and async `429` `retry-after` backoff.
- **Prefix-Cached Prompts**: 100% static `GENERATE` and `REFINE` system prompts maximize Groq prompt cache hit rates.
- **Output Validation**: Enforces strict path-traversal checks, restricts output to `templates/` and `static/`, and rejects forbidden framework CDNs.

---

## System Workflow

```mermaid
flowchart TD
    UI["Studio UI (templates/product.html)<br/>Prompt + .py Files + Theme"] -->|"POST /api/generate (multipart)"| API["FastAPI Entry Point (app.py)"]
    MEM["Browser RAM<br/>window.craftFiles + window.craftHistory"] -->|"POST /api/refine (JSON)"| API
    API --> AUTH["Supabase JWT + Daily Quota<br/>(src/core/auth.py)"]
    AUTH --> AST["AST Backend Extractor<br/>(src/parser/backend_ast.py)"]
    AST -->|"BackendContract"| GRAPH["LangGraph Crafter<br/>(src/agents/crafter.py)"]
    GRAPH <-->|"Preflight + x-ratelimit + 429"| RG["Groq Rate Guard<br/>(src/core/rate_guard.py)"]
    GRAPH -->|"Token Stream"| SP["Stateful Stream Parser<br/>(src/agents/stream_parser.py)"]
    SP -->|"SSE: file_start / file_chunk / file_end"| MEM
    GRAPH --> VAL["Theme Injector + Security Validator<br/>(src/utils.py)"]
    VAL -->|"SSE: done (merged files + srcdoc)"| MEM
    MEM --> PREV["Sandboxed iframe srcdoc Preview"]
    MEM -->|"POST /api/download"| ZIP["In-Memory BytesIO .zip"]
```

### SSE Event Contract

| Event | Payload | Client Behavior (`studio.js`) |
| :--- | :--- | :--- |
| `file_start` | `{"path": "templates/index.html"}` | Registers file in tree and prepares buffer |
| `file_chunk` | `{"path": "...", "chunk": "..."}` | Appends content live to `window.craftFiles[path]` & code viewer |
| `file_end` | `{"path": "..."}` | Marks file complete in the file tree |
| `error` | `{"message": "...", "code": "..."}` | Displays structured error / `retry-after` notice |
| `done` | `{"files": {...}, "srcdoc": "..."}` | Updates `<iframe srcdoc>` and enables Refine / Undo / `.zip` |

---

## Anti-AI-Slop Themes

| Theme ID | Aesthetic Direction | Visual Tokens & Characteristics | Best For |
| :--- | :--- | :--- | :--- |
| `editorial_serif` | Editorial Print | Warm paper canvas, crisp ink typography, hairline rules, generous whitespace | SaaS landing pages, blogs, portfolios |
| `swiss_grid` | Swiss International | High-contrast monochrome, strict 12-column CSS Grid, tabular numerals, single accent | Analytics dashboards, structured forms |
| `tactile_brutalist` | Tactile Brutalism | Bold `2px` borders, hard offset shadows, tactile `:active` press states, monospace badges | Developer tools, creative utilities |
| `density_console` | High-Density IDE | Dark obsidian surface, `1px` subtle borders, compact metrics, semantic status colors | Admin panels, API explorers, consoles |

---

## API Reference

| Method | Endpoint | Request | Response |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | — | Renders `templates/home.html` with theme showcase |
| `GET` | `/studio` | — | Renders `templates/product.html` Split-Pane Studio |
| `POST` | `/api/generate` | `multipart/form-data`: `prompt`, `theme_id`, optional `.py` `files` | `text/event-stream` (`file_start`, `file_chunk`, `file_end`, `done`) |
| `POST` | `/api/refine` | `application/json`: `instruction`, `current_files`, `theme_id`, optional `backend_files` | `text/event-stream` (surgical updates + merged `srcdoc`) |
| `POST` | `/api/download` | `application/json`: `files` (`dict[str, str]`), `project_name` | `application/zip` streamed from `io.BytesIO` |

---

## Repository Structure

```text
CraftiPy/
├── app.py                        # FastAPI entry point: static mounts, HTML routes, SSE & ZIP endpoints
├── requirements.txt              # Python dependencies
├── .env.example                  # Environment variable template
├── src/
│   ├── exception.py              # RateLimitExceededError, ASTParseError, GenerationValidationError
│   ├── utils.py                  # validate_generated_files(), build_preview_srcdoc(), create_zip_bytes()
│   ├── core/
│   │   ├── config.py             # Pydantic BaseSettings + @lru_cache Groq & Supabase singletons
│   │   ├── auth.py               # Supabase JWT verification + per-user daily quota check
│   │   └── rate_guard.py         # Token estimator, x-ratelimit-* tracker & 429 retry-after guard
│   ├── parser/
│   │   └── backend_ast.py        # Standard-library AST extractor for FastAPI & Flask routes + schemas
│   ├── themes/
│   │   ├── registry.py           # Theme CSS loader & ~150-token LLM cheat sheets
│   │   ├── editorial_serif.css
│   │   ├── swiss_grid.css
│   │   ├── tactile_brutalist.css
│   │   └── density_console.css
│   └── agents/
│       ├── crafter.py            # LangGraph state/nodes + run_refinement_stream()
│       ├── prompts.py            # 100% static prefix-cached prompts (GENERATE + REFINE)
│       └── stream_parser.py      # Stateful <<<FILE:path>>> buffer -> SSE event emitter
├── templates/
│   ├── home.html                 # CraftiPy landing page & theme showcase
│   └── product.html              # Split-pane Studio UI
└── static/
    ├── css/style.css
    └── js/
        ├── animation.js
        └── studio.js             # SSE consumer, window.craftFiles, window.craftHistory, srcdoc & ZIP
```

---

## Quickstart

### 1. Clone & Create Virtual Environment

```bash
git clone https://github.com/<your-username>/CraftiPy.git
cd CraftiPy
python -m venv .venv
```

### 2. Activate & Install Dependencies

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
```

**macOS / Linux:**
```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 3. Configure `.env`

| Variable | Required | Description |
| :--- | :---: | :--- |
| `GROQ_API_KEY` | Yes | Groq API key for LLM inference |
| `SUPABASE_URL` | Yes | Supabase project URL |
| `SUPABASE_ANON_KEY` | Yes | Supabase public anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Supabase service role key for server-side JWT & quota verification |
| `LANGSMITH_API_KEY` | No | Optional LangSmith tracing key |
| `LANGSMITH_PROJECT` | No | LangSmith project name (default: `craftipy`) |

### 4. Launch the Server

```bash
uvicorn app:app --reload --port 8000
```

- **Landing Page:** `http://localhost:8000`
- **Split-Pane Studio:** `http://localhost:8000/studio`

<div align="center">

---

<sub>MIT License • Built with FastAPI, LangGraph, Groq & Supabase</sub>

</div>
