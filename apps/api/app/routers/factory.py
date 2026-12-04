"""Factory router: start / approve / status for the factory graph.

All stage transitions run through the LangGraph factory graph
(``app.graph.factory``); this router only drives it and reads the DB.
Every response returns artifact ids; errors use the uniform shape
via the app's HTTPException handler.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db.models import PRD, Codegen, Design, GateRun
from ..db.session import get_db
from ..graph.factory import (
    get_factory_snapshot,
    resume_factory_run,
    start_factory_run,
)
from .common import client_ip
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects/{project_id}/factory",
                   tags=["factory"])

_IN_PROGRESS = {"awaiting_prd_approval", "awaiting_design_approval",
                "awaiting_ship_approval", "prd_approved", "started",
                "design_approved"}


class ApprovalRequest(BaseModel):
    approved: bool


def _latest_prd(db: Session, project_id: str):
    return (db.query(PRD).filter(PRD.project_id == project_id)
            .order_by(PRD.version.desc()).first())


def _latest_design(db: Session, project_id: str):
    return (db.query(Design).filter(Design.project_id == project_id)
            .order_by(Design.created_at.desc()).first())


def _latest_codegen(db: Session, project_id: str):
    return (db.query(Codegen).filter(Codegen.project_id == project_id)
            .order_by(Codegen.created_at.desc()).first())


def _latest_gate_run(db: Session, codegen_id: str | None):
    if not codegen_id:
        return None
    return (db.query(GateRun).filter(GateRun.codegen_id == codegen_id)
            .order_by(GateRun.created_at.desc()).first())


def _stage_from_db(db: Session, project_id: str) -> str:
    """Stage derivable from the DB alone (fallback when no checkpoint
    exists — e.g. a run that never started)."""
    codegen = _latest_codegen(db, project_id)
    if codegen is not None and _latest_gate_run(db, codegen.id) is not None:
        return "awaiting_ship_approval"
    if codegen is not None:
        return "design_approved"
    if _latest_design(db, project_id) is not None:
        return "awaiting_design_approval"
    prd = _latest_prd(db, project_id)
    if prd is None:
        return "not_started"
    return ("awaiting_prd_approval" if prd.status == "draft"
            else "prd_approved")


@router.post("/start")
async def start_factory(project_id: str, request: Request,
                        db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    snapshot = await get_factory_snapshot(project.id)
    if snapshot and snapshot.get("stage") in _IN_PROGRESS:
        raise HTTPException(
            status_code=409,
            detail=(f"Factory run already in progress for project "
                    f"{project_id} (stage: {snapshot.get('stage')})"))
    state = await start_factory_run(project.id,
                                    client_ip=client_ip(request))
    if state.get("stage") == "failed":
        raise HTTPException(status_code=500,
                            detail=state.get("error") or "Factory run failed")
    prd = _latest_prd(db, project.id)
    if prd is None:
        raise HTTPException(status_code=500,
                            detail="Factory run finished without storing a PRD")
    return {"project_id": project.id,
            "stage": state.get("stage") or "awaiting_prd_approval",
            "prd_id": prd.id, "version": prd.version}


@router.post("/approve-prd")
async def approve_prd(project_id: str, req: ApprovalRequest,
                      request: Request, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    snapshot = await get_factory_snapshot(project.id)
    if not snapshot or snapshot.get("stage") != "awaiting_prd_approval":
        raise HTTPException(
            status_code=409,
            detail=(f"No PRD awaiting approval for project {project_id} "
                    f"(stage: {(snapshot or {}).get('stage', 'not_started')})"))
    # The resume runs the Designer node, which calls the model — so
    # the approving visitor's IP is the budget IP for that call.
    state = await resume_factory_run(project.id, req.approved,
                                     client_ip=client_ip(request))
    if state.get("stage") == "rejected":
        return {"project_id": project.id, "stage": "rejected",
                "prd_id": snapshot.get("prd_id")}
    design = _latest_design(db, project.id)
    if design is None:
        raise HTTPException(status_code=500,
                            detail="Factory run finished without storing a design")
    return {"project_id": project.id,
            "stage": state.get("stage") or "awaiting_design_approval",
            "design_id": design.id,
            "screen_count": len(design.screens or [])}


@router.post("/approve-design")
async def approve_design(project_id: str, req: ApprovalRequest,
                         db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    snapshot = await get_factory_snapshot(project.id)
    if not snapshot or snapshot.get("stage") != "awaiting_design_approval":
        raise HTTPException(
            status_code=409,
            detail=(f"No design awaiting approval for project {project_id} "
                    f"(stage: {(snapshot or {}).get('stage', 'not_started')})"))
    state = await resume_factory_run(project.id, req.approved)
    design = _latest_design(db, project.id)
    if state.get("stage") == "rejected":
        return {"project_id": project.id,
                "stage": "rejected",
                "design_id": design.id if design else snapshot.get("design_id")}
    # Approval runs codegen (FE + BE, parallel) + Team Lead + the gate
    # subgraph, then pauses at the SHIP interrupt.
    codegen = _latest_codegen(db, project.id)
    gate_run = _latest_gate_run(db, codegen.id if codegen else None)
    return {"project_id": project.id,
            "stage": state.get("stage") or "awaiting_ship_approval",
            "design_id": design.id if design else snapshot.get("design_id"),
            "codegen_id": codegen.id if codegen else None,
            "gate_run_id": gate_run.id if gate_run else None,
            "gate_verdict": gate_run.verdict if gate_run else None,
            "fe_file_count": len(codegen.frontend_files or []) if codegen else 0,
            "be_file_count": len(codegen.backend_files or []) if codegen else 0,
            "contract_passed": (codegen.contract_result or {}).get("passed")
                               if codegen else None}


@router.post("/approve-ship")
async def approve_ship(project_id: str, req: ApprovalRequest,
                       db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    snapshot = await get_factory_snapshot(project.id)
    if not snapshot or snapshot.get("stage") != "awaiting_ship_approval":
        raise HTTPException(
            status_code=409,
            detail=(f"No shipped build awaiting approval for project "
                    f"{project_id} "
                    f"(stage: {(snapshot or {}).get('stage', 'not_started')})"))
    state = await resume_factory_run(project.id, req.approved)
    codegen = _latest_codegen(db, project.id)
    gate_run = _latest_gate_run(db, codegen.id if codegen else None)
    return {"project_id": project.id,
            "stage": state.get("stage") or "rejected",
            "codegen_id": codegen.id if codegen else None,
            "gate_run_id": gate_run.id if gate_run else None,
            "gate_verdict": gate_run.verdict if gate_run else None}


@router.get("/status")
async def factory_status(project_id: str, db: Session = Depends(get_db)):
    """Current stage + ids. Reads the checkpoint snapshot and the DB
    only — it never invokes the graph (no agent runs)."""
    project = get_project_or_404(db, project_id)
    snapshot = await get_factory_snapshot(project.id)
    prd = _latest_prd(db, project.id)
    design = _latest_design(db, project.id)
    codegen = _latest_codegen(db, project.id)
    gate_run = _latest_gate_run(db, codegen.id if codegen else None)
    stage = ((snapshot or {}).get("stage")
             or _stage_from_db(db, project.id))
    return {"project_id": project.id,
            "stage": stage,
            "prd_id": (snapshot or {}).get("prd_id") or (prd.id if prd else None),
            "design_id": (snapshot or {}).get("design_id") or (design.id if design else None),
            "codegen_id": (snapshot or {}).get("codegen_id") or (codegen.id if codegen else None),
            "gate_run_id": (snapshot or {}).get("gate_run_id") or (gate_run.id if gate_run else None),
            "gate_verdict": gate_run.verdict if gate_run else None}
