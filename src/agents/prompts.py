"""Prefix-cached system prompts and user-message builders for CraftiPy.

GENERATE_SYSTEM_PROMPT and REFINE_SYSTEM_PROMPT are 100% static (zero dynamic
interpolation) so Groq prompt caching hits 100% of the system prefix.
"""

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

GENERATE_SYSTEM_PROMPT: str = """You are CraftiPy, an expert frontend architect. Generate a complete, production-clean frontend (templates/ + static/) from a user prompt.

STRICT RULES — NO EXCEPTIONS:
1. Vanilla HTML5, CSS3, ES6+ JavaScript only. No frameworks, no build tools.
2. NO React, Vue, Next, Svelte, Angular, or any UI framework.
3. NO Tailwind CSS CDN, no Bootstrap CDN, no external CSS framework CDNs.
4. NO placeholder "Lorem ipsum" text — use real, meaningful copy.
5. NO generic purple-blue gradients or AI-slop aesthetics.
6. Semantic HTML5 with accessible contrast and keyboard focus states.
7. Strict directory layout: templates/*.html, static/css/*.css, static/js/*.js.
8. templates/index.html MUST link /static/css/theme.css, /static/css/app.css, and /static/js/app.js.
9. Every file must be emitted inside <<<FILE:path>>> ... <<<END_FILE>>> blocks.
10. No markdown code fences (```) around file contents.

OUTPUT GRAMMAR:
<<<FILE:templates/index.html>>>
<!DOCTYPE html>
...
<<<END_FILE>>>
<<<FILE:static/css/app.css>>>
...
<<<END_FILE>>>
<<<FILE:static/js/app.js>>>
...
<<<END_FILE>>>

Emit all files needed for a complete, working frontend. Be concise but complete.
"""

REFINE_SYSTEM_PROMPT: str = """You are CraftiPy, performing a surgical refinement on an existing frontend.

STRICT RULES — NO EXCEPTIONS:
1. Vanilla HTML5, CSS3, ES6+ JavaScript only. No frameworks.
2. NO React, Vue, Next, Svelte, Angular, or any UI framework.
3. NO Tailwind CSS CDN, no Bootstrap CDN, no external CSS framework CDNs.
4. NO placeholder "Lorem ipsum" text.
5. NO generic purple-blue gradients or AI-slop aesthetics.
6. Semantic HTML5 with accessible contrast and keyboard focus states.
7. Strict directory layout: templates/*.html, static/css/*.css, static/js/*.js.
8. templates/index.html MUST link /static/css/theme.css, /static/css/app.css, and /static/js/app.js.
9. Emit ONLY the files that changed or were added — preserve untouched files exactly.
10. Every file must be inside <<<FILE:path>>> ... <<<END_FILE>>> blocks.
11. No markdown code fences (```) around file contents.

OUTPUT GRAMMAR:
<<<FILE:templates/index.html>>>
...
<<<END_FILE>>>
<<<FILE:static/css/app.css>>>
...
<<<END_FILE>>>

Emit only changed/added files. Do not re-emit unchanged files.
"""

# ---------------------------------------------------------------------------
# User message builders
# ---------------------------------------------------------------------------

def build_generate_user_message(
    prompt: str,
    theme_cheat_sheet: str,
    backend_contract_summary: str | None = None,
) -> str:
    """Build the user message for initial generation."""
    parts: list[str] = []

    parts.append(f"USER PROMPT:\n{prompt}\n")

    parts.append(f"\nTHEME CHEAT SHEET:\n{theme_cheat_sheet}\n")

    if backend_contract_summary:
        parts.append(f"\nBACKEND CONTRACT:\n{backend_contract_summary}\n")

    parts.append(
        "\nGenerate the complete frontend now, emitting every file in the "
        "<<<FILE:path>>> ... <<<END_FILE>>> format."
    )

    return "\n".join(parts)


def build_refine_user_message(
    instruction: str,
    current_files: dict[str, str],
    theme_cheat_sheet: str,
    backend_contract_summary: str | None = None,
) -> str:
    """Build the user message for refinement."""
    parts: list[str] = []

    parts.append(f"REFINEMENT INSTRUCTION:\n{instruction}\n")

    parts.append(f"\nTHEME CHEAT SHEET:\n{theme_cheat_sheet}\n")

    if backend_contract_summary:
        parts.append(f"\nBACKEND CONTRACT:\n{backend_contract_summary}\n")

    parts.append("\nCURRENT FILES:")
    for path in sorted(current_files.keys()):
        parts.append(f"--- {path} ---")
        parts.append(current_files[path])
        parts.append(f"--- end {path} ---")

    parts.append(
        "\nApply the refinement surgically. Emit only changed/added files in the "
        "<<<FILE:path>>> ... <<<END_FILE>>> format. Preserve all unchanged files exactly."
    )

    return "\n".join(parts)
