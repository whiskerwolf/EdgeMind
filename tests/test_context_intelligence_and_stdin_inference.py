"""
Regression and Feature Tests for Shared Context-Based Adaptive Test Intelligence,
Scalar vs. Array STDIN Input-Format Inference, Dynamic DOM Observer, Deduplication,
and Constraint Validity Enforcement across LeetCode and HackerRank.
"""

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from core.api import app
from core.agents.orchestrator import AgentOrchestrator
from core.agents.provider import MockAgentProvider
from core.agents.schemas import AgentAnalyzeRequest, AgentStepResult
from core.service import analyze_edgemind
from core.test_intelligence.context_intelligence import (
    infer_parameter_context,
    synthesize_context_candidates,
)
from core.test_intelligence.input_format import InputFormatType, classify_input_format
from core.test_intelligence.models import ProblemContext, TestCaseSource


@pytest.fixture
def client():
    return TestClient(app)


def _run_node(js_code: str) -> str:
    proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(f"Node script failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return proc.stdout.strip()


# ==============================================================================
# 1. STDIN Multi-Scalar Baseline-Driven Regression (HackerRank)
# ==============================================================================
def test_baseline_driven_multiple_scalars_preserves_scalar_structure(client):
    payload = {
        "code": "x, y = map(int, input().split())\nprint(x * y)\n",
        "filename": "hackerrank_pair_product.py",
        "problem_context": {
            "platform": "hackerrank",
            "problem_id": "pair-product",
            "title": "Pair Product",
            "input_format": "The first and only line of input contains two space-separated integers X and Y.",
            "constraints": ["1 <= X, Y <= 1000"],
        },
        "test_cases": [{"input_data": {"stdin": "3 7"}, "raw_stdin": "3 7"}],
        "max_candidates": 10,
    }
    resp = client.post("/api/v1/edgemind/analyze", json=payload)
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "SUCCESS"
    assert data["analysis_mode"] == "BASELINE_DRIVEN"
    assert data["baseline_available"] is True
    assert data["input_format"] == InputFormatType.MIXED_STRUCTURED_INPUT.value
    params = [p["name"] for p in data["identified_parameters"]]
    assert params == ["x", "y"]
    for p in data["identified_parameters"]:
        assert p["structure"] == "scalar"
        assert p["param_type"] == "int"
    for r in data["test_intelligence"]["ranked_candidates"]:
        cand = r["candidate"]
        assert isinstance(cand["input_data"]["x"], int)
        assert isinstance(cand["input_data"]["y"], int)
        assert cand["raw_stdin"] is not None
        assert "\n" not in cand["raw_stdin"]


# ==============================================================================
# 2. Context-Based Adaptive Test Intelligence (Mode B Without Samples)
# ==============================================================================
def test_context_based_single_scalar_without_samples_activates_mode_b(client):
    resp = client.post(
        "/api/v1/edgemind/analyze",
        json={
            "code": "n = int(input())\nfor i in range(1, n + 1):\n    print('*' * i)\n",
            "filename": "hackerrank_staircase.py",
            "problem_context": {
                "platform": "hackerrank",
                "problem_id": "staircase",
                "title": "Right Triangle Pattern",
                "description": "Print a right angled triangle of N rows using asterisks.",
                "input_format": "The first and only line of input contains a single integer N.",
                "output_format": "Print N lines forming a right angled triangle.",
                "constraints": ["1 <= N <= 10"],
                "parameters": [],
            },
            "test_cases": [],
            "max_candidates": 8,
        },
    )
    assert resp.status_code == 200
    report = resp.json()
    assert report["status"] == "SUCCESS"
    assert report["analysis_mode"] == "CONTEXT_BASED"
    assert report["baseline_available"] is False
    assert report["input_format"] == InputFormatType.SINGLE_VALUE_STDIN.value
    assert len(report["identified_parameters"]) == 1
    assert report["identified_parameters"][0]["structure"] == "scalar"
    assert report["identified_parameters"][0]["min_value"] == 1
    assert report["identified_parameters"][0]["max_value"] == 10
    ranked = report["test_intelligence"]["ranked_candidates"]
    assert len(ranked) >= 4
    stdin_vals = {r["candidate"]["raw_stdin"] for r in ranked}
    assert "1" in stdin_vals
    assert "10" in stdin_vals
    assert all(r["candidate"]["expected_output"] is None for r in ranked)
    assert all(r["candidate"]["is_expected_output_verified"] is False for r in ranked)


# ==============================================================================
# 3. Context-Only Multiple Scalar Parameters (Never Misclassified as Array)
# ==============================================================================
def test_context_only_multiple_scalars_never_inferred_as_array(client):
    resp = client.post(
        "/api/v1/edgemind/analyze",
        json={
            "code": "x, y = map(int, input().split())\nprint(x * y)\n",
            "filename": "hackerrank_two_scalars.py",
            "problem_context": {
                "platform": "hackerrank",
                "problem_id": "two-scalars",
                "title": "Two Scalars",
                "input_format": "The first and only line of input contains two space-separated integers X and Y.",
                "constraints": ["1 <= X, Y <= 1000"],
                "parameters": [],
            },
            "test_cases": [],
            "max_candidates": 10,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "SUCCESS"
    assert data["analysis_mode"] == "CONTEXT_BASED"
    assert data["input_format"] == InputFormatType.MIXED_STRUCTURED_INPUT.value
    params = data["identified_parameters"]
    assert [p["name"] for p in params] == ["x", "y"]
    assert all(p["structure"] == "scalar" and p["param_type"] == "int" for p in params)
    assert all(p["min_value"] == 1 and p["max_value"] == 1000 for p in params)

    ranked = data["test_intelligence"]["ranked_candidates"]
    assert len(ranked) >= 5
    for r in ranked:
        c = r["candidate"]
        assert isinstance(c["input_data"]["x"], int)
        assert isinstance(c["input_data"]["y"], int)
        assert c["raw_stdin"] is not None
        assert len(c["raw_stdin"].split()) == 2
        assert c["source"] == TestCaseSource.GENERATED_TEST.value
        assert c["expected_output"] is None


def test_context_only_anonymous_input_with_context_scalars():
    fmt = classify_input_format(
        code="print(sum(map(int, input().split())))",
        input_format_text="The only line contains two space-separated integers A and B.",
        constraints=["0 <= A, B <= 500"],
        platform="hackerrank",
    )
    assert fmt == InputFormatType.MIXED_STRUCTURED_INPUT

    report = analyze_edgemind(
        code="print(sum(map(int, input().split())))",
        problem_context={
            "platform": "hackerrank",
            "title": "Pair Sum",
            "input_format": "The only line contains two space-separated integers A and B.",
            "constraints": ["0 <= A, B <= 500"],
        },
        test_cases=[],
        static_only=True,
    )
    assert report["status"] == "SUCCESS"
    assert [p["name"] for p in report["identified_parameters"]] == ["A", "B"]
    assert all(p["structure"] == "scalar" for p in report["identified_parameters"])


# ==============================================================================
# 4. Context-Only Problem With Array Input
# ==============================================================================
def test_context_only_array_input_infers_array_with_length_prefix(client):
    resp = client.post(
        "/api/v1/edgemind/analyze",
        json={
            "code": "n = int(input())\narr = list(map(int, input().split()))\nprint(max(arr))\n",
            "filename": "hackerrank_max_element.py",
            "problem_context": {
                "platform": "hackerrank",
                "problem_id": "max-element",
                "title": "Maximum Element",
                "input_format": "First line contains integer N. Second line contains N space-separated integers.",
                "constraints": ["1 <= N <= 10^5", "-10^9 <= A[i] <= 10^9"],
                "parameters": [],
            },
            "test_cases": [],
            "max_candidates": 8,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "SUCCESS"
    assert data["analysis_mode"] == "CONTEXT_BASED"
    assert data["input_format"] == InputFormatType.ARRAY_WITH_LENGTH_PREFIX.value
    assert any(p["structure"] == "array_1d" for p in data["identified_parameters"])
    ranked = data["test_intelligence"]["ranked_candidates"]
    assert len(ranked) > 0
    assert any("\n" in (r["candidate"].get("raw_stdin") or "") for r in ranked)


# ==============================================================================
# 5. Insufficient Context Does Not Hallucinate Parameters
# ==============================================================================
@pytest.mark.anyio
async def test_insufficient_context_does_not_hallucinate_and_propagates_status(client):
    resp = client.post(
        "/api/v1/edgemind/analyze",
        json={
            "code": "def solve(x):\n    return x\n",
            "filename": "ambiguous.py",
            "problem_context": {"platform": "leetcode", "title": "Mystery Problem"},
            "test_cases": [],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "INSUFFICIENT_CONTEXT"
    assert data["context_completeness"] == "INSUFFICIENT"
    assert data["test_intelligence"]["generated_candidates"] == []

    orch = AgentOrchestrator(
        provider=MockAgentProvider(
            steps=[AgentStepResult(content="Insufficient context for candidate generation.", finish_reason="stop")]
        )
    )
    events = []
    async for name, payload in orch.stream_run(
        AgentAnalyzeRequest(
            code="def solve(x):\n    return x\n",
            filename="ambiguous.py",
            problem_context={"platform": "leetcode", "title": "Mystery Problem"},
            test_cases=[],
        )
    ):
        events.append((name, payload))
    baseline_evt = next(d for n, d in events if n == "baseline_ready")
    completed_evt = next(d for n, d in events if n == "completed")
    assert baseline_evt["context_completeness"] == "INSUFFICIENT"
    assert completed_evt["context_completeness"] == "INSUFFICIENT"


# ==============================================================================
# 6. Dynamic Sample Loading (REFRESH_PROBLEM_INFO & MutationObserver on HackerRank)
# ==============================================================================
def test_dynamic_sample_loading_updates_via_refresh_and_observer_hackerrank():
    out = _run_node("""
    let registeredListener = null;
    let observerCallback = null;
    let samplesLoaded = false;

    global.window = {
      location: {
        href: 'https://www.hackerrank.com/challenges/simple-array-sum/problem',
        hostname: 'www.hackerrank.com',
        pathname: '/challenges/simple-array-sum/problem'
      },
      addEventListener: () => {}
    };
    global.Node = { ELEMENT_NODE: 1 };
    global.MutationObserver = function(cb) {
      observerCallback = cb;
      this.observe = () => {};
    };
    global.chrome = {
      runtime: {
        onMessage: {
          addListener: (fn) => { registeredListener = fn; }
        }
      }
    };

    const samplePre = {
      tagName: 'PRE',
      innerText: '6\\n1 2 3 4 10 11',
      textContent: '6\\n1 2 3 4 10 11',
      querySelector: () => null,
      nextElementSibling: null
    };
    const sampleHeading = {
      tagName: 'H3',
      textContent: 'Sample Input 0',
      closest: () => null,
      querySelector: () => null,
      nextElementSibling: samplePre
    };

    global.document = {
      title: 'Solve Simple Array Sum | HackerRank',
      body: {},
      getElementById: () => null,
      querySelector: (sel) => sel.includes('h1') ? { textContent: 'Simple Array Sum', closest: () => null } : null,
      querySelectorAll: (sel) => (samplesLoaded && sel.includes('h3')) ? [sampleHeading] : []
    };

    require('./extension/edgemind/scripts/content.js');

    let firstResp = null;
    registeredListener({ action: 'GET_PROBLEM_INFO' }, null, (r) => { firstResp = r; });

    samplesLoaded = true;
    let refreshedResp = null;
    registeredListener({ action: 'REFRESH_PROBLEM_INFO' }, null, (r) => { refreshedResp = r; });

    console.log(JSON.stringify({
      hasObserver: typeof observerCallback === 'function',
      firstCount: firstResp.sampleInputs.length,
      refreshedSamples: refreshedResp.sampleInputs
    }));
    """)
    res = json.loads(out)
    assert res["hasObserver"] is True
    assert res["firstCount"] == 0
    assert res["refreshedSamples"] == ["6\n1 2 3 4 10 11"]


# ==============================================================================
# 7. Deduplication and Candidate Validity Enforcement
# ==============================================================================
def test_deduplication_and_constraint_validity_on_multi_scalar():
    ctx = ProblemContext(
        platform="hackerrank",
        title="Pair Product",
        input_format="Single line containing two space-separated integers X and Y.",
        constraints=["1 <= X, Y <= 1000"],
    )
    params, _, completeness = infer_parameter_context(
        "x, y = map(int, input().split())\nprint(x * y)\n",
        ctx,
        test_cases=None,
    )
    assert completeness == "DETECTED"
    selected, ranked, summary = synthesize_context_candidates(
        parameters=params,
        context=ctx,
        spec=None,
        max_candidates=12,
    )
    assert summary["exact_duplicates_removed"] >= 1
    seen = {(c.input_data["x"], c.input_data["y"]) for c in selected}
    assert len(seen) == len(selected)

    for r in ranked:
        cand = r.candidate
        x_val = cand.input_data["x"]
        y_val = cand.input_data["y"]
        assert isinstance(x_val, int) and isinstance(y_val, int)
        if cand.classification == "ROBUSTNESS PROBE":
            assert x_val < 1 or x_val > 1000 or y_val < 1 or y_val > 1000
        assert cand.source == TestCaseSource.GENERATED_TEST
        assert cand.expected_output is None
        assert cand.is_expected_output_verified is False
