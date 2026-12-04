"""Frontend static checks: index.html references only files that exist
in apps/web (config.js, src/main.js and everything main.js imports,
transitively), and every JS file under apps/web/src/ parses
(`node --check`)."""
import re
import subprocess
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parents[2] / "web"
SRC = WEB_ROOT / "src"

_IMPORT_RE = re.compile(r"""from\s+["']([^"']+)["']""")
_SRC_RE = re.compile(r"""src=["']([^"']+)["']""")


def _resolve(base: Path, ref: str) -> Path:
    return (base / ref).resolve()


def _collect_js(start: Path) -> set[Path]:
    """All JS files reachable from `start` via relative imports."""
    seen: set[Path] = set()
    queue = [start.resolve()]
    while queue:
        path = queue.pop()
        if path in seen or not path.exists():
            continue
        seen.add(path)
        for ref in _IMPORT_RE.findall(path.read_text()):
            if ref.startswith("."):
                queue.append(_resolve(path.parent, ref))
    return seen


def test_index_html_references_only_existing_files():
    html = (WEB_ROOT / "index.html").read_text()
    refs = _SRC_RE.findall(html)
    assert refs, "index.html references no src files"
    missing = [r for r in refs if not (WEB_ROOT / r).exists()]
    assert not missing, f"index.html references missing files: {missing}"
    # Every JS file the shell pulls in (transitively) must exist too.
    for ref in refs:
        if not ref.endswith(".js"):
            continue
        start = WEB_ROOT / ref
        for js in _collect_js(start):
            assert js.exists(), f"imported file missing: {js}"


def test_all_frontend_js_parses():
    js_files = sorted(SRC.rglob("*.js"))
    assert js_files, "no JS files under apps/web/src/"
    for path in js_files:
        result = subprocess.run(["node", "--check", str(path)],
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, f"node --check failed for {path}:\n{result.stderr}"
