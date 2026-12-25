"""AST-based backend contract extractor for FastAPI and Flask.

Parses uploaded `.py` files using Python's standard-library `ast` module
(never `exec`/`eval`) to extract routes, HTTP methods, path/query params,
and Pydantic/form schemas.
"""

import ast
import re
from typing import Literal

from pydantic import BaseModel

from src.exception import ASTParseError


class FieldSchema(BaseModel):
    """A single field on a Pydantic model or function parameter."""

    name: str
    type_hint: str
    required: bool = True
    default: str | None = None


class EndpointSpec(BaseModel):
    """A single extracted endpoint."""

    method: str
    path: str
    function_name: str
    path_params: list[str]
    query_params: list[FieldSchema]
    body_schema: list[FieldSchema]
    response_hint: str | None = None


class BackendContract(BaseModel):
    """Complete contract extracted from one or more backend files."""

    framework: Literal["fastapi", "flask", "unknown"]
    endpoints: list[EndpointSpec]
    models: dict[str, list[FieldSchema]]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_FASTAPI_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_FLASK_METHOD_DECORATORS = {"route"}


def _resolve_type_hint(annotation: ast.AST | None) -> str:
    """Convert an AST type annotation node to a string representation."""
    if annotation is None:
        return "Any"

    if isinstance(annotation, ast.Name):
        return annotation.id

    if isinstance(annotation, ast.Constant):
        return repr(annotation.value)

    if isinstance(annotation, ast.Subscript):
        value = _resolve_type_hint(annotation.value)
        slice_part = _resolve_type_hint(annotation.slice)
        return f"{value}[{slice_part}]"

    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        left = _resolve_type_hint(annotation.left)
        right = _resolve_type_hint(annotation.right)
        return f"{left} | {right}"

    if isinstance(annotation, ast.Attribute):
        return f"{_resolve_type_hint(annotation.value)}.{annotation.attr}"

    try:
        return ast.unparse(annotation)
    except Exception:
        return "Any"


def _resolve_default(default: ast.AST | None) -> str | None:
    """Convert an AST default value node to a string representation."""
    if default is None:
        return None
    try:
        return ast.unparse(default)
    except Exception:
        if isinstance(default, ast.Constant):
            return repr(default.value)
        return "..."


def _extract_route_params(route: str) -> list[str]:
    """Extract path parameter names from a route string.

    Supports FastAPI style `{item_id}` and Flask style `<int:item_id>` / `<item_id>`.
    """
    params: list[str] = []
    # FastAPI: {item_id}
    for m in re.finditer(r"\{(\w+)\}", route):
        params.append(m.group(1))
    # Flask: <int:item_id> or <item_id>
    for m in re.finditer(r"<(?:[\w.]+:)?(\w+)>", route):
        name = m.group(1)
        if name not in params:
            params.append(name)
    return params


def _strip_route_params(route: str) -> str:
    """Replace path parameter placeholders with bare names for display."""
    route = re.sub(r"\{(\w+)\}", r"{\1}", route)
    route = re.sub(r"<(?:[\w.]+:)?(\w+)>", r"{\1}", route)
    return route


def _decorator_info(decorator: ast.AST) -> tuple[str, str] | None:
    """Extract (method, path) from a decorator AST node.

    Returns None if the decorator is not a recognized route decorator.
    """
    if not isinstance(decorator, ast.Call):
        return None

    func = decorator.func
    method: str | None = None
    path: str | None = None
    methods_from_kw: list[str] | None = None

    # FastAPI: @app.get("/path"), @router.post("/path"), @app.api_route("/path", methods=[...])
    # Flask:   @app.route("/path", methods=["GET"]), @bp.route("/path")
    if isinstance(func, ast.Attribute):
        obj_name = _name_of(func.value)
        attr = func.attr

        # Positional first arg is usually the path
        if decorator.args:
            first = decorator.args[0]
            if isinstance(first, ast.Constant):
                path = first.value
            else:
                try:
                    path = ast.unparse(first)
                except Exception:
                    path = None

        # Keyword `methods=`
        for kw in decorator.keywords:
            if kw.arg == "methods" and isinstance(kw.value, ast.List):
                methods_from_kw = [
                    elt.value
                    for elt in kw.value.elts
                    if isinstance(elt, ast.Constant)
                ]

        # FastAPI method decorators: .get, .post, .put, .patch, .delete, .head, .options
        if attr in _FASTAPI_METHODS:
            method = attr.upper()
        # FastAPI: .api_route(..., methods=[...])
        elif attr == "api_route" and methods_from_kw:
            method = methods_from_kw[0].upper() if methods_from_kw else "GET"
        # Flask: .route(..., methods=["GET"]) or .route(/) defaults to GET
        elif attr == "route":
            method = (methods_from_kw[0].upper() if methods_from_kw else "GET").upper()
        # Flask 2.0+: .get, .post directly on app
        elif attr in _FASTAPI_METHODS:
            method = attr.upper()

        if method and path:
            return (method, path)

    return None


def _name_of(node: ast.AST | None) -> str | None:
    """Get the simple name from an AST node (e.g. `app` from `app.get`)."""
    if isinstance(node, ast.Name):
        return node.id
    return None


def _is_base_model_class(node: ast.ClassDef) -> bool:
    """Check if a class definition inherits from BaseModel."""
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id == "BaseModel":
            return True
        if isinstance(base, ast.Attribute) and base.attr == "BaseModel":
            return True
    return False


def _extract_model_fields(class_node: ast.ClassDef) -> list[FieldSchema]:
    """Extract annotated fields from a BaseModel class body."""
    fields: list[FieldSchema] = []
    for item in class_node.body:
        if isinstance(item, ast.AnnAssign):
            if isinstance(item.target, ast.Name):
                name = item.target.id
                type_hint = _resolve_type_hint(item.annotation)
                default = _resolve_default(item.value)
                required = default is None
                fields.append(
                    FieldSchema(
                        name=name,
                        type_hint=type_hint,
                        required=required,
                        default=default,
                    )
                )
    return fields


# ---------------------------------------------------------------------------
# Main extraction
# ---------------------------------------------------------------------------

def extract_backend_contract(files: dict[str, str]) -> BackendContract:
    """Extract a BackendContract from a dict of {filename: source_code}.

    Args:
        files: Mapping of file path to Python source code.

    Returns:
        BackendContract with discovered endpoints and models.

    Raises:
        ASTParseError: If any `.py` file has a syntax error or is undecodable.
    """
    py_files = {path: src for path, src in files.items() if path.endswith(".py")}

    if not py_files:
        return BackendContract(
            framework="unknown",
            endpoints=[],
            models={},
        )

    # ---- First pass: parse all files, collect BaseModel schemas ----------
    all_models: dict[str, list[FieldSchema]] = {}
    parsed_files: dict[str, ast.Module] = {}

    for path, source in py_files.items():
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as e:
            raise ASTParseError(filename=path, lineno=e.lineno) from e
        except Exception as e:
            raise ASTParseError(filename=path) from e

        parsed_files[path] = tree

        for node in tree.body:
            if isinstance(node, ast.ClassDef) and _is_base_model_class(node):
                all_models[node.name] = _extract_model_fields(node)

    # ---- Track router/blueprint variable -> prefix -----------------------
    router_prefixes: dict[str, str] = {}  # variable name -> URL prefix

    for path, tree in parsed_files.items():
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and isinstance(node.value, ast.Call):
                        call_func = node.value.func
                        call_func_name = _name_of(call_func)
                        prefix = None

                        # APIRouter(prefix="/api")
                        if call_func_name == "APIRouter":
                            for kw in node.value.keywords:
                                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                                    prefix = kw.value.value
                        # Blueprint("api", __name__, url_prefix="/api")
                        elif call_func_name == "Blueprint":
                            for kw in node.value.keywords:
                                if kw.arg == "url_prefix" and isinstance(kw.value, ast.Constant):
                                    prefix = kw.value.value

                        if prefix is not None:
                            router_prefixes[target.id] = prefix

    # ---- Second pass: extract endpoints from decorators ------------------
    endpoints: list[EndpointSpec] = []
    detected_frameworks: set[str] = set()

    for path, tree in parsed_files.items():
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue

            for decorator in node.decorator_list:
                info = _decorator_info(decorator)
                if info is None:
                    continue

                method, raw_path = info

                # Determine framework
                func = decorator.func if isinstance(decorator, ast.Call) else None
                if isinstance(func, ast.Attribute):
                    attr = func.attr
                    if attr in _FASTAPI_METHODS or attr == "api_route":
                        detected_frameworks.add("fastapi")
                    elif attr == "route":
                        detected_frameworks.add("flask")

                # Apply router/blueprint prefix if the decorator's object is a tracked variable
                final_path = raw_path
                if isinstance(func, ast.Attribute):
                    obj_name = _name_of(func.value)
                    if obj_name and obj_name in router_prefixes:
                        prefix = router_prefixes[obj_name]
                        if prefix and not prefix.startswith("/"):
                            prefix = "/" + prefix
                        if raw_path and not raw_path.startswith("/"):
                            raw_path = "/" + raw_path
                        final_path = (prefix.rstrip("/") + raw_path) if prefix else raw_path

                # Extract path parameters from the route
                path_params = _extract_route_params(final_path)
                display_path = _strip_route_params(final_path)

                # Inspect function parameters
                func_args = node.args.args
                # Defaults are right-aligned on node.args.defaults
                num_defaults = len(node.args.defaults)
                defaults_offset = len(func_args) - num_defaults

                query_params: list[FieldSchema] = []
                body_schema: list[FieldSchema] = []

                for idx, arg in enumerate(func_args):
                    arg_name = arg.arg
                    type_hint = _resolve_type_hint(arg.annotation)

                    # Default value: only if this arg has one (right-aligned)
                    default = None
                    default_idx = idx - defaults_offset
                    if default_idx >= 0:
                        default = _resolve_default(node.args.defaults[default_idx])
                    required = default is None

                    # Skip `self` and `cls`
                    if arg_name in ("self", "cls"):
                        continue

                    # If the parameter name is a path param, it's already captured
                    if arg_name in path_params:
                        continue

                    # If the type hint matches a known BaseModel, it's a body schema
                    if type_hint in all_models:
                        body_schema.extend(all_models[type_hint])
                    else:
                        query_params.append(
                            FieldSchema(
                                name=arg_name,
                                type_hint=type_hint,
                                required=required,
                                default=default,
                            )
                        )

                # Response hint from return annotation
                response_hint = _resolve_type_hint(node.returns)

                endpoints.append(
                    EndpointSpec(
                        method=method,
                        path=display_path,
                        function_name=node.name,
                        path_params=path_params,
                        query_params=query_params,
                        body_schema=body_schema,
                        response_hint=response_hint if response_hint != "Any" else None,
                    )
                )

    # ---- Determine overall framework ------------------------------------
    if "fastapi" in detected_frameworks and "flask" in detected_frameworks:
        framework: Literal["fastapi", "flask", "unknown"] = "fastapi"
    elif "fastapi" in detected_frameworks:
        framework = "fastapi"
    elif "flask" in detected_frameworks:
        framework = "flask"
    else:
        framework = "unknown"

    return BackendContract(
        framework=framework,
        endpoints=endpoints,
        models=all_models,
    )


def format_contract_for_prompt(contract: BackendContract) -> str:
    """Produce a compact, token-efficient summary of a BackendContract.

    Example:
        POST /api/todos -> body: {title: str, done: bool = false}
        GET /api/todos/{item_id} -> path: item_id
    """
    lines: list[str] = []

    for ep in contract.endpoints:
        parts: list[str] = [f"{ep.method} {ep.path}"]

        if ep.body_schema:
            fields = ", ".join(
                f"{f.name}: {f.type_hint}" + (f" = {f.default}" if f.default is not None else "")
                for f in ep.body_schema
            )
            parts.append(f"body: {{{fields}}}")

        if ep.path_params:
            parts.append(f"path: {', '.join(ep.path_params)}")

        if ep.query_params:
            fields = ", ".join(
                f"{f.name}: {f.type_hint}" + (f" = {f.default}" if f.default is not None else "")
                for f in ep.query_params
            )
            parts.append(f"query: {{{fields}}}")

        if ep.response_hint:
            parts.append(f"returns: {ep.response_hint}")

        lines.append(" -> ".join(parts))

    if contract.models:
        lines.append("")
        lines.append("Models:")
        for model_name, fields in contract.models.items():
            fields_str = ", ".join(
                f"{f.name}: {f.type_hint}" + (f" = {f.default}" if f.default is not None else "")
                for f in fields
            )
            lines.append(f"  {model_name}: {{{fields_str}}}")

    return "\n".join(lines)
