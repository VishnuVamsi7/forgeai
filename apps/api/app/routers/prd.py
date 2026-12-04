"""PRD router: versioned PRDs persisted per project.

POST creates the next version (v1 first, then v2, ...). GET returns the
latest version; GET /{version} returns a specific one.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.schemas import PRDRequest
from ..db.models import PRD, Project
from ..db.session import get_db
from ..services.pm import generate_prd
from .common import client_ip
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects/{project_id}/prd", tags=["prd"])


class PRDSummary(BaseModel):
    project_id: str
    prd_id: str
    version: int
    status: str
    product_name: str
    tagline: str
    feature_count: int
    story_count: int
    generated_by: str
    model: str
    fallback_reason: str


class PRDResponse(PRDSummary):
    content: dict


def _summary(project_id: str, prd: PRD) -> PRDSummary:
    content = prd.content or {}
    return PRDSummary(
        project_id=project_id,
        prd_id=prd.id,
        version=prd.version,
        status=prd.status,
        product_name=content.get("product_name", ""),
        tagline=content.get("tagline", ""),
        feature_count=len(content.get("features") or []),
        story_count=len(content.get("user_stories") or []),
        generated_by=content.get("generated_by", ""),
        model=content.get("model", ""),
        fallback_reason=content.get("fallback_reason", ""),
    )


def _response(project_id: str, prd: PRD) -> PRDResponse:
    return PRDResponse(**_summary(project_id, prd).model_dump(),
                       content=prd.content or {})


@router.post("", response_model=PRDSummary, status_code=201)
async def create_prd(project_id: str, request: Request,
                     db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    prd = await generate_prd(PRDRequest(idea=project.idea),
                            client_ip=client_ip(request))
    max_version = db.query(func.max(PRD.version)).filter(
        PRD.project_id == project_id).scalar()
    version = (max_version or 0) + 1
    row = PRD(project_id=project_id, version=version,
              content=prd.model_dump(), status="draft")
    db.add(row)
    db.commit()
    db.refresh(row)
    return _summary(project_id, row)


@router.get("", response_model=PRDResponse)
def get_latest_prd(project_id: str, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    row = (db.query(PRD).filter(PRD.project_id == project.id)
           .order_by(PRD.version.desc()).first())
    if row is None:
        raise HTTPException(status_code=404,
                            detail=f"No PRD exists for project {project_id}")
    return _response(project_id, row)


@router.get("/{version}", response_model=PRDResponse)
def get_prd_version(project_id: str, version: int, db: Session = Depends(get_db)):
    project = get_project_or_404(db, project_id)
    row = (db.query(PRD).filter(PRD.project_id == project.id,
                                PRD.version == version).first())
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"PRD version {version} not found for project {project_id}")
    return _response(project_id, row)
