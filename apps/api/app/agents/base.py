"""Agent base class (ARCHITECTURE_V2.md agent model).

Every agent declares its input/output schemas, runs through
``run_tracked()``, and every run — success or failure — writes an
``agent_runs`` audit row (project_id, agent name, short input/output
summaries, model, tokens, duration_ms). Summaries are short strings,
never full blobs.

Agents communicate through LangGraph state + the DB, never by calling
each other directly. ``run()`` receives the validated input model
(the graph passes ids; the agent loads its inputs from the DB itself).
"""
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db.models import AgentRun
from ..db.session import SessionLocal

_SUMMARY_MAX = 200


def _short(text: str, limit: int = _SUMMARY_MAX) -> str:
    """One-line summary, truncated — never a full blob."""
    text = " ".join(str(text).split())
    return text[:limit]


def _input_summary(input_data: BaseModel) -> str:
    try:
        data = input_data.model_dump()
    except Exception:
        data = {"value": str(input_data)}
    parts = []
    for key in ("project_id", "prd_id", "design_id", "codegen_id", "idea"):
        if data.get(key):
            parts.append(f"{key}={data[key]}")
    return _short(", ".join(parts) or type(input_data).__name__)


@dataclass
class AgentContext:
    """What an agent run needs besides its input: a DB session."""
    db: Session
    client_ip: str | None = None


@dataclass
class AgentResult:
    """What ``Agent.run()`` returns. ``output`` must validate against
    the agent's ``output_schema`` (checked in ``run_tracked``)."""
    output: BaseModel
    model: str = "template"
    tokens: int = 0
    summary: str = ""


class Agent(ABC):
    """Base class for all factory agents."""

    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    tools: list = []

    @abstractmethod
    async def run(self, state: BaseModel, ctx: AgentContext) -> AgentResult:
        """Run the agent. ``state`` is the validated input model
        (``input_schema``); agents load any further inputs from the DB
        via ``ctx.db`` and persist their own artifacts there."""
        raise NotImplementedError

    async def run_tracked(self, state: BaseModel | dict,
                          ctx: AgentContext) -> AgentResult:
        """Validate input, time the run, validate the output, and write
        an ``agent_runs`` row on EVERY run — success or failure.
        Re-raises the agent's exception after logging it."""
        if isinstance(state, dict):
            validated = self.input_schema.model_validate(state)
        else:
            validated = state
        project_id = str(getattr(validated, "project_id", "") or "")
        input_summary = _input_summary(validated)
        started = time.monotonic()
        model = ""
        tokens = 0
        try:
            result = await self.run(validated, ctx)
            model, tokens = result.model, result.tokens
            if isinstance(result.output, dict):
                output = self.output_schema.model_validate(result.output)
                result = AgentResult(output=output, model=model,
                                     tokens=tokens, summary=result.summary)
            elif not isinstance(result.output, self.output_schema):
                raise TypeError(
                    f"{self.name}: output is {type(result.output).__name__}, "
                    f"expected {self.output_schema.__name__}")
            output_summary = _short(result.summary or
                                    f"{self.name} completed")
            self._write_run(project_id, input_summary, output_summary,
                            model, tokens, started)
            return result
        except Exception as exc:
            self._write_run(project_id, input_summary,
                            _short(f"FAILED: {type(exc).__name__}: {exc}"),
                            model, tokens, started)
            raise

    def _write_run(self, project_id: str, input_summary: str,
                   output_summary: str, model: str, tokens: int,
                   started: float) -> None:
        """Audit row via its own session, so it is written even when
        the agent's session failed or rolled back."""
        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        try:
            with SessionLocal() as db:
                db.add(AgentRun(
                    project_id=project_id, agent=self.name,
                    input_summary=input_summary,
                    output_summary=output_summary,
                    model=model, tokens=int(tokens or 0),
                    duration_ms=duration_ms))
                db.commit()
        except Exception:
            # The audit log must never break the run itself.
            pass
