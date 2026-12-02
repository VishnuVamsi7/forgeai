"""Structural checks over generated code — what the gate actually
verifies. These replace the old substring checks ("get_current_user"
anywhere in the file, any f" anywhere), which passed code that was
demonstrably broken (Claude Bugs 1-3, observation b).

Everything here is still a STATIC check — no generated code is executed
by the gate. The one exception is the boot test in tests/test_gate.py,
which starts the shipped backend for real. Say so wherever the gate's
results are shown; never claim execution the gate did not do.
"""
import ast
import re

from .naming import slugify

_MUTATING_DECORATOR = re.compile(
    r"@(router|app)\.(post|put|delete|patch)\(", re.IGNORECASE)

_SQL_KEYWORDS = r"(SELECT|INSERT|UPDATE|DELETE|DROP|CREATE|ALTER)"


def iter_mutating_decorators(content: str):
    """Yield (method, args, start, end) for mutating route decorators.

    A regex like \\(([^)]*)\\) cannot match these: the args contain
    nested parens (Depends(get_current_user)) — the old code truncated
    the match at the first ')' and then failed to see the dependency
    that was right there (Claude Bug 1, second half). This scans with a
    paren-depth counter instead. (It does not handle parens inside
    string literals in decorator args; generated code never has those.)
    """
    for m in _MUTATING_DECORATOR.finditer(content):
        start = m.end()  # just after the opening '('
        depth, i = 1, start
        while i < len(content) and depth > 0:
            ch = content[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        yield m.group(2).upper(), content[start:i - 1], m.start(), i


_ROUTER_PREFIX = re.compile(r"APIRouter\(\s*prefix\s*=\s*['\"]([^'\"]+)['\"]")


def _norm_route(path: str) -> str:
    # /classes/{classId}/students/{studentId} -> /classes/{id}/students/{id}
    return re.sub(r"\{[^}]+\}", "{id}", path).rstrip("/") or "/"


def mutating_routes_without_auth(files) -> list[tuple[str, str, str]]:
    """[(file, method, full_path)] for mutating route decorators that do
    NOT carry dependencies=[Depends(get_current_user)]. /auth/* routes
    are exempt: signup/login cannot require a token.

    Router prefixes are resolved (APIRouter(prefix='/recipes') + '/' ->
    POST /recipes), so the check matches contract endpoints exactly
    instead of guessing from substrings."""
    out = []
    for f in files:
        if f.repo != "backend" or not f.path.endswith(".py"):
            continue
        prefix = ""
        m = _ROUTER_PREFIX.search(f.content)
        if m:
            prefix = m.group(1).rstrip("/")
        for method, args, _, _ in iter_mutating_decorators(f.content):
            if "/auth" in args:
                continue
            if "Depends(get_current_user)" not in args:
                pm = re.search(r"['\"]([^'\"]+)['\"]", args)
                route = (prefix + pm.group(1)) if pm else prefix
                out.append((f.path, method, _norm_route(route)))
    return out


def compile_failures(files) -> list[tuple[str, str]]:
    """[(file, error)] for backend .py files that do not parse (Bug 3)."""
    out = []
    for f in files:
        if f.repo != "backend" or not f.path.endswith(".py"):
            continue
        try:
            ast.parse(f.content)
        except SyntaxError as e:
            out.append((f.path, f"{e.msg} (line {e.lineno})"))
    return out


def unmounted_routers(files) -> list[str]:
    """Router modules (routers/<mod>.py defining `router = APIRouter`)
    that main.py never mounts with app.include_router (Bug 2)."""
    backend = {f.path: f.content for f in files if f.repo == "backend"}
    main = backend.get("main.py", "")
    out = []
    for path, content in backend.items():
        if not path.startswith("routers/") or not path.endswith(".py"):
            continue
        mod = path[len("routers/"):-len(".py")]
        if "APIRouter" in content and "router" in content:
            if f"include_router({mod}.router)" not in main:
                out.append(mod)
    return out


def list_endpoints_without_limit(build) -> list[str]:
    """GET list endpoints (no {param}) whose handler has no limit.

    A list handler counts as capped only when its own file defines a
    `limit` parameter on a list_* function — a stray "limit" substring
    elsewhere does not count.
    """
    backend = [f for f in build.files if f.repo == "backend"]
    out = []
    for ep in build.endpoints:
        if ep.get("method", "GET").upper() != "GET":
            continue
        path = ep.get("path", "/")
        if "{" in path:
            continue
        seg = path.strip("/").split("/")[0]
        if seg.lower() in {"stats", "me", "auth"}:
            continue  # aggregates (/stats/*) and singletons (/me/*,
                      # /auth/*) return one object, not an unbounded list
        slug = slugify(seg)
        candidates = [f for f in backend
                      if slug in f.content or seg in f.content]
        capped = any(re.search(r"def list_\w+\([^)]*limit", f.content)
                     for f in candidates)
        if not capped:
            out.append(path)
    return out


def has_string_built_sql(text: str) -> bool:
    """True only for REAL string-built SQL (observation b).

    Flags: an f-string containing a SQL keyword; a string literal with a
    SQL keyword concatenated with +; .execute() given an f-string or a
    concatenation. Does NOT flag benign f-strings (f"hello {name}") or
    parameterised queries ("... %s")."""
    if re.search(rf"f['\"][^'\"]*\b{_SQL_KEYWORDS}\b", text, re.IGNORECASE):
        return True
    if re.search(rf"['\"][^'\"]*\b{_SQL_KEYWORDS}\b[^'\"]*['\"]\s*\+",
                 text, re.IGNORECASE):
        return True
    if re.search(rf"\+\s*['\"][^'\"]*\b{_SQL_KEYWORDS}\b", text, re.IGNORECASE):
        return True
    if re.search(r"execute\(\s*f['\"]", text):
        return True
    if re.search(r"execute\([^)]*\+", text):
        return True
    return False
