"""
Tests for Fast Path Adaptive Test Intelligence & Progressive SSE Streaming.

Covers:
1. Fast-path activation on baseline-driven problems (single LLM round, 0 redundant tool schemas).
2. Compact structured output merging, constraint validation, smart deduplication, and UNVERIFIED provenance.
3. Complex/deep mode preservation of multi-step tool orchestration.
4. Bounded timeout graceful fallback returning full deterministic gaps & ranked candidates.
5. Progressive SSE event order (`baseline_ready` -> `gaps_detected` -> `candidates_generated` -> `ranking_completed`).
"""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from core.agents.orchestrator import AgentOrchestrator
from core.agents.provider import LiveAgentProvider, MockAgentProvider
from core.agents.schemas import (
    AgentAnalyzeRequest,
    AgentStatus,
    AgentStepResult,
    FastEdgeCaseSynthesis,
    ToolCall,
)
from core.api import app
from core.routes.agent import get_agent_orchestrator


SAMPLE_CODE = """class Solution:
    def twoSum(self, nums: list[int], target: int) -> list[int]:
        seen = {}
        for i, x in enumerate(nums):
            diff = target - x
            if diff in seen:
                return [seen[diff], i]
            seen[x] = i
        return []
"""

SAMPLE_CONTEXT = {
    "platform": "leetcode",
    "problem_id": "two-sum",
    "title": "Two Sum",
    "constraints": [
        "2 <= nums.length <= 10^4",
        "-10^9 <= nums[i] <= 10^9",
        "-10^9 <= target <= 10^9",
    ],
    "parameters": ["nums", "target"],
}

SAMPLE_TESTS = [
    {"input_data": {"nums": [2, 7, 11, 15], "target": 9}, "expected_output": "[0, 1]"},
    {"input_data": {"nums": [3, 2, 4], "target": 6}, "expected_output": "[1, 2]"},
    {"input_data": {"nums": [3, 3], "target": 6}, "expected_output": "[0, 1]"},
]


def _parse_sse(raw_text: str):
    events = []
    for block in raw_text.strip().split("\n\n"):
        lines = [ln for ln in block.splitlines() if ln and not ln.startswith(":")]
        if not lines:
            continue
        evt = None
        data = None
        for ln in lines:
            if ln.startswith("event:"):
                evt = ln.split(":", 1)[1].strip()
            elif ln.startswith("data:"):
                data = json.loads(ln.split(":", 1)[1].strip())
        if evt is not None:
            events.append({"event": evt, "data": data})
    return events


@pytest.mark.anyio
async def test_fast_path_single_llm_call_and_candidate_merge_with_dedup():
    """Verify fast path executes 1 LLM call with 0 tool schemas and merges valid unique AI candidates safely."""
    compact_json = FastEdgeCaseSynthesis(
        summary="Hash map O(n) scan handles baseline inputs; test duplicates, zero pairs, and invalid bounds.",
        priority_risks=[
            "Duplicate complement index ordering",
            "Target unreachable / no-solution return",
        ],
        additional_candidates=[
            # Novel valid candidate -> MUST be merged with expected_output=None / UNVERIFIED
            {
                "name": "No Matching Pair Return Empty",
                "input_json": json.dumps({"nums": [1, 4, 9], "target": 100}),
                "targeted_gap": "NO_SOLUTION_CASE",
                "reason": "Exercises empty-list fallback when no complement exists.",
                "validity": "VALID",
                "expected_output": "UNVERIFIED",
            },
            # Exact duplicate of baseline example -> MUST be deduplicated out
            {
                "name": "Duplicate Baseline Case",
                "input_json": json.dumps({"nums": [2, 7, 11, 15], "target": 9}),
                "targeted_gap": "DUPLICATE_BASELINE",
                "reason": "Duplicates baseline sample.",
                "validity": "VALID",
                "expected_output": "UNVERIFIED",
            },
            # Constraint violation (len < 2) -> MUST be filtered out
            {
                "name": "Single Element Out Of Bounds",
                "input_json": json.dumps({"nums": [5], "target": 5}),
                "targeted_gap": "INVALID_PROBE",
                "reason": "Violates minimum length 2.",
                "validity": "PROBE_OUT_OF_BOUNDS",
                "expected_output": "UNVERIFIED",
            },
        ],
    ).model_dump_json()

    provider = MockAgentProvider(
        steps=[
            AgentStepResult(
                content=compact_json,
                finish_reason="stop",
            )
        ]
    )
    orchestrator = AgentOrchestrator(provider=provider)
    req = AgentAnalyzeRequest(
        code=SAMPLE_CODE,
        filename="leetcode_solution.py",
        problem_context=SAMPLE_CONTEXT,
        test_cases=SAMPLE_TESTS,
        max_candidates=10,
    )

    res = await orchestrator.run(req)

    assert res.status == AgentStatus.SUCCESS.value
    assert res.execution_mode == "AI_AGENT"
    assert res.ai_reasoning_performed is True
    assert res.iterations == 1
    assert len(provider.call_history) == 1
    assert provider.call_history[0]["tools"] == []
    assert provider.call_history[0]["response_schema"] == "FastEdgeCaseSynthesis"
    assert provider.call_history[0]["max_tokens"] is not None
    assert "Priority Risks:" in res.final_summary

    ranked = res.test_intelligence["ranked_candidates"]
    merged_ids = [r["candidate"]["id"] for r in ranked]
    assert "gen-ai-no-matching-pair-return-empty" in merged_ids
    assert "gen-ai-duplicate-baseline-case" not in merged_ids
    assert "gen-ai-single-element-out-of-bounds" not in merged_ids

    # Strictly enforce unverified provenance for AI-merged candidates
    for r in ranked:
        c = r["candidate"]
        assert c["source"] == "GENERATED_TEST"
        assert c["expected_output"] is None


@pytest.mark.anyio
async def test_fast_path_bypassed_in_deep_mode_preserving_multistep_tools():
    """Verify deep/disabled fast_path preserves standard multi-step tool schemas."""
    provider = MockAgentProvider(
        steps=[
            AgentStepResult(
                tool_calls=[
                    ToolCall(
                        name="parse_problem_constraints",
                        arguments={"raw_constraints": ["2 <= nums.length <= 10^4"]},
                    )
                ],
                finish_reason="tool_calls",
            ),
            AgentStepResult(content="Deep mode complete.", finish_reason="stop"),
        ]
    )
    orchestrator = AgentOrchestrator(provider=provider)
    req = AgentAnalyzeRequest(
        code=SAMPLE_CODE,
        filename="leetcode_solution.py",
        problem_context=SAMPLE_CONTEXT,
        test_cases=SAMPLE_TESTS,
        fast_path=False,
        mode="deep",
    )

    res = await orchestrator.run(req)
    assert res.iterations == 2
    assert len(res.tool_executions) == 1
    assert len(provider.call_history[0]["tools"]) == 8
    assert "Deep mode complete." in res.final_summary


@pytest.mark.anyio
async def test_fast_path_timeout_returns_deterministic_results_gracefully():
    """Verify slow/timed-out AI provider returns full deterministic gaps & ranked candidates safely."""
    def slow_or_timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated slow provider timeout", request=request)

    provider = LiveAgentProvider(
        api_key="sk-test-timeout",
        transport=httpx.MockTransport(slow_or_timeout_handler),
    )
    orchestrator = AgentOrchestrator(provider=provider)
    req = AgentAnalyzeRequest(
        code=SAMPLE_CODE,
        filename="leetcode_solution.py",
        problem_context=SAMPLE_CONTEXT,
        test_cases=SAMPLE_TESTS,
        max_candidates=10,
    )

    res = await orchestrator.run(req)
    assert res.status == AgentStatus.PROVIDER_ERROR.value
    assert res.execution_mode == "DEGRADED_STATIC"
    assert len(res.test_intelligence["coverage_gaps"]) == 9
    assert len(res.test_intelligence["ranked_candidates"]) == 9


def test_progressive_sse_events_emit_before_completion():
    """Verify stream_run emits baseline_ready, gaps_detected, candidates_generated, ranking_completed cleanly."""
    compact_json = FastEdgeCaseSynthesis(
        summary="Progressive fast synthesis complete.",
        priority_risks=["Large array scale boundary", "Zero target complement"],
        additional_candidates=[],
    ).model_dump_json()

    provider = MockAgentProvider(
        steps=[AgentStepResult(chunks=[compact_json], content=compact_json, finish_reason="stop")]
    )
    orchestrator = AgentOrchestrator(provider=provider)
    app.dependency_overrides[get_agent_orchestrator] = lambda: orchestrator
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/agent/analyze/stream",
                json={
                    "code": SAMPLE_CODE,
                    "filename": "leetcode_solution.py",
                    "problem_context": SAMPLE_CONTEXT,
                    "test_cases": SAMPLE_TESTS,
                    "max_candidates": 10,
                },
            )
            assert resp.status_code == 200
            events = _parse_sse(resp.text)
            names = [e["event"] for e in events]
            for required in (
                "status",
                "analysis_started",
                "baseline_ready",
                "gaps_detected",
                "candidates_generated",
                "ranking_completed",
                "progress",
                "response_chunk",
                "completed",
            ):
                assert required in names, f"Missing progressive SSE event: {required}"

            # Progressive stage order before final completion
            idx_baseline = names.index("baseline_ready")
            idx_gaps = names.index("gaps_detected")
            idx_cands = names.index("candidates_generated")
            idx_rank = names.index("ranking_completed")
            idx_done = names.index("completed")
            assert idx_baseline < idx_gaps < idx_cands < idx_rank < idx_done

            completed_payload = events[-1]["data"]
            assert completed_payload["iterations"] == 1
            assert len(completed_payload["test_intelligence"]["coverage_gaps"]) == 9
            assert len(completed_payload["test_intelligence"]["ranked_candidates"]) == 9
            assert "Progressive fast synthesis complete." in completed_payload["final_summary"]
    finally:
        app.dependency_overrides.pop(get_agent_orchestrator, None)
