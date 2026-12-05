"""
Tests for Unified Multi-Platform Adaptive Test Intelligence, Fast Path,
and Platform Input Extraction (LeetCode, HackerRank, Codeforces).
"""

import asyncio
import json
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient

from core.agents.orchestrator import AgentOrchestrator
from core.agents.provider import MockAgentProvider
from core.agents.schemas import (
    AgentAnalyzeRequest,
    AgentStatus,
    AgentStepResult,
    FastEdgeCaseSynthesis,
)
from core.cost.models import TokenUsage, UsageSource
from core.service import analyze_edgemind, normalize_test_cases_for_signature, parse_test_cases
from core.test_intelligence.input_format import (
    InputFormatType,
    StructuredInputMetadata,
    classify_input_format,
    parse_stdin_to_structured,
    reconstruct_raw_stdin,
)


EDGEMIND_DIR = Path("extension/edgemind")


def run_node_eval(js_code: str) -> str:
    proc = subprocess.run(
        ["node", "-e", js_code],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node script failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return proc.stdout.strip()


# ==============================================================================
# 1. Supported Platforms & CodeChef Exclusion Guard
# ==============================================================================

def test_manifest_and_platform_detection_exclude_codechef_and_keep_supported():
    manifest = json.loads((EDGEMIND_DIR / "manifest.json").read_text(encoding="utf-8"))
    matches = manifest["content_scripts"][0]["matches"]
    assert not any("codechef.com" in m for m in matches)
    assert any("leetcode.com" in m for m in matches)
    assert any("hackerrank.com" in m for m in matches)
    assert any("codeforces.com" in m for m in matches)
    assert "<all_urls>" not in matches

    out = run_node_eval("""
    const contentExports = require('./extension/edgemind/scripts/content.js');
    const { detectPlatform, Platform } = contentExports;
    const unsupported = [
      'https://www.codechef.com/practice/course/python/PY01/problems/INSTNOODLE',
      'https://www.codechef.com/problems/TEST',
      'https://codechef.com/START100/problems/CHEFPROB'
    ];
    for (const u of unsupported) {
      if (detectPlatform(u) !== Platform.UNKNOWN) {
        console.error('CodeChef should be Platform.UNKNOWN for', u);
        process.exit(1);
      }
    }
    if ('CodeChefAdapter' in contentExports || 'parseCodeChefUrl' in contentExports) {
      console.error('CodeChef adapter/helper exports must be removed');
      process.exit(1);
    }
    console.log(JSON.stringify({
      leetcode: detectPlatform('https://leetcode.com/problems/two-sum/'),
      hackerrank: detectPlatform('https://www.hackerrank.com/challenges/simple-array-sum/problem'),
      codeforces: detectPlatform('https://codeforces.com/problemset/problem/4/A'),
      codechef: detectPlatform('https://www.codechef.com/problems/INSTNOODLE')
    }));
    """)
    res = json.loads(out)
    assert res["leetcode"] == "leetcode"
    assert res["hackerrank"] == "hackerrank"
    assert res["codeforces"] == "codeforces"
    assert res["codechef"] == "unknown"


def test_extractor_js_rejects_codechef_cleanly():
    out = run_node_eval("""
    const fs = require('fs');
    const vm = require('vm');
    const code = fs.readFileSync('extension/edgemind/scripts/extractor.js', 'utf-8');
    const fakeWindow = {
      location: { hostname: 'www.codechef.com', href: 'https://www.codechef.com/problems/INSTNOODLE' }
    };
    const res = vm.runInContext(code, vm.createContext({
      window: fakeWindow,
      document: { querySelector: () => null, querySelectorAll: () => [] },
      console
    }));
    console.log(JSON.stringify(res));
    """)
    res = json.loads(out)
    assert res["success"] is False
    assert "not a supported platform" in res["error"].lower()


# ==============================================================================
# 2. HackerRank / Multiline Newline Preservation
# ==============================================================================

def test_clean_input_string_preserves_newlines_for_stdin_and_joins_assignments():
    out = run_node_eval("""
    const { cleanInputString, HackerRankAdapter } = require('./extension/edgemind/scripts/content.js');
    const stdinPreserved = cleanInputString('Input:\\n6\\n1 2 3 4 10 11\\nOutput:\\n31');
    const leetJoined = cleanInputString('Input: nums = [2,7,11,15]\\ntarget = 9\\nOutput: [0,1]');

    // Simulate HackerRank <pre> with <br> line separator where pre.textContent would omit newline
    const preWithBr = {
      tagName: 'PRE',
      textContent: '61 2 3 4 10 11',
      innerText: '6\\n1 2 3 4 10 11',
      querySelector: () => null,
      nextElementSibling: null
    };
    global.window = { location: { href: 'https://www.hackerrank.com/challenges/simple-array-sum/problem', pathname: '/challenges/simple-array-sum/problem' } };
    global.document = {
      querySelector: (sel) => sel.includes('h1') ? { textContent: 'Simple Array Sum' } : null,
      querySelectorAll: (sel) => sel.includes('h3') ? [
        { textContent: 'Sample Input 0', tagName: 'H3', querySelector: () => null, nextElementSibling: preWithBr }
      ] : []
    };
    const hr = HackerRankAdapter.extract();
    console.log(JSON.stringify({ stdinPreserved, leetJoined, hrSamples: hr.sampleInputs }));
    """)
    res = json.loads(out)
    assert res["stdinPreserved"] == "6\n1 2 3 4 10 11"
    assert res["leetJoined"] == "nums = [2,7,11,15], target = 9"
    assert res["hrSamples"] == ["6\n1 2 3 4 10 11"]


# ==============================================================================
# 3. Unified Input Format Model (All 8 Formats + Reconstruction)
# ==============================================================================

def test_unified_input_format_model_classifies_all_8_formats():
    assert classify_input_format(input_data={"nums": [2, 7, 11, 15], "target": 9}, ast_params=["nums", "target"]) == InputFormatType.FUNCTION_ARGUMENTS
    assert classify_input_format(raw_stdin="42") == InputFormatType.SINGLE_VALUE_STDIN
    assert classify_input_format(raw_stdin="6\n1 2 3 4 10 11", ast_params=["ar"]) == InputFormatType.ARRAY_WITH_LENGTH_PREFIX
    assert classify_input_format(raw_stdin="2\n3\n1 2 3\n2\n4 5", input_format_text="First line contains T number of test cases") == InputFormatType.MULTIPLE_TEST_CASES
    assert classify_input_format(raw_stdin="2 3\n1 2 3\n4 5 6") == InputFormatType.MATRIX_INPUT
    assert classify_input_format(raw_stdin="abba") == InputFormatType.STRING_INPUT
    assert classify_input_format(raw_stdin="3 7") == InputFormatType.MIXED_STRUCTURED_INPUT
    assert classify_input_format(raw_stdin="5\n1 2\n3 4 5") == InputFormatType.MULTILINE_STRUCTURED_INPUT


def test_stdin_script_variable_mapping_and_reconstruction():
    code = "x, y = map(int, input().split())\nprint(x * y)\n"
    meta = parse_stdin_to_structured("3 7", code=code, platform="hackerrank")
    assert meta.input_format == InputFormatType.MIXED_STRUCTURED_INPUT
    assert meta.parameter_mapping == {"x": 3, "y": 7}
    assert meta.original_input == "3 7"

    assert reconstruct_raw_stdin({"x": 1, "y": 1000}, InputFormatType.MIXED_STRUCTURED_INPUT, metadata=meta) == "1 1000"
    assert reconstruct_raw_stdin({"ar": [1, 2, 3]}, InputFormatType.ARRAY_WITH_LENGTH_PREFIX) == "3\n1 2 3"
    assert reconstruct_raw_stdin({"matrix": [[1, 2], [3, 4]]}, InputFormatType.MATRIX_INPUT) == "2 2\n1 2\n3 4"
    assert reconstruct_raw_stdin({"x": 5, "y": 9}, InputFormatType.MULTIPLE_TEST_CASES, metadata=StructuredInputMetadata(input_format=InputFormatType.MULTIPLE_TEST_CASES, raw_lines=["3 7"])) == "1\n3 7" or reconstruct_raw_stdin({"arr": [5, 9]}, InputFormatType.MULTIPLE_TEST_CASES) == "1\n2\n5 9"
    assert reconstruct_raw_stdin({"nums": [1, 2], "target": 3}, InputFormatType.FUNCTION_ARGUMENTS) is None


def test_analyze_edgemind_stdin_script_end_to_end():
    report = analyze_edgemind(
        code="x, y = map(int, input().split())\nprint(x * y)\n",
        problem_context={
            "platform": "hackerrank",
            "problem_id": "pair-product",
            "title": "Pair Product",
            "constraints": ["1 <= X, Y <= 1000"],
        },
        test_cases=[{"input_data": {"stdin": "3 7"}, "raw_stdin": "3 7"}],
        static_only=True,
    )
    assert report["status"] == "SUCCESS"
    assert report["input_format"] == InputFormatType.MIXED_STRUCTURED_INPUT.value
    params = [p["name"] for p in report["identified_parameters"]]
    assert params == ["x", "y"]
    ranked = report["test_intelligence"]["ranked_candidates"]
    assert len(ranked) > 0
    for r in ranked:
        c = r["candidate"]
        assert c["expected_output"] is None
        assert c["is_expected_output_verified"] is False
        assert c["raw_stdin"] is not None
        assert " " in c["raw_stdin"]
        assert c["classification"] in ("VALID", "ROBUSTNESS PROBE")


# ==============================================================================
# 4. Orchestrator Fast Path & Usage Tracking Consistency
# ==============================================================================

@pytest.mark.anyio
async def test_fast_path_preserves_stdin_and_usage_across_hackerrank_and_codeforces():
    async def check_platform(req_kwargs, expected_format):
        compact_json = FastEdgeCaseSynthesis(
            summary="Static analysis clean; generated boundary inputs.",
            priority_risks=["Boundary length zero/one", "Upper constraint scale"],
            additional_candidates=[],
        ).model_dump_json()

        usage_obj = TokenUsage(
            prompt_tokens=220,
            completion_tokens=48,
            total_tokens=268,
            model="qwen3:4b",
            provider="ollama",
            request_id="ollama_test123",
            usage_source=UsageSource.LOCAL_INFERENCE,
            estimated_cost_usd=None,
            is_estimated_cost_known=False,
        )
        provider = MockAgentProvider(
            steps=[AgentStepResult(chunks=[compact_json], content=compact_json, finish_reason="stop", usage=usage_obj)]
        )
        orch = AgentOrchestrator(provider=provider)
        events = []
        async for evt_name, evt_data in orch.stream_run(AgentAnalyzeRequest(**req_kwargs)):
            events.append((evt_name, evt_data))

        evt_names = [e[0] for e in events]
        assert "baseline_ready" in evt_names
        assert "usage" in evt_names
        assert "completed" in evt_names

        baseline_evt = next(d for n, d in events if n == "baseline_ready")
        assert baseline_evt["input_format"] == expected_format

        usage_evt = next(d for n, d in events if n == "usage")
        assert usage_evt["usage_source"] == "LOCAL_INFERENCE"
        assert usage_evt["requests_count"] == 1
        assert usage_evt["total_tokens"] == 268

        completed_evt = next(d for n, d in events if n == "completed")
        ti = completed_evt["test_intelligence"]
        assert ti["input_format"] == expected_format
        assert len(ti["ranked_candidates"]) > 0
        assert all(
            (r["candidate"].get("raw_stdin") is not None)
            for r in ti["ranked_candidates"]
        )

    await check_platform(
        {
            "code": "def simpleArraySum(ar):\n    return sum(ar)\n",
            "filename": "hackerrank_simple_array_sum.py",
            "problem_context": {"platform": "hackerrank", "title": "Simple Array Sum", "constraints": ["0 < n, ar[i] <= 1000"]},
            "test_cases": [{"input_data": {"ar": [1, 2, 3, 4, 10, 11]}, "raw_stdin": "6\n1 2 3 4 10 11"}],
        },
        InputFormatType.ARRAY_WITH_LENGTH_PREFIX.value,
    )
    await check_platform(
        {
            "code": "x, y = map(int, input().split())\nprint(x * y)\n",
            "filename": "codeforces_pair_product.py",
            "problem_context": {"platform": "codeforces", "problem_id": "4A_PAIR", "title": "Pair Product", "constraints": ["1 <= X, Y <= 1000"]},
            "test_cases": [{"input_data": {"stdin": "3 7"}, "raw_stdin": "3 7"}],
        },
        InputFormatType.MIXED_STRUCTURED_INPUT.value,
    )
