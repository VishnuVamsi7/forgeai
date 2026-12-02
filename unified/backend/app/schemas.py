"""Unified schemas — merges the Phase 1-4 contracts into one API.

Phase 1 PRD -> Phase 2 Design -> Phase 3 Build -> Phase 4 GateRun.
Field names are unchanged from the phase scaffolds so the agent logic
below can be reused verbatim.
"""
from pydantic import BaseModel, Field, field_validator

# ---------------- Phase 1: PRD ----------------


class PRDRequest(BaseModel):
    idea: str = Field(..., min_length=3, max_length=2000,
                      description="2-line product idea")
    platform: str = "Both"  # Web | Mobile | Both
    depth: str = "Standard"  # Quick | Standard | Detailed
    target_users: str | None = None
    constraints: str | None = None

    @field_validator("idea")
    @classmethod
    def idea_must_have_content(cls, v: str) -> str:
        # min_length counts whitespace, so "   " would otherwise pass.
        if not v.strip() or len(v.strip()) < 3:
            raise ValueError("idea must contain at least 3 non-whitespace characters")
        return v


class Persona(BaseModel):
    name: str
    description: str
    goals: list[str] = []
    frustrations: list[str] = []


class Feature(BaseModel):
    title: str
    description: str
    priority: str = "P1"  # P0 | P1 | P2
    effort: str = "M"  # S | M | L


class UserStory(BaseModel):
    id: str
    title: str
    story: str  # As a ... I want ... so that ...
    acceptance_criteria: list[str] = []


class Sprint(BaseModel):
    number: int
    goal: str
    stories: list[str] = []  # story ids


class PRD(BaseModel):
    product_name: str
    tagline: str
    overview: str
    problem_statement: str
    personas: list[Persona] = []
    goals: list[str] = []
    success_metrics: list[str] = []
    features: list[Feature] = []
    user_stories: list[UserStory] = []
    scope: list[str] = []
    non_goals: list[str] = []
    user_flows: list[str] = []
    screens: list[str] = []  # feeds Phase 2 Figma
    tech_considerations: list[str] = []
    data_entities: list[str] = []
    api_outline: list[str] = []  # feeds Phase 3 BE
    risks: list[str] = []
    open_questions: list[str] = []
    sprints: list[Sprint] = []
    generated_by: str = "template"  # groq | gemini | template
    model: str = ""
    # Why the template was used ("" when an LLM answered). Never leave a
    # template result silent — the UI shows this verbatim (Bug 8).
    fallback_reason: str = ""

# ---------------- Phase 2: Design ----------------


class DesignRequest(BaseModel):
    prd: dict = Field(..., description="Phase 1 PRD JSON")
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
    fallback_reason: str = ""  # why the template was used, "" if an LLM answered


class DesignFull(Design):
    """Stage 1 design system + Stage 2 per-screen layouts.

    Generation stays two-stage (system + one call per screen) — do not
    collapse it into one call; a single all-screens call exceeded the
    inference time limit.
    """
    screen_designs: list[ScreenDesign] = []

# ---------------- Phase 3: Codegen ----------------


class BuildRequest(BaseModel):
    prd: dict = Field(..., description="Phase 1 PRD JSON")
    design: dict | None = Field(None, description="Phase 2 design JSON (optional)")


class APIEndpoint(BaseModel):
    method: str  # GET | POST | PUT | DELETE
    path: str  # e.g. /entries/{id}
    summary: str = ""


class APIContract(BaseModel):
    entities: list[str] = []
    endpoints: list[APIEndpoint] = []

    def fn_name(self, ep: "APIEndpoint") -> str:
        """Safe JS/TS function name for an endpoint.

        Rules (Claude Bug 4, tests/test_naming_contract.py):
        - Always a valid identifier: [A-Za-z0-9_], never braces or hyphens.
        - List routes use the plural: GET /entries -> getEntries,
          GET /meal-plans -> getMealPlans, GET /stats/weekly -> getStatsWeekly.
        - Item routes use the singular + ById: GET /entries/{id} ->
          getEntryById; GET /classes/{classId}/students/{studentId} ->
          getClassStudentById. Plurals are never mangled: classes stays
          classes, never "classe".
        """
        from .naming import camel, is_non_resource, plural_slug, singular_slug
        method_map = {"GET": "get", "POST": "create", "PUT": "update",
                      "PATCH": "update", "DELETE": "delete"}
        prefix = method_map.get(ep.method.upper(), "call")
        segments = [p for p in ep.path.strip("/").split("/") if p]
        resources = [s for s in segments if not s.startswith("{")]
        has_param = any(s.startswith("{") for s in segments)
        if not resources:
            return prefix + "Item"

        def part(seg: str, plural: bool) -> str:
            if is_non_resource(seg):
                return camel(seg)
            slug = seg.replace("-", "_")
            return camel(plural_slug(slug) if plural else singular_slug(slug))

        if ep.method.upper() == "GET" and not has_param:
            # List route: plural first resource, rest as-is.
            name = prefix + part(resources[0], plural=True)
            name += "".join(part(s, plural=False) for s in resources[1:])
            return name
        # Item / mutating route: singular of every resource + ById if params.
        name = prefix + "".join(part(s, plural=False) for s in resources)
        if has_param:
            name += "ById"
        return name


class GeneratedFile(BaseModel):
    repo: str  # frontend | backend
    path: str
    content: str


class ContractFinding(BaseModel):
    severity: str  # error | warning
    message: str


class ContractCheck(BaseModel):
    passed: bool
    findings: list[ContractFinding] = []


class Build(BaseModel):
    product_name: str
    contract: APIContract
    frontend_files: list[GeneratedFile] = []
    backend_files: list[GeneratedFile] = []
    check: ContractCheck
    generated_by: str = "template"
    # Code generation is deterministic (template) by design — only the PRD
    # and Design steps call an LLM. Say so; never imply an LLM wrote code.
    fallback_reason: str = ("Code generation is deterministic by design — "
                            "only the PRD and Design steps call an LLM.")

# ---------------- Phase 4: Gate ----------------


class BuildFile(BaseModel):
    repo: str  # frontend | backend
    path: str
    content: str


class BuildInput(BaseModel):
    product_name: str
    files: list[BuildFile] = []
    endpoints: list[dict] = []  # {method, path} from the Phase 3 contract


class ScenarioResult(BaseModel):
    name: str
    kind: str  # general | creative | chaos
    endpoint: str = ""
    status: str  # pass | fail | warn
    detail: str = ""


class SecurityFinding(BaseModel):
    id: str
    severity: str  # high | medium | low
    check: str
    file: str
    detail: str
    gate_blocker: bool = True  # rate limiting is the exception (advisory)


class RoundLog(BaseModel):
    round: int
    qa_pass: int
    qa_fail: int
    qa_warn: int
    findings_closed: int
    patched_files: list[str] = []


class GateRun(BaseModel):
    product_name: str
    verdict: str  # SHIP | BLOCKED
    rounds: list[RoundLog] = []
    findings_closed_total: int = 0
    advisories: list[str] = []
    ship_report: str = ""
    # Remaining blockers when the verdict is BLOCKED (empty on SHIP).
    blockers: list[str] = []


class GateRequest(BaseModel):
    build: BuildInput
    max_rounds: int = Field(3, ge=1, le=5)
