"""FE Dev — generates the Next.js frontend repo from contract + design.

One page per screen, typed api.ts, tokens CSS from the Phase 2 palette.
All API calls go through api.ts and must match the shared contract.
"""
from .schemas import APIContract, GeneratedFile


def _tokens_css(design: dict | None) -> str:
    palette = (design or {}).get("design_system", {}).get("palette", {}) or {}
    primary = palette.get("primary", "#FF4D24")
    background = palette.get("background", "#FFF9F5")
    text = palette.get("text", "#1A1A2E")
    return (":root {\n"
            f"  --primary: {primary};\n"
            f"  --background: {background};\n"
            f"  --text: {text};\n"
            "}\n"
            "body { background: var(--background); color: var(--text); "
            "font-family: Inter, system-ui, sans-serif; margin: 0; }\n"
            ".btn-primary { background: var(--primary); color: #fff; "
            "border: 0; border-radius: 12px; padding: 12px 20px; }\n")


def _api_ts(contract: APIContract) -> str:
    import re
    lines = ['const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";',
             "",
             "async function req<T>(path: string, init?: RequestInit): Promise<T> {",
             "  const r = await fetch(`${BASE}${path}`, "
             "{ ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } });",
             "  if (!r.ok) throw new Error(`${init?.method ?? 'GET'} ${path} -> ${r.status}`);",
             "  return r.json() as Promise<T>;",
             "}", ""]
    emitted: set[str] = set()
    for ep in contract.endpoints:
        fn = contract.fn_name(ep)
        if fn in emitted:
            # Two contract endpoints must never emit the same export
            # (Bug 4: PUT + PATCH used to emit updateRecipeById twice).
            continue
        emitted.add(fn)
        # Bug 6: EVERY {param} becomes ${param} — not only {id}. A literal
        # "{classId}" in a fetch path would call a URL with braces in it.
        params = re.findall(r"\{(\w+)\}", ep.path)
        path = re.sub(r"\{(\w+)\}", r"${\1}", ep.path)
        pargs = ", ".join(f"{p}: string" for p in params)
        if ep.method == "GET":
            lines.append(f"export const {fn} = ({pargs}) => "
                         f"req(`{path}`);")
        elif ep.method == "POST":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'POST', body: JSON.stringify(body) }});")
        elif ep.method == "PUT":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'PUT', body: JSON.stringify(body) }});")
        elif ep.method == "DELETE":
            lines.append(f"export const {fn} = ({pargs}) => "
                         f"req(`{path}`, {{ method: 'DELETE' }});")
    return "\n".join(lines) + "\n"


def generate_frontend(prd: dict, design: dict | None, contract: APIContract) -> list[GeneratedFile]:
    name = prd.get("product_name", "app").lower().replace(" ", "-")
    screens = (design or {}).get("screens") or [{"name": s} for s in prd.get("screens", ["Home"])]
    files = [
        GeneratedFile(repo="frontend", path="package.json",
                      content='{\n  "name": "%s-frontend",\n  "private": true,\n'
                              '  "scripts": { "dev": "next dev", "build": "next build" },\n'
                              '  "dependencies": { "next": "15.0.0", "react": "19.0.0" }\n}\n' % name),
        GeneratedFile(repo="frontend", path="src/lib/api.ts", content=_api_ts(contract)),
        GeneratedFile(repo="frontend", path="src/app/globals.css", content=_tokens_css(design)),
        GeneratedFile(repo="frontend", path="src/app/page.tsx",
                      content="export default function Home() {\n"
                              f"  return <main><h1>{prd.get('product_name', 'App')}</h1></main>;\n}}\n"),
    ]
    for s in screens:
        screen_name = s.get("name", "Screen") if isinstance(s, dict) else str(s)
        slug = screen_name.lower().replace(" / ", "-").replace(" ", "-")
        files.append(GeneratedFile(
            repo="frontend", path=f"src/app/{slug}/page.tsx",
            content="export default function Page() {\n"
                    f"  return <main><h1>{screen_name}</h1></main>;\n}}\n"))
    return files
