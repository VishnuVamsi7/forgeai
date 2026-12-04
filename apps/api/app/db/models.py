"""SQLAlchemy models — the v2 data model (ARCHITECTURE_V2.md).

JSON columns use ``sa.JSON`` (works on SQLite and Postgres) — never
Postgres-only types like JSONB, so the same models run locally on
SQLite and later on Neon Postgres. Primary keys are UUID strings
(``str(uuid4())``), which are portable across both backends.
"""
import secrets
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON, Date, DateTime, ForeignKey, Integer, String, Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


def _new_share_key() -> str:
    return secrets.token_urlsafe(24)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    idea: Mapped[str] = mapped_column(Text, nullable=False)
    share_key: Mapped[str] = mapped_column(String(64), nullable=False,
                                           unique=True, index=True,
                                           default=_new_share_key)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    prds: Mapped[list["PRD"]] = relationship("PRD", back_populates="project",
                                             cascade="all, delete-orphan")
    designs: Mapped[list["Design"]] = relationship("Design", back_populates="project",
                                                   cascade="all, delete-orphan")
    codegens: Mapped[list["Codegen"]] = relationship("Codegen", back_populates="project",
                                                     cascade="all, delete-orphan")
    agent_runs: Mapped[list["AgentRun"]] = relationship("AgentRun", back_populates="project",
                                                        cascade="all, delete-orphan")


class PRD(Base):
    __tablename__ = "prds"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    project_id: Mapped[str] = mapped_column(String(36),
                                            ForeignKey("projects.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="prds")
    comments: Mapped[list["Comment"]] = relationship("Comment", back_populates="prd",
                                                     cascade="all, delete-orphan")


class Design(Base):
    __tablename__ = "designs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    project_id: Mapped[str] = mapped_column(String(36),
                                            ForeignKey("projects.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    prd_version: Mapped[int] = mapped_column(Integer, nullable=False)
    design_system: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    screens: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Honest provenance for the frontend's template-mode banner (added
    # in Phase D, migration 0002): which model answered, if any, and
    # why the template was used when none did.
    generated_by: Mapped[str] = mapped_column(String(100), nullable=False,
                                              default="template")
    fallback_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="designs")
    codegens: Mapped[list["Codegen"]] = relationship("Codegen", back_populates="design")


class Codegen(Base):
    __tablename__ = "codegens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    project_id: Mapped[str] = mapped_column(String(36),
                                            ForeignKey("projects.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    design_id: Mapped[str | None] = mapped_column(String(36),
                                                  ForeignKey("designs.id", ondelete="SET NULL"),
                                                  nullable=True)
    frontend_files: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    backend_files: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    contract_result: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="codegens")
    design: Mapped["Design | None"] = relationship("Design", back_populates="codegens")
    gate_runs: Mapped[list["GateRun"]] = relationship("GateRun", back_populates="codegen",
                                                      cascade="all, delete-orphan")


class GateRun(Base):
    __tablename__ = "gate_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    codegen_id: Mapped[str] = mapped_column(String(36),
                                            ForeignKey("codegens.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    verdict: Mapped[str] = mapped_column(String(20), nullable=False)
    rounds: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    findings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    codegen: Mapped["Codegen"] = relationship("Codegen", back_populates="gate_runs")


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    project_id: Mapped[str] = mapped_column(String(36),
                                            ForeignKey("projects.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    agent: Mapped[str] = mapped_column(String(50), nullable=False)
    input_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    output_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="agent_runs")


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    prd_id: Mapped[str] = mapped_column(String(36),
                                        ForeignKey("prds.id", ondelete="CASCADE"),
                                        nullable=False, index=True)
    # Section / sentence reference within the PRD version (backlog item 1).
    section: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 nullable=False, default=_utcnow)

    prd: Mapped["PRD"] = relationship("PRD", back_populates="comments")


class UsageDaily(Base):
    __tablename__ = "usage_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class UsageIPDaily(Base):
    """Per-visitor daily usage, keyed by hashed IP (never raw).

    Added in Phase D (migration 0002): the ARCHITECTURE_V2.md table
    list predates the per-IP requirement, which v1 already enforced
    in memory. Same cap semantics as the global ``usage_daily`` row,
    one row per (UTC date, ip_hash).
    """

    __tablename__ = "usage_ip_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    ip_hash: Mapped[str] = mapped_column(String(12), primary_key=True)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
