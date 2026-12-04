"""Model tests: all 9 tables create, insert, and FK relationships."""
from datetime import date

from app.db.models import (
    AgentRun, Codegen, Comment, Design, GateRun, PRD, Project, UsageDaily,
    UsageIPDaily,
)
from app.db.session import engine
from sqlalchemy import inspect


def test_all_nine_tables_exist():
    tables = set(inspect(engine).get_table_names())
    assert tables == {
        "projects", "prds", "designs", "codegens",
        "gate_runs", "agent_runs", "comments", "usage_daily",
        "usage_ip_daily",  # Phase D (migration 0002)
    }


def test_project_prd_comment_chain(db):
    project = Project(name="StreakU", idea="StreakU, a habit tracker")
    db.add(project)
    db.commit()
    assert project.id and project.share_key and project.created_at

    prd = PRD(project_id=project.id, version=1,
              content={"product_name": "StreakU", "features": []}, status="draft")
    db.add(prd)
    db.commit()
    assert prd.project.id == project.id
    assert project.prds[0].id == prd.id

    comment = Comment(prd_id=prd.id, section="features[0]",
                      text="Make this P0")
    db.add(comment)
    db.commit()
    assert prd.comments[0].text == "Make this P0"
    assert comment.prd.version == 1


def test_design_codegen_gate_chain(db):
    project = Project(name="MealPlan", idea="Meal planning app")
    db.add(project)
    db.commit()
    design = Design(project_id=project.id, prd_version=1,
                    design_system={"palette": {}}, screens=[{"name": "Home"}])
    db.add(design)
    db.commit()
    codegen = Codegen(project_id=project.id, design_id=design.id,
                      frontend_files=[], backend_files=[],
                      contract_result={"passed": True})
    db.add(codegen)
    db.commit()
    assert codegen.design.id == design.id
    assert design.codegens[0].id == codegen.id

    gate = GateRun(codegen_id=codegen.id, verdict="SHIP", rounds=[], findings=[])
    db.add(gate)
    db.commit()
    assert codegen.gate_runs[0].verdict == "SHIP"
    assert gate.codegen.id == codegen.id


def test_agent_run_and_usage_daily(db):
    project = Project(name="Audit", idea="Audit test")
    db.add(project)
    db.commit()
    run = AgentRun(project_id=project.id, agent="pm",
                   input_summary="idea", output_summary="prd v1",
                   model="template", tokens=0, duration_ms=12)
    db.add(run)
    db.commit()
    assert project.agent_runs[0].agent == "pm"

    usage = UsageDaily(date=date(2026, 12, 3), tokens_used=1234, model_runs=2)
    db.add(usage)
    db.commit()
    fetched = db.get(UsageDaily, date(2026, 12, 3))
    assert fetched.tokens_used == 1234 and fetched.model_runs == 2

    ip_usage = UsageIPDaily(date=date(2026, 12, 3), ip_hash="abcdef123456",
                            tokens_used=500)
    db.add(ip_usage)
    db.commit()
    fetched_ip = db.get(UsageIPDaily, {"date": date(2026, 12, 3),
                                       "ip_hash": "abcdef123456"})
    assert fetched_ip.tokens_used == 500
