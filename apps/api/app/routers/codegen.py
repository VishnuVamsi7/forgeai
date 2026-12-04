"""Codegen + gate router: standalone runs from stored artifacts.

Both endpoints work from what is already in the DB (latest design /
codegen for the project, or the id in the body) — no blobs in the
request — so they serve for testing and re-runs outside the factory
graph. The factory graph runs the same agents / gate subgraph
internally; these endpoints just drive them directly.

- ``POST /api/projects/{id}/codegen`` runs FE Dev + BE Dev (into one
  shared ``codegens`` row) + the Team Lead contract check.
- ``POST /api/projects/{id}/gate`` runs the gate subgraph on the
  stored codegen and persists a ``gate_runs`` row.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..agents.base import AgentContext
from ..agents.be_dev_agent import BEDevAgent, BEDevAgentInput
from ..agents.fe_dev_agent import FEDevAgent, FEDevAgentInput
from ..agents.team_lead_agent import TeamLeadAgent, TeamLeadAgentInput
from ..db.models import Codegen, Design, GateRun
from ..db.session import get_db
from ..graph.gate import run_gate
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects/{project_id}", tags=["codegen"])


class CodegenRequest(BaseModel):
    design_id: str | None = None


class GateRunRequest(BaseModel):
    codegen_id: str | None = None
    max_rounds: int = Field(3, ge=1, le=5)


def _latest_design(db: Session, project_id: str,
                   design_id: str | None = None):
    if design_id:
        design = db.get(Design, design_id)
        if design is None or design.project_id != project_id:
            raise HTTPException(status_code=404,
                                detail=f"Design {design_id} not found")
        return design
    return (db.query(Design).filter(Design.project_id == project_id)
            .order_by(Design.created_at.desc()).first())


def _latest_codegen(db: Session, project_id: str,
                    codegen_id: str | None = None):
    if codegen_id:
        row = db.get(Codegen, codegen_id)
        if row is None or row.project_id != project_id:
            raise HTTPException(status_code=404,
                                detail=f"Codegen {codegen_id} not found")
        return row
    return (db.query(Codegen).filter(Codegen.project_id == project_id)
            .order_by(Codegen.created_at.desc()).first())


def _latest_gate_run(db: Session, codegen_id: str):
    return (db.query(GateRun).filter(GateRun.codegen_id == codegen_id)
            .order_by(GateRun.created_at.desc()).first())


@router.get("/design")
def get_latest_design(project_id: str, db: Session = Depends(get_db)):
    """Latest stored design — what the frontend's design step renders.

    Includes the persisted ``generated_by`` / ``fallback_reason`` so
    the template-mode banner can show the reason verbatim.
    """
    project = get_project_or_404(db, project_id)
    design = _latest_design(db, project.id)
    if design is None:
        raise HTTPException(
            status_code=404,
            detail=f"No design stored for project {project_id}")
    return {"project_id": project.id,
            "design_id": design.id,
            "prd_version": design.prd_version,
            "design_system": design.design_system,
            "screens": design.screens,
            "generated_by": design.generated_by,
            "fallback_reason": design.fallback_reason}


@router.get("/codegen")
def get_latest_codegen(project_id: str, db: Session = Depends(get_db)):
    """Latest stored codegen — file trees + contract result for the
    frontend's code step. No re-run; the factory (or POST /codegen)
    produced these files."""
    project = get_project_or_404(db, project_id)
    codegen = _latest_codegen(db, project.id)
    if codegen is None:
        raise HTTPException(
            status_code=404,
            detail=f"No codegen stored for project {project_id}")
    return {"project_id": project.id,
            "codegen_id": codegen.id,
            "design_id": codegen.design_id,
            "frontend_files": codegen.frontend_files,
            "backend_files": codegen.backend_files,
            "contract_result": codegen.contract_result}


@router.get("/gate")
def get_latest_gate_run(project_id: str, db: Session = Depends(get_db)):
    """Latest stored gate run for the latest codegen — verdict, per-
    round QA counts, and findings for the frontend's gate step."""
    project = get_project_or_404(db, project_id)
    codegen = _latest_codegen(db, project.id)
    if codegen is None:
        raise HTTPException(
            status_code=404,
            detail=f"No codegen stored for project {project_id}")
    row = _latest_gate_run(db, codegen.id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"No gate run stored for project {project_id}")
    return {"project_id": project.id,
            "codegen_id": codegen.id,
            "gate_run_id": row.id,
            "verdict": row.verdict,
            "rounds": row.rounds,
            "findings": row.findings}


@router.post("/codegen")
async def run_codegen_endpoint(project_id: str, req: CodegenRequest,
                               db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    design = _latest_design(db, project.id, req.design_id)
    if design is None:
        raise HTTPException(
            status_code=409,
            detail=f"No design stored for project {project_id} — "
                   f"run the factory (or the design step) first")
    ctx = AgentContext(db=db)
    fe = await FEDevAgent().run_tracked(
        FEDevAgentInput(project_id=project.id, design_id=design.id), ctx)
    be = await BEDevAgent().run_tracked(
        BEDevAgentInput(project_id=project.id, design_id=design.id), ctx)
    team_lead = await TeamLeadAgent().run_tracked(
        TeamLeadAgentInput(project_id=project.id,
                           codegen_id=fe.output.codegen_id), ctx)
    return {"project_id": project.id,
            "design_id": design.id,
            "codegen_id": fe.output.codegen_id,
            "fe_file_count": fe.output.fe_file_count,
            "be_file_count": be.output.be_file_count,
            "contract_passed": team_lead.output.contract_passed,
            "finding_count": team_lead.output.finding_count}


@router.post("/gate")
async def run_gate_endpoint(project_id: str, req: GateRunRequest,
                            db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    codegen = _latest_codegen(db, project.id, req.codegen_id)
    if codegen is None:
        raise HTTPException(
            status_code=409,
            detail=f"No codegen stored for project {project_id} — "
                   f"run codegen first")
    result = await run_gate(project.id, codegen.id,
                            max_rounds=req.max_rounds)
    row = _latest_gate_run(db, codegen.id)
    return {"project_id": project.id,
            "codegen_id": codegen.id,
            "gate_run_id": row.id if row else None,
            "verdict": result.verdict,
            "rounds": [r.model_dump() for r in result.rounds],
            "findings_closed_total": result.findings_closed_total,
            "blockers": result.blockers,
            "ship_report": result.ship_report}
