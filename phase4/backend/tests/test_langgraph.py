"""The gate is a REAL LangGraph StateGraph, not a loop wearing the name.

These tests pin the graph: its nodes/edges, the order nodes execute in,
the conditional edge looping at least once on a flawed build, and the
fallback to the plain loop when LangGraph cannot be imported. They do
not re-test the gate's verdicts — test_gate.py owns those.
"""
import pytest

import app.orchestrator as orch
from app.orchestrator import get_gate_graph, run_gate
from app.schemas import BuildFile, BuildInput
from conftest import flawed_build


def test_graph_has_expected_nodes():
    graph = get_gate_graph().get_graph()
    nodes = set(graph.nodes.keys())
    assert {"run_checks", "apply_patches", "finalize"} <= nodes


def test_graph_conditional_edge_routes_both_ways():
    """run_checks must have edges to BOTH apply_patches (loop) and
    finalize (done) — that is the conditional edge."""
    graph = get_gate_graph().get_graph()
    targets = {(e.source, e.target) for e in graph.edges}
    assert ("run_checks", "apply_patches") in targets
    assert ("run_checks", "finalize") in targets
    assert ("apply_patches", "run_checks") in targets
    assert ("finalize", "__end__") in targets


def test_graph_node_execution_order_loops_on_flawed_build():
    """Streaming the graph on the flawed build must show the loop:
    check -> patch -> check again -> finalize. That is the conditional
    edge firing at least once."""
    graph = get_gate_graph()
    order = []
    for update in graph.stream(orch._initial_state(flawed_build(), 3),
                               stream_mode="updates"):
        order.extend(update.keys())
    assert order == ["run_checks", "apply_patches", "run_checks", "finalize"], order
    run = run_gate(flawed_build(), max_rounds=3)
    assert run.verdict == "SHIP"
    assert [r.round for r in run.rounds] == [1, 2]
    assert run.rounds[0].patched_files, "first round must have patched"
    assert run.rounds[1].findings_closed == 0  # clean verification scan


def test_graph_and_plain_loop_agree():
    """The graph and the fallback loop must produce the same verdicts,
    rounds, and totals on both a shippable and a blocking build."""
    password_build = BuildInput(product_name="Pw", endpoints=[], files=[
        BuildFile(repo="backend", path="main.py", content=(
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "password = request.form['password']\n"
            "db.save(password)\n")),
    ])
    for build_fn in (flawed_build, lambda: password_build):
        graph_run = run_gate(build_fn(), max_rounds=2)
        orch._LANGGRAPH_AVAILABLE = False
        try:
            loop_run = run_gate(build_fn(), max_rounds=2)
        finally:
            orch._LANGGRAPH_AVAILABLE = True
        assert graph_run.verdict == loop_run.verdict
        assert graph_run.rounds == loop_run.rounds
        assert graph_run.findings_closed_total == loop_run.findings_closed_total
        assert graph_run.blockers == loop_run.blockers
        assert graph_run.ship_report == loop_run.ship_report


def test_fallback_plain_loop_when_langgraph_missing(monkeypatch):
    """If LangGraph cannot be imported, run_gate still works via the
    plain loop — same verdict, no exception."""
    monkeypatch.setattr(orch, "_LANGGRAPH_AVAILABLE", False)
    run = run_gate(flawed_build(), max_rounds=3)
    assert run.verdict == "SHIP"
    assert len(run.rounds) == 2
