<div align="center">

# CraftiPy

### The agentic AI frontend architect for Python — with or without a backend

**Describe a UI in plain English. Get a complete, production-clean `templates/` + `static/` frontend — optionally wired to your real Flask or FastAPI routes, streamed live, previewed instantly, refined surgically, and exported as a `.zip`. No server disk. No framework bloat. No AI slop.**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Agentic-1C3C3C?style=for-the-badge)](https://www.langchain.com/langgraph)
[![Groq](https://img.shields.io/badge/Groq-Fast%20Inference-F55036?style=for-the-badge)](https://groq.com/)
[![Neon](https://img.shields.io/badge/Neon-PostgreSQL-08063D?style=for-the-badge&logo=neon&logoColor=white)](https://neon.tech/)
![Vanilla JS](https://img.shields.io/badge/Vanilla-HTML%20%7C%20CSS%20%7C%20JS-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black)

[Why CraftiPy](#why-craftipy) • [How It Works](#how-it-works) • [Features](#features) • [Architecture](#architecture) • [Themes](#themes) • [API](#api-reference) • [Quickstart](#quickstart) • [Configuration](#configuration)

</div>

---

> [!NOTE]
> **Project status** — Architecture, contracts, and implementation plan are complete. Build progress is tracked in [`TASKS.md`](TASKS.md).

## Why CraftiPy?

Most AI UI generators give you a pretty mockup that ignores your backend — leaving you to rewrite every form action, `fetch()` call, and field name by hand.

CraftiPy reads your actual Python source, understands your real endpoints, and ships a frontend that already speaks your API. **No backend? No problem** — skip the upload and it still generates a complete, self-contained frontend from your prompt alone.

| The usual AI UI tool | CraftiPy |
| :--- | :--- |
| Disconnected mockups | Wires forms and `fetch()` to your **real routes and schemas** |
| Writes files to server disk | **Zero-disk runtime** — everything lives in RAM and browser memory |
| React / Vue / Tailwind scaffolding | **Vanilla HTML5 + CSS3 + ES6**, enforced by a validator |
| Purple-blue gradients and filler copy | **Four curated anti-slop design systems** |
| "Start over" for one change | **Surgical refinement** that rewrites only what changed |
| `exec()` / `eval()` on uploads | **AST-only parsing** — your `.py` files are never executed |

---

## How It Works

| Step | What happens |
| :---: | :--- |
| **1. Describe** | Write a prompt, pick a theme, and optionally attach Flask/FastAPI `.py` files. |
| **2. Generate** | CraftiPy parses your backend (if provided), streams the UI token-by-token over SSE, and renders it live in a sandboxed iframe. |
| **3. Refine & export** | Request targeted changes, undo anytime, then download the project as an in-memory `.zip`. |

Files never touch server disk: they move from `dict[str, str]` → `io.BytesIO` → SSE → `window.craftFiles` → `<iframe srcdoc>` → browser download.

---

## Features

| | Feature | What it does |
| :---: | :--- | :--- |
| ⚡ | **Zero-flicker SSE streaming** | A stateful parser handles `<<<FILE:path>>>` markers even when split across token boundaries, emitting clean `file_start` / `file_chunk` / `file_end` / `done` events. |
| 🔍 | **AST-first backend wiring** | Extracts routes, HTTP methods, params, and Pydantic schemas from **FastAPI** and **Flask** — safely, across multiple files. |
| 🛡️ | **Sandboxed live preview** | Inlines static assets and Jinja2 `url_for(...)` references into a self-contained `srcdoc` with zero network calls. |
| 🔁 | **Refinement + undo** | Edits emit only changed files, merge onto the current checkpoint, and push snapshots to `window.craftHistory`. |
| 🎨 | **Anti-slop design system** | Four themes, each injected as a ~150-token cheat sheet while the full stylesheet ships in the export. |
| 🔒 | **Production guardrails** | Neon PostgreSQL-backed quotas, Groq rate guarding, path-traversal protection, and vanilla-only output validation. |
| 🧠 | **Prefix-cached prompts** | Fully static `GENERATE` and `REFINE` system prompts maximize Groq prompt-cache hits. |
| 📦 | **True zero-disk export** | The ZIP is built in `io.BytesIO` and streamed straight to the browser. |

---

## Architecture

```mermaid
flowchart TD
    UI["Studio UI (templates/product.html)<br/>Prompt + .py Files + Theme"] -->|"POST /api/generate (multipart)"| API["FastAPI Entry Point (app.py)"]
    MEM["Browser RAM<br/>window.craftFiles + window.craftHistory"] -->|"POST /api/refine (JSON)"| API
    API --> AUTH["Neon PostgreSQL Quota<br/>(src/core/auth.py)"]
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

| Event | Payload | Client behavior (`studio.js`) |
| :--- | :--- | :--- |
| `file_start` | `{"path": "templates/index.html"}` | Registers the file and prepares its buffer |
| `file_chunk` | `{"path": "...", "chunk": "..."}` | Appends live content to `window.craftFiles[path]` |
| `file_end` | `{"path": "..."}` | Marks the file complete in the tree |
| `error` | `{"message": "...", "code": "..."}` | Shows a structured error or `retry-after` notice |
| `done` | `{"files": {...}, "srcdoc": "..."}` | Updates the preview and enables Refine / Undo / `.zip` |

---

## Themes

| Theme ID | Aesthetic | Palette & signature | Best for |
| :--- | :--- | :--- | :--- |
| `editorial_serif` | Editorial print | Warm `#FAF8F5` paper, `#1A1917` ink, hairline rules | Landing pages, blogs, portfolios |
| `swiss_grid` | Swiss International | Monochrome, strict 12-column grid, tabular numerals, one accent | Dashboards, structured forms |
| `tactile_brutalist` | Tactile brutalism | `2px` borders, hard offset shadows, tactile press states | Developer tools, creative utilities |
| `density_console` | High-density IDE | Dark `#0D1117` surface, `1px` borders, semantic status colors | Admin panels, API explorers |

---

## API Reference

| Method | Endpoint | Request | Response |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | — | Landing page with theme showcase |
| `GET` | `/studio` | — | Split-pane Studio UI |
| `POST` | `/api/generate` | `multipart/form-data`: `prompt`, `theme_id`, optional `.py` `files` | `text/event-stream` |
| `POST` | `/api/refine` | JSON: `instruction`, `current_files`, `theme_id`, optional `backend_files` | `text/event-stream` |
| `POST` | `/api/download` | JSON: `files`, `project_name` | `application/zip` from `io.BytesIO` |

---

## Quickstart

**Prerequisites:** Python 3.11+, a [Groq](https://groq.com/) API key, and a [Neon](https://neon.tech/) PostgreSQL project.

```bash
git clone https://github.com/<your-username>/CraftiPy.git
cd CraftiPy
python -m venv .venv
```

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux:**

```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`:

```dotenv
GROQ_API_KEY=your_groq_key
DATABASE_URL=postgresql://user:password@hostname.neon.tech/dbname?sslmode=require
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=craftipy
GROQ_MODEL=llama-3.3-70b-versatile
DAILY_GENERATION_LIMIT=20
MAX_UPLOAD_BYTES=256000
```

Launch:

```bash
uvicorn app:app --reload --port 8000
```

| URL | What you get |
| :--- | :--- |
| `http://localhost:8000` | Landing page + theme showcase |
| `http://localhost:8000/studio` | Studio: prompt, upload, preview, refine, undo, export |

> [!IMPORTANT]
> The app fails fast if a required key is missing. Never commit your real `.env`.

---

## Configuration

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `GROQ_API_KEY` | Yes | — | Groq API key for inference |
| `DATABASE_URL` | Yes | — | Neon PostgreSQL connection string (e.g. `postgresql://user:pass@hostname.neon.tech/dbname?sslmode=require`) |
| `LANGSMITH_API_KEY` | No | — | Enables LangSmith tracing when set |
| `LANGSMITH_PROJECT` | No | `craftipy` | LangSmith project name |
| `GROQ_MODEL` | No | `llama-3.3-70b-versatile` | Model used for generation |
| `DAILY_GENERATION_LIMIT` | No | `20` | Per-user daily generate/refine quota |

---

## Project Structure

<details>
<summary><strong>Expand the full repository tree</strong></summary>

```text
CraftiPy/
├── app.py                        # FastAPI entry point: routes, SSE & ZIP endpoints
├── requirements.txt
├── .env.example
├── src/
│   ├── exception.py              # Domain exception hierarchy
│   ├── utils.py                  # Validation, srcdoc preview & ZIP builder
│   ├── core/
│   │   ├── config.py             # Settings + cached Groq & Neon DB clients
│   │   ├── auth.py               # JWT verification + daily quota
│   │   └── rate_guard.py         # Token estimation, headers & 429 backoff
│   ├── parser/
│   │   └── backend_ast.py        # AST extractor for FastAPI & Flask
│   ├── themes/
│   │   ├── registry.py           # Theme loader & LLM cheat sheets
│   │   └── *.css                 # Four design systems
│   └── agents/
│       ├── crafter.py            # LangGraph generation & refinement
│       ├── prompts.py            # Static prefix-cached prompts
│       └── stream_parser.py      # Stateful file-marker parser
├── templates/
│   ├── home.html                 # Landing page
│   └── product.html              # Split-pane Studio
├── static/
│   ├── css/style.css
│   └── js/
│       ├── animation.js
│       └── studio.js             # SSE client, history, preview & ZIP
├── tests/
│   └── backend_connection.py
└── TASKS.md                      # Phase-by-phase engineering plan
```

</details>

<div align="center">

---

**Built with FastAPI · LangGraph · Groq · Neon PostgreSQL**

<sub>Vanilla HTML, CSS & JavaScript — because good frontends don't need a framework.</sub>

</div>
