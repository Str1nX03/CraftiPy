"""CraftiPy FastAPI application — routes, SSE endpoints, and ZIP download."""

import re
import json
from typing import Optional

from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, Response, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from src.core.config import get_settings
from src.exception import (
    CraftiPyError,
    RateLimitExceededError,
    ASTParseError,
    GenerationValidationError,
)
from src.agents.crafter import run_generation_stream, run_refinement_stream
from src.themes.registry import list_themes
from src.utils import validate_generated_files, create_zip_bytes


app = FastAPI(title="CraftiPy")

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# ---------------------------------------------------------------------------
# Exception handlers
# ---------------------------------------------------------------------------

@app.exception_handler(CraftiPyError)
async def craftipy_error_handler(request: Request, exc: CraftiPyError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"message": exc.message, "details": exc.details},
    )


@app.exception_handler(RateLimitExceededError)
async def rate_limit_handler(request: Request, exc: RateLimitExceededError):
    return JSONResponse(
        status_code=429,
        content={"message": exc.message, "details": exc.details},
        headers={"Retry-After": str(exc.retry_after)},
    )


@app.exception_handler(ASTParseError)
async def ast_parse_handler(request: Request, exc: ASTParseError):
    return JSONResponse(
        status_code=422,
        content={"message": exc.message, "details": exc.details},
    )


@app.exception_handler(GenerationValidationError)
async def gen_validation_handler(request: Request, exc: GenerationValidationError):
    return JSONResponse(
        status_code=422,
        content={"message": exc.message, "details": exc.details},
    )


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# HTML routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(
        request, "home.html", {"themes": list_themes()}
    )


@app.get("/studio", response_class=HTMLResponse)
async def studio(request: Request):
    return templates.TemplateResponse(
        request, "product.html", {"themes": list_themes()}
    )


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class RefineRequest(BaseModel):
    instruction: str
    current_files: dict[str, str]
    theme_id: str
    backend_files: Optional[dict[str, str]] = None


class DownloadRequest(BaseModel):
    files: dict[str, str]
    project_name: str = "craftipy-site"


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.post("/api/generate")
async def generate(
    prompt: str = Form(...),
    theme_id: str = Form("swiss_grid"),
    files: list[UploadFile] = File(default=[]),
):
    """Generate a frontend from a prompt + optional backend .py files."""
    if not prompt or not prompt.strip():
        raise HTTPException(status_code=422, detail="prompt is required")

    settings = get_settings()
    backend_files: dict[str, str] = {}

    for upload in files:
        if not upload.filename or not upload.filename.endswith(".py"):
            raise HTTPException(
                status_code=422,
                detail=f"Only .py files allowed, got {upload.filename or '(no name)'}",
            )
        content = await upload.read()
        if len(content) > settings.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=422,
                detail=f"File {upload.filename} exceeds MAX_UPLOAD_BYTES",
            )
        try:
            backend_files[upload.filename] = content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=422,
                detail=f"File {upload.filename} is not valid UTF-8",
            )

    return StreamingResponse(
        run_generation_stream(prompt, theme_id, backend_files),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/refine")
async def refine(req: RefineRequest):
    """Refine an existing frontend surgically."""
    if not req.instruction or not req.instruction.strip():
        raise HTTPException(status_code=422, detail="instruction is required")
    if not req.current_files:
        raise HTTPException(status_code=422, detail="current_files is required")

    return StreamingResponse(
        run_refinement_stream(
            req.instruction,
            req.current_files,
            req.theme_id,
            req.backend_files,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/download")
async def download(req: DownloadRequest):
    """Validate files and return them as an in-memory ZIP download."""
    # Sanitize project_name (strip non-alphanumeric/dash/underscore)
    safe_name = re.sub(r"[^a-zA-Z0-9\-_]", "", req.project_name) or "craftipy-site"

    # Validate files (path safety, anti-slop, entry point)
    validated = validate_generated_files(req.files)

    zip_bytes = create_zip_bytes(validated)

    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}.zip"'
        },
    )
