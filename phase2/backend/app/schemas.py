"""Design contract for ForgeAI Phase 2.

This is the contract Phase 3 (FE Dev) reads. Do not rename fields
without updating Phase 3.
"""
from pydantic import BaseModel, Field


class PRDLibraryItem(BaseModel):
    """A PRD saved in Phase 2's own library (the dropdown).

    Phase 1 and Phase 2 are separate apps/DBs, so a Phase 1 PRD enters here
    via one first paste, then lives in the dropdown (deduped by title).
    """
    id: str
    title: str
    prd: dict
    frame: str = "Mobile"
    source: str = "Phase 1"  # Phase 1 | Sample | Pasted


class DesignRequest(BaseModel):
    prd: dict = Field(..., description="Phase 1 PRD JSON (see phase1/backend/app/schemas.py)")
    frame: str = "Mobile"  # Mobile | Web
    style: str = "Modern"  # Modern | Playful | Minimal | Bold
    # Mobile-first web: base viewport is 375px; 768/1280 are scale-ups.
    breakpoints: list[int] = [375, 768, 1280]


class Palette(BaseModel):
    primary: str
    secondary: str
    accent: str
    background: str
    surface: str
    text: str
    muted: str


class Typography(BaseModel):
    headings: str
    body: str


class DesignSystem(BaseModel):
    palette: Palette
    typography: Typography
    radius: str = "16px"
    spacing: str = "8px base"
    components: list[str] = []


class ScreenBlock(BaseModel):
    kind: str  # header | hero | cards | list | form | cta | nav | stats
    title: str
    content: str


class ScreenPlan(BaseModel):
    name: str
    route: str
    purpose: str
    features: list[str] = []  # PRD feature titles this screen serves


class ScreenDesign(BaseModel):
    name: str
    route: str
    blocks: list[ScreenBlock] = []
    navigation: dict[str, str] = {}  # tap target -> destination screen


class Design(BaseModel):
    product_name: str
    frame: str
    style: str
    design_system: DesignSystem
    screens: list[ScreenPlan] = []
    figma_pages: list[str] = ["Cover", "Design System", "Screens"]
    designer_notes: list[str] = []
    generated_by: str = "template"
    model: str = ""
