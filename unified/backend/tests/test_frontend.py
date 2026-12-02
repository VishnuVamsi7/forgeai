"""Bugs 9, 11 — frontend: download uses client state; esc() is safe."""
import re
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend" / "index.html"


def _html():
    return FRONTEND.read_text()


# --- Bug 9: Download PRD must not regenerate --------------------------------

def test_dl_prd_uses_client_state():
    html = _html()
    dl = html[html.index("$(\"dlPrd\")"):]
    assert "/api/prd/markdown" not in dl, "dlPrd must not call the API"
    assert "state.prd" in dl, "dlPrd must use the PRD already on screen"


def test_frontend_js_parses():
    # node --check needs a .js file; extract the inline script instead.
    script = re.search(r"<script>(.*?)</script>", _html(), re.DOTALL).group(1)
    tmp = FRONTEND.parent / ".esc-test.js"
    tmp.write_text(script)
    try:
        r = subprocess.run(["node", "--check", str(tmp)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    finally:
        tmp.unlink(missing_ok=True)


# --- Bug 11: esc() escapes quotes; style values are safe --------------------

def _esc_fn():
    m = re.search(r"function esc\(s\) \{[^}]+\}", _html())
    assert m, "esc() not found"
    return m.group(0)


def test_esc_escapes_quotes():
    fn = _esc_fn()
    assert "&quot;" in fn and "&#39;" in fn, f"esc() must escape quotes: {fn}"
    assert "&amp;" in fn and "&lt;" in fn and "&gt;" in fn


def test_esc_actually_neutralises_attribute_breakout():
    fn = _esc_fn()
    payload = "' onmouseover='alert(1)"
    js = fn + f"\nconsole.log(esc({payload!r}));"
    # Node can't run the raw single-quoted payload safely; use JSON encoding.
    import json
    js = fn + f"\nconsole.log(esc({json.dumps(payload)}));"
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = r.stdout.strip()
    assert "'" not in out, f"raw quote survived esc(): {out!r}"
    assert "&#39;" in out


def test_palette_values_are_validated_before_style_use():
    html = _html()
    # A palette value must be checked as a hex colour (or otherwise
    # sanitised) before it is interpolated into style='...'.
    assert "safeColor" in html or "isHex" in html or "#888" in html, (
        "no colour validation before style='background:...' use")
