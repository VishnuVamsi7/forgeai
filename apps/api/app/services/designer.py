"""ForgeAI v2 — UI Designer service (Phase 2 logic).

Ported from v1 ``unified/backend/app/designer_agent.py`` with one
change: imports now come from the v2 single-copy ``core.schemas``
and the v2 shared ``services.llm`` (budget stripped — see llm.py).

Two-stage generation (do not collapse into one call — a single
all-screens call exceeded the inference time limit):
  Stage 1: design system + screen plan  (generate_design)
  Stage 2: one layout call per screen   (generate_screen / generate_full_design)
"""
import json

from ..core.schemas import (
    Design,
    DesignFull,
    DesignRequest,
    DesignSystem,
    Palette,
    ScreenBlock,
    ScreenDesign,
    ScreenPlan,
    Typography,
)
from .llm import llm_json, record_outcome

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


def template_design(req: DesignRequest,
                    fallback_reason: str = "No LLM key configured — template output, "
                                           "not AI-generated.") -> Design:
    """Deterministic fallback from the PRD itself. No key needed.
    The reason is carried on the Design (Bug 8) — never silent."""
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
        fallback_reason=fallback_reason,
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


async def generate_design(req: DesignRequest,
                          client_ip: str | None = None) -> Design:
    """Stage 1: design system + screen plan."""
    user = (f"PRD: {json.dumps(req.prd)[:12000]}\nFrame: {req.frame}\n"
            f"Style: {req.style}\nStage: stage1\nScreen: ")
    if req.frame == "Web":
        user += f"\n{MOBILE_FIRST_NOTE}"
    data, generated_by, model, reason = await llm_json(
        DESIGNER_SYSTEM_PROMPT, user, client_ip=client_ip, endpoint="design")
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
                          generated_by=generated_by, model=model,
                          fallback_reason="")
        except Exception:
            reason = ("The LLM answered but its JSON was not a valid design — "
                      "template output, not AI-generated.")
            record_outcome("template", "template", reason)
    return template_design(req, fallback_reason=reason)


async def generate_screen(design: Design, screen_name: str,
                          client_ip: str | None = None) -> ScreenDesign:
    """Stage 2: one layout call per screen."""
    user = (f"PRD: {json.dumps({'product_name': design.product_name})}\n"
            f"Frame: {design.frame}\nStyle: {design.style}\n"
            f"Stage: stage2\nScreen: {screen_name}")
    if design.frame == "Web":
        user += f"\n{MOBILE_FIRST_NOTE}"
    # Stage 2 calls do not overwrite LAST_CALL (see llm.py).
    data, _, _, _ = await llm_json(DESIGNER_SYSTEM_PROMPT, user, record=False,
                                  client_ip=client_ip, endpoint="design")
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


async def generate_full_design(req: DesignRequest,
                               client_ip: str | None = None) -> DesignFull:
    """Stage 1 then Stage 2 for every screen. Two-stage by design."""
    design = await generate_design(req, client_ip=client_ip)
    screens = [await generate_screen(design, s.name, client_ip=client_ip)
               for s in design.screens]
    return DesignFull(**design.model_dump(), screen_designs=screens)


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
