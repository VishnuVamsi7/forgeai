"""Projects router: create a project from an idea, fetch one by id."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db.models import Project
from ..db.session import get_db

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    idea: str = Field(..., min_length=3, max_length=2000,
                      description="2-line product idea")

    @field_validator("idea")
    @classmethod
    def idea_must_have_content(cls, v: str) -> str:
        # min_length counts whitespace, so "   " would otherwise pass.
        if not v.strip() or len(v.strip()) < 3:
            raise ValueError("idea must contain at least 3 non-whitespace characters")
        return v


class ProjectResponse(BaseModel):
    id: str
    name: str
    idea: str
    share_key: str
    created_at: str


def _derive_name(idea: str) -> str:
    """Same naming as the v1 template PRD: first two words, capitalised."""
    return " ".join(w.capitalize() for w in idea.split()[:2]) or "New Product"


def _to_response(p: Project) -> ProjectResponse:
    return ProjectResponse(
        id=p.id, name=p.name, idea=p.idea, share_key=p.share_key,
        created_at=p.created_at.isoformat(),
    )


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found")
    return project


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(req: ProjectCreate, db: Session = Depends(get_db)):
    project = Project(name=_derive_name(req.idea), idea=req.idea.strip())
    db.add(project)
    db.commit()
    db.refresh(project)
    return _to_response(project)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: str, db: Session = Depends(get_db)):
    return _to_response(get_project_or_404(db, project_id))
