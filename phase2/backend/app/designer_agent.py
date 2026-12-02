"""ForgeAI Phase 2 — UI Designer Agent.

Two-stage generation (do not collapse into one call — a single
all-screens call exceeded the inference time limit):
  Stage 1: design system + screen plan  (generate_design)
  Stage 2: one layout call per screen   (generate_screen)

Model routing ($0 first): Groq gpt-oss-120b -> gpt-oss-20b ->
Gemini Flash free -> template mode (deterministic, from the PRD itself).
"""
import json
import os

import httpx

from .schemas import (
    Design,
    DesignRequest,
    DesignSystem,
    Palette,
    ScreenBlock,
    ScreenDesign,
    ScreenPlan,
    Typography,
)

# Mobile-first web: Web designs start at 375px (single column, thumb-reach
# actions, bottom nav); 768px and 1280px are scale-ups, never the starting point.
MOBILE_FIRST_NOTE = ("Mobile-first: design every screen at 375px first "
                    "(single column, thumb-reach actions, bottom nav), "
                    "then scale up to 768px tablet and 1280px desktop.")

DESIGNER_SYSTEM_PROMPT = """You are the UI Designer agent of ForgeAI, an autonomous
software factory. Given a Phase 1 PRD, design the product's screens.
Return STRICT JSON only.
Stage 1 shape:
{"palette": {"primary": "#hex", "secondary": "#hex", "accent": "#hex",
  "background": "#hex", "surface": "#hex", "text": "#hex", "muted": "#hex"},
 "typography": {"headings": "Font", "body": "Font"},
 "radius": "16px", "spacing": "8px base", "components": ["Primary button", ...],
 "screens": [{"name": str, "route": "/...", "purpose": str,
   "features": ["PRD feature title", ...]}],
 "designer_notes": ["note for the Frontend Dev", ...]}
Rules: 6-8 screens covering every P0 feature; every screen traces to at least
one PRD feature; palette must be one coherent product palette, not generic blue.
Stage 2 (one screen) shape:
{"blocks": [{"kind": "header|hero|cards|list|form|cta|nav|stats",
  "title": str, "content": str}], "navigation": {"tap target": "Destination screen"}}
Rules: 6-7 blocks per screen with REAL content from the PRD (real feature
names, real copy), not lorem ipsum; navigation must cover every CTA on the screen.
"""


def _screens_from_prd(prd: dict) -> list[ScreenPlan]:
    names = prd.get("screens") or ["Home", "Core flow", "Progress", "Settings"]
    features = [f.get("title", "") for f in prd.get("features", [])]
    plans = []
    for i, name in enumerate(names):
        route = "/" + name.lower().replace(" / ", "-").replace(" ", "-")
        plans.append(ScreenPlan(
            name=name, route=route,
            purpose=f"{name} screen for {prd.get('product_name', 'the product')}.",
            features=features[:2] if i == 0 else features[i:i + 1] or features[:1],
        ))
    return plans


def template_design(req: DesignRequest) -> Design:
    """Deterministic fallback from the PRD itself. No key needed."""
    prd = req.prd
    return Design(
        product_name=prd.get("product_name", "New Product"),
        frame=req.frame, style=req.style,
        design_system=DesignSystem(
            palette=Palette(primary="#FF4D24", secondary="#1A1A2E", accent="#FFB800",
                            background="#FFF9F5", surface="#FFFFFF",
                            text="#1A1A2E", muted="#6B7280"),
            typography=Typography(headings="Archivo", body="Inter"),
            components=["Primary button", "Goal card", "Progress ring",
                        "Bottom nav", "Text input", "Streak chip"],
        ),
        screens=_screens_from_prd(prd),
        designer_notes=[
            "Use the primary colour only for the main CTA and streak moments — nowhere else.",
            "Every screen keeps the bottom nav; never hide it behind a modal.",
            "All copy comes from the PRD — do not invent feature names in Phase 3.",
        ],
        generated_by="template", model="template",
    )


def template_screen(design: Design, screen_name: str) -> ScreenDesign:
    plan = next((s for s in design.screens if s.name == screen_name),
                design.screens[0] if design.screens else None)
    name = plan.name if plan else screen_name
    route = plan.route if plan else "/"
    others = [s.name for s in design.screens if s.name != name]
    return ScreenDesign(
        name=name, route=route,
        blocks=[
            ScreenBlock(kind="header", title=name, content=f"{design.product_name} — {name}"),
            ScreenBlock(kind="hero", title="Hero",
                        content=f"Main {name.lower()} content for {design.product_name}."),
            ScreenBlock(kind="cards", title="Cards",
                        content="Cards for: " + ", ".join(plan.features if plan else [])),
            ScreenBlock(kind="stats", title="Progress",
                        content="Streak, totals and this-week progress at a glance."),
            ScreenBlock(kind="cta", title="Primary action",
                        content="One clear primary action, in the primary colour."),
            ScreenBlock(kind="nav", title="Navigation",
                        content="Bottom nav: " + ", ".join(others[:4])),
        ],
        navigation={"Primary action": others[0] if others else name,
                    "Back": "Home" if name != "Home" else name},
    )


async def _call_llm(req: DesignRequest, stage: str, screen_name: str = "") -> dict | None:
    """Shared Groq-then-Gemini caller. Returns parsed JSON or None."""
    key_groq = os.getenv("GROQ_API_KEY")
    user = (f"PRD: {json.dumps(req.prd)[:12000]}\nFrame: {req.frame}\n"
            f"Style: {req.style}\nStage: {stage}\nScreen: {screen_name}")
    if req.frame == "Web":
        user += f"\n{MOBILE_FIRST_NOTE}"
    if key_groq:
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                r = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key_groq}"},
                    json={"model": "openai/gpt-oss-120b",
                          "messages": [{"role": "system", "content": DESIGNER_SYSTEM_PROMPT},
                                       {"role": "user", "content": user}],
                          "temperature": 0.5,
                          "response_format": {"type": "json_object"}},
                )
                r.raise_for_status()
                return json.loads(r.json()["choices"][0]["message"]["content"])
        except Exception:
            pass
    key_gem = os.getenv("GEMINI_API_KEY")
    if key_gem:
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                r = await client.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"gemini-3.8-flash:generateContent?key={key_gem}",
                    json={"contents": [{"parts": [{"text": DESIGNER_SYSTEM_PROMPT + "\n\n" + user}]}],
                         "generationConfig": {"responseMimeType": "application/json"}},
                )
                r.raise_for_status()
                return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except Exception:
            pass
    return None


async def generate_design(req: DesignRequest) -> Design:
    data = await _call_llm(req, "stage1")
    if data:
        try:
            system = DesignSystem(
                palette=data["palette"], typography=data["typography"],
                radius=data.get("radius", "16px"),
                spacing=data.get("spacing", "8px base"),
                components=data.get("components", []))
            return Design(product_name=req.prd.get("product_name", "New Product"),
                          frame=req.frame, style=req.style,
                          design_system=system,
                          screens=[ScreenPlan(**s) for s in data.get("screens", [])],
                          designer_notes=data.get("designer_notes", []),
                          generated_by="groq", model="openai/gpt-oss-120b")
        except Exception:
            pass
    return template_design(req)


async def generate_screen(design: Design, screen_name: str) -> ScreenDesign:
    data = await _call_llm(
        DesignRequest(prd={"product_name": design.product_name}, frame=design.frame,
                      style=design.style),
        "stage2", screen_name)
    if data:
        try:
            return ScreenDesign(name=screen_name,
                                route=next((s.route for s in design.screens
                                            if s.name == screen_name), "/"),
                                blocks=[ScreenBlock(**b) for b in data.get("blocks", [])],
                                navigation=data.get("navigation", {}))
        except Exception:
            pass
    return template_screen(design, screen_name)


def tokens_json(design: Design) -> dict:
    p = design.design_system.palette
    return {"color": {k: {"value": v, "type": "color"} for k, v in p.model_dump().items()},
            "font": {"headings": design.design_system.typography.headings,
                     "body": design.design_system.typography.body},
            "radius": design.design_system.radius,
            "spacing": design.design_system.spacing,
            "breakpoints": [375, 768, 1280],
            "mobile_first": design.frame == "Web"}


def handoff_markdown(design: Design) -> str:
    lines = [f"# {design.product_name} — Figma Handoff", "",
             f"Frame: {design.frame} · Style: {design.style}", "",
             "## Design tokens",
             *[f"- `{k}`: {v}" for k, v in design.design_system.palette.model_dump().items()], "",
             "## Screens"]
    for s in design.screens:
        lines += [f"### {s.name} (`{s.route}`)", s.purpose,
                  "Serves: " + ", ".join(s.features), ""]
    lines += ["## Designer notes",
              *[f"- {n}" for n in design.designer_notes], ""]
    return "\n".join(lines)
