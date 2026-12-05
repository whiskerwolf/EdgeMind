"""
EdgeMind Unified Multi-Platform Input Format Model.

Normalizes problem inputs across function-argument platforms (LeetCode, HackerRank
function templates) and STDIN-based competitive programming platforms (HackerRank,
Codeforces) while preserving original multiline structure, line/token
boundaries, and structured parameter mappings without fabricating data.
"""

import ast
from dataclasses import dataclass, field, asdict
from enum import Enum
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union


class InputFormatType(str, Enum):
    """Canonical multi-platform input format classification."""
    FUNCTION_ARGUMENTS = "FUNCTION_ARGUMENTS"
    SINGLE_VALUE_STDIN = "SINGLE_VALUE_STDIN"
    ARRAY_WITH_LENGTH_PREFIX = "ARRAY_WITH_LENGTH_PREFIX"
    MULTIPLE_TEST_CASES = "MULTIPLE_TEST_CASES"
    MULTILINE_STRUCTURED_INPUT = "MULTILINE_STRUCTURED_INPUT"
    MATRIX_INPUT = "MATRIX_INPUT"
    STRING_INPUT = "STRING_INPUT"
    MIXED_STRUCTURED_INPUT = "MIXED_STRUCTURED_INPUT"


@dataclass
class StructuredInputMetadata:
    """Rich structured metadata preserving STDIN lines, tokens, and parameter bindings."""
    input_format: InputFormatType
    platform: str = "local"
    extraction_source: str = "UNKNOWN"
    original_input: Optional[str] = None
    raw_lines: List[str] = field(default_factory=list)
    tokens: List[List[str]] = field(default_factory=list)
    parameter_mapping: Dict[str, Any] = field(default_factory=dict)
    test_case_count: Optional[int] = None
    test_case_boundaries: List[Dict[str, int]] = field(default_factory=list)
    matrix_dimensions: Optional[List[int]] = None
    has_length_prefix: bool = False
    has_col_header: bool = False
    length_param_name: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        res = asdict(self)
        res["input_format"] = self.input_format.value
        return res

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> Optional["StructuredInputMetadata"]:
        if not data or not isinstance(data, dict):
            return None
        raw_fmt = data.get("input_format", InputFormatType.FUNCTION_ARGUMENTS.value)
        try:
            fmt = InputFormatType(raw_fmt)
        except ValueError:
            fmt = InputFormatType.FUNCTION_ARGUMENTS
        return cls(
            input_format=fmt,
            platform=str(data.get("platform", "local")),
            extraction_source=str(data.get("extraction_source", "UNKNOWN")),
            original_input=data.get("original_input"),
            raw_lines=list(data.get("raw_lines", [])),
            tokens=[list(row) for row in data.get("tokens", [])],
            parameter_mapping=dict(data.get("parameter_mapping", {})),
            test_case_count=data.get("test_case_count"),
            test_case_boundaries=list(data.get("test_case_boundaries", [])),
            matrix_dimensions=list(data["matrix_dimensions"]) if data.get("matrix_dimensions") else None,
            has_length_prefix=bool(data.get("has_length_prefix", False)),
            has_col_header=bool(data.get("has_col_header", False)),
            length_param_name=data.get("length_param_name"),
        )


def _is_int_token(tok: str) -> bool:
    if not tok:
        return False
    return bool(re.fullmatch(r"[+-]?\d+", tok.strip()))


def _is_num_token(tok: str) -> bool:
    if not tok:
        return False
    if _is_int_token(tok):
        return True
    try:
        v = float(tok)
        return math.isfinite(v)
    except Exception:
        return False


def parse_token_value(tok: str) -> Union[int, float, str]:
    """Parse a single whitespace-delimited token into int, float, or str."""
    s = tok.strip()
    if _is_int_token(s):
        return int(s)
    try:
        v = float(s)
        if math.isfinite(v):
            return v
    except Exception:
        pass
    return s


def extract_stdin_variable_specs(code: Optional[str]) -> List[Dict[str, str]]:
    """
    Deterministically inspect Python AST (without executing code) to extract
    variable names, inferred primitive types, and scalar-vs-array structure from
    input() / sys.stdin reads.
    """
    if not code or not isinstance(code, str):
        return []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    def _uses_stdin(node: ast.AST) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                if isinstance(func, ast.Name) and func.id == "input":
                    return True
                if isinstance(func, ast.Attribute) and func.attr in ("readline", "read", "readlines"):
                    return True
        return False

    def _infer_rhs_shape(node: ast.AST, target_is_tuple: bool) -> Tuple[str, str]:
        try:
            unparsed = ast.unparse(node)
        except Exception:
            unparsed = ""
        low = unparsed.lower()
        if isinstance(node, ast.ListComp) or re.search(r"\blist\s*\(\s*map\s*\(", low) or re.search(r"\.split\s*\(", low) and not target_is_tuple:
            # e.g. arr = list(map(int, input().split())) or words = input().split()
            if "list(map(int" in low or "[int(" in low or "map(int" in low:
                return "int", "array_1d"
            if "list(map(float" in low or "[float(" in low or "map(float" in low:
                return "float", "array_1d"
            if ".split(" in low and not target_is_tuple:
                return "str", "array_1d"
        if re.search(r"\bmap\s*\(\s*int\b", low) or re.search(r"\bint\s*\(", low):
            return "int", "scalar"
        if re.search(r"\bmap\s*\(\s*float\b", low) or re.search(r"\bfloat\s*\(", low):
            return "float", "scalar"
        return "str", "scalar"

    specs: List[Dict[str, str]] = []
    seen = set()

    def _collect(target: ast.AST, value_node: ast.AST) -> None:
        is_tuple = isinstance(target, (ast.Tuple, ast.List))
        inferred_type, inferred_struct = _infer_rhs_shape(value_node, target_is_tuple=is_tuple)
        if isinstance(target, ast.Name):
            if target.id not in seen and not target.id.startswith("_"):
                seen.add(target.id)
                specs.append({
                    "name": target.id,
                    "param_type": inferred_type,
                    "structure": inferred_struct,
                })
        elif is_tuple:
            for elt in target.elts:
                if isinstance(elt, ast.Name) and elt.id not in seen and not elt.id.startswith("_"):
                    seen.add(elt.id)
                    specs.append({
                        "name": elt.id,
                        "param_type": inferred_type if inferred_type != "unknown" else "int",
                        "structure": "scalar",
                    })

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _uses_stdin(node.value):
            for tgt in node.targets:
                _collect(tgt, node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None and _uses_stdin(node.value):
            _collect(node.target, node.value)

    return specs


def extract_stdin_script_variables(code: Optional[str]) -> List[str]:
    """
    Deterministically inspect Python AST (without executing code) to find
    top-level or main variable names bound to input() / sys.stdin reads.
    """
    return [item["name"] for item in extract_stdin_variable_specs(code)]


def _split_nonempty_lines(raw_stdin: Optional[str]) -> List[str]:
    if not raw_stdin or not isinstance(raw_stdin, str):
        return []
    return [ln.strip() for ln in raw_stdin.replace("\r\n", "\n").split("\n") if ln.strip()]


def _has_multi_test_case_hint(input_format_text: str, description: str) -> bool:
    combined = f"{input_format_text} {description}".lower()
    cues = (
        "number of test cases",
        "no. of test cases",
        "test cases",
        "testcases",
        "first line contains an integer t",
        "first line of input contains a single integer t",
        "first line contains t",
        "for each test case",
    )
    return any(cue in combined for cue in cues)


def _code_reads_stdin(code: Optional[str]) -> bool:
    if not code or not isinstance(code, str):
        return False
    return bool(re.search(r"\binput\s*\(|sys\.stdin\b", code))


def infer_input_format_from_context(
    ast_params: Optional[Sequence[str]] = None,
    code: Optional[str] = None,
    input_format_text: str = "",
    description: str = "",
    constraints: Optional[Sequence[str]] = None,
    platform: str = "local",
) -> InputFormatType:
    """
    Infer STDIN vs function-argument input format from problem text, constraints, and code AST
    when baseline samples are unavailable.
    """
    ast_list = list(ast_params or [])
    stdin_specs = extract_stdin_variable_specs(code)
    uses_stdin = _code_reads_stdin(code) or str(platform or "").lower() in ("hackerrank", "codeforces")

    if ast_list and not uses_stdin:
        return InputFormatType.FUNCTION_ARGUMENTS

    combined = f"{input_format_text or ''}\n{description or ''}\n{' '.join(constraints or [])}".lower()

    if _has_multi_test_case_hint(input_format_text or "", description or ""):
        return InputFormatType.MULTIPLE_TEST_CASES

    if re.search(r"\b(?:matrix|grid)\b|\bn\s*[x×]\s*m\b|\br\s+rows\s+and\s+c\s+columns\b", combined):
        return InputFormatType.MATRIX_INPUT

    # Explicit array/sequence cues (only treat as array when phrasing genuinely describes a collection/array)
    if (
        re.search(r"\b(?:n|m)\s+space[- ]separated\s+(?:integers|numbers|elements|strings)\b", combined)
        or re.search(r"\b(?:array|sequence|list)\s+(?:[a-z_]\w*\s+)?of\s+(?:n|m|\d+)\s+(?:integers|numbers|elements)\b", combined)
        or re.search(r"\b[a-z]_1\s*,\s*[a-z]_2\b", combined)
        or any(sp["structure"] == "array_1d" for sp in stdin_specs)
    ):
        return InputFormatType.ARRAY_WITH_LENGTH_PREFIX

    # Explicit multiple scalar cues (e.g. "two space-separated integers X and Y", x, y = map(int, input().split()))
    if (
        re.search(r"\b(?:two|three|four|2|3|4)\s+(?:space[- ]separated\s+|newline[- ]separated\s+)?(?:integers?|numbers?|values?)\b", combined)
        or re.search(r"\bintegers?\s+[a-z]\s*(?:,|and)\s*[a-z]\b", combined)
        or len([sp for sp in stdin_specs if sp["structure"] == "scalar"]) >= 2
    ):
        return InputFormatType.MIXED_STRUCTURED_INPUT

    if (
        re.search(r"\b(?:single|only\s+line\s+contains\s+a(?:n)?)\s+string\b|\ba\s+binary\s+string\b|\ba\s+string\s+[a-z]\b", combined)
        or (len(stdin_specs) == 1 and stdin_specs[0]["param_type"] == "str" and stdin_specs[0]["structure"] == "scalar")
    ):
        return InputFormatType.STRING_INPUT

    if (
        re.search(r"\b(?:single|one)\s+(?:positive\s+|non[- ]negative\s+)?integer\b|\bcontains\s+an\s+integer\b", combined)
        or any(sp["structure"] == "scalar" and sp["param_type"] in ("int", "float") for sp in stdin_specs)
        or uses_stdin
    ):
        return InputFormatType.SINGLE_VALUE_STDIN

    return InputFormatType.FUNCTION_ARGUMENTS if ast_list else InputFormatType.SINGLE_VALUE_STDIN


def classify_input_format(
    raw_stdin: Optional[str] = None,
    input_data: Optional[Dict[str, Any]] = None,
    ast_params: Optional[Sequence[str]] = None,
    code: Optional[str] = None,
    input_format_text: str = "",
    description: str = "",
    platform: str = "local",
    constraints: Optional[Sequence[str]] = None,
) -> InputFormatType:
    """
    Classify the input structure across function-argument and STDIN-based platforms.
    """
    ast_list = list(ast_params or [])

    if (not raw_stdin or not str(raw_stdin).strip()) and isinstance(input_data, dict):
        if "stdin" in input_data and isinstance(input_data["stdin"], str) and len(input_data) == 1:
            raw_stdin = input_data["stdin"]
        elif ast_list or any(
            isinstance(v, (list, dict, tuple, int, float, bool)) for v in input_data.values()
        ):
            # Pure structured function-argument dictionary (e.g. LeetCode nums/target)
            # Check if matrix or string vs general function args:
            # Function-argument platforms keep FUNCTION_ARGUMENTS so UI & synthesizer respect signature.
            return InputFormatType.FUNCTION_ARGUMENTS

    lines = _split_nonempty_lines(raw_stdin)
    if not lines:
        return infer_input_format_from_context(
            ast_params=ast_list,
            code=code,
            input_format_text=input_format_text,
            description=description,
            constraints=constraints,
            platform=platform,
        )

    tokens = [ln.split() for ln in lines]
    has_t_hint = _has_multi_test_case_hint(input_format_text, description)

    # 1. MULTIPLE_TEST_CASES check
    if len(lines) >= 3 and len(tokens[0]) == 1 and _is_int_token(tokens[0][0]):
        t_val = int(tokens[0][0])
        rem_lines = len(lines) - 1
        if t_val >= 2 and rem_lines >= t_val and (
            has_t_hint
            or (rem_lines % t_val == 0 and (rem_lines // t_val >= 1) and len(lines) >= 4)
        ):
            return InputFormatType.MULTIPLE_TEST_CASES
        if t_val >= 1 and has_t_hint and rem_lines >= t_val:
            return InputFormatType.MULTIPLE_TEST_CASES

    # 2. MATRIX_INPUT check (explicit header R / R C followed by R uniform rows >= 2x2, or uniform R x C grid >= 2x2)
    if len(lines) >= 3 and len(tokens[0]) == 2 and all(_is_int_token(x) for x in tokens[0]):
        r_hdr, c_hdr = int(tokens[0][0]), int(tokens[0][1])
        if r_hdr >= 2 and c_hdr >= 2 and len(lines) - 1 == r_hdr and all(len(row) == c_hdr for row in tokens[1:]):
            return InputFormatType.MATRIX_INPUT
    if len(lines) >= 3 and len(tokens[0]) == 1 and _is_int_token(tokens[0][0]):
        r_hdr = int(tokens[0][0])
        if r_hdr >= 2 and len(lines) - 1 == r_hdr:
            row_lens = {len(row) for row in tokens[1:]}
            if len(row_lens) == 1 and next(iter(row_lens)) >= 2:
                return InputFormatType.MATRIX_INPUT
    if len(lines) >= 2:
        row_lens = {len(row) for row in tokens}
        if len(row_lens) == 1 and next(iter(row_lens)) >= 2 and all(all(_is_num_token(c) for c in row) for row in tokens):
            # Avoid misclassifying 2 rows of paired test lines unless >= 2x2 numeric grid with no length prefix
            if not (len(lines) == 2 and len(tokens[0]) == 1):
                return InputFormatType.MATRIX_INPUT

    # 3. ARRAY_WITH_LENGTH_PREFIX check (Line 0: N or N target, Line 1: N space-separated values)
    if len(lines) >= 2 and len(tokens[0]) in (1, 2) and _is_int_token(tokens[0][0]):
        n_val = int(tokens[0][0])
        if n_val >= 0 and len(tokens[1]) == n_val and len(lines) == 2:
            return InputFormatType.ARRAY_WITH_LENGTH_PREFIX
        if n_val >= 1 and len(tokens[1]) == n_val and len(tokens) == 2:
            return InputFormatType.ARRAY_WITH_LENGTH_PREFIX

    # 4. SINGLE_VALUE_STDIN vs STRING_INPUT
    if len(lines) == 1:
        if len(tokens[0]) == 1:
            if _is_num_token(tokens[0][0]):
                return InputFormatType.SINGLE_VALUE_STDIN
            return InputFormatType.STRING_INPUT
        # Multiple space-separated tokens on 1 line: e.g. "3 7" or mixed
        return InputFormatType.MIXED_STRUCTURED_INPUT

    # 5. Multiple lines: check pure string lines vs mixed types vs numeric multiline
    all_non_numeric = all(len(row) == 1 and not _is_num_token(row[0]) for row in tokens)
    if all_non_numeric:
        return InputFormatType.STRING_INPUT

    has_num = any(_is_num_token(tok) for row in tokens for tok in row)
    has_non_num = any(not _is_num_token(tok) for row in tokens for tok in row)
    if has_num and has_non_num:
        return InputFormatType.MIXED_STRUCTURED_INPUT

    return InputFormatType.MULTILINE_STRUCTURED_INPUT


def parse_stdin_to_structured(
    raw_stdin: Optional[str],
    ast_params: Optional[Sequence[str]] = None,
    code: Optional[str] = None,
    input_format_text: str = "",
    description: str = "",
    platform: str = "local",
    extraction_source: str = "UNKNOWN",
) -> StructuredInputMetadata:
    """
    Parse raw STDIN text into a StructuredInputMetadata representation while
    preserving original_input, raw_lines, tokens, and clean parameter mappings.
    """
    ast_list = list(ast_params or [])
    script_vars = extract_stdin_script_variables(code) if not ast_list else []
    target_params = ast_list if ast_list else script_vars

    fmt = classify_input_format(
        raw_stdin=raw_stdin,
        ast_params=ast_list,
        code=code,
        input_format_text=input_format_text,
        description=description,
        platform=platform,
    )
    lines = _split_nonempty_lines(raw_stdin)
    tokens = [ln.split() for ln in lines]

    meta = StructuredInputMetadata(
        input_format=fmt,
        platform=platform,
        extraction_source=extraction_source,
        original_input=raw_stdin.strip("\r\n") if isinstance(raw_stdin, str) else None,
        raw_lines=lines,
        tokens=tokens,
    )

    if not lines:
        return meta

    if fmt == InputFormatType.ARRAY_WITH_LENGTH_PREFIX and len(lines) >= 2:
        meta.has_length_prefix = True
        arr_vals = [parse_token_value(t) for t in tokens[1]]
        len_hdr_toks = [parse_token_value(t) for t in tokens[0]]

        # Choose collection parameter name cleanly
        coll_name = None
        len_name = None
        for p in target_params:
            if p.lower() in ("n", "m", "len", "length", "size", "count") and len_name is None:
                len_name = p
            elif coll_name is None:
                coll_name = p
        if not coll_name:
            coll_name = ast_list[0] if ast_list else "arr"
        meta.length_param_name = len_name or "n"

        mapping: Dict[str, Any] = {coll_name: arr_vals}
        if len(len_hdr_toks) == 2:
            # E.g. n target on first line
            second_param = next(
                (p for p in target_params if p not in (coll_name, meta.length_param_name)),
                "target",
            )
            mapping[second_param] = len_hdr_toks[1]
        meta.parameter_mapping = mapping
        return meta

    if fmt == InputFormatType.MATRIX_INPUT:
        start_row = 0
        if len(lines) >= 3 and len(tokens[0]) in (1, 2) and all(_is_int_token(x) for x in tokens[0]):
            r_hdr = int(tokens[0][0])
            if r_hdr == len(lines) - 1:
                meta.has_length_prefix = True
                meta.has_col_header = len(tokens[0]) == 2
                start_row = 1
        matrix = [[parse_token_value(c) for c in row] for row in tokens[start_row:]]
        rows = len(matrix)
        cols = len(matrix[0]) if rows > 0 else 0
        meta.matrix_dimensions = [rows, cols]
        p_name = next((p for p in target_params if p.lower() not in ("n", "m", "r", "c", "rows", "cols")), None) or "matrix"
        meta.parameter_mapping = {p_name: matrix}
        return meta

    if fmt == InputFormatType.SINGLE_VALUE_STDIN:
        val = parse_token_value(tokens[0][0])
        p_name = target_params[0] if target_params else "n"
        meta.parameter_mapping = {p_name: val}
        return meta

    if fmt == InputFormatType.STRING_INPUT:
        joined = lines[0] if len(lines) == 1 else "\n".join(lines)
        p_name = target_params[0] if target_params else "s"
        meta.parameter_mapping = {p_name: joined}
        return meta

    if fmt == InputFormatType.MULTIPLE_TEST_CASES:
        t_val = int(tokens[0][0]) if _is_int_token(tokens[0][0]) else 1
        meta.test_case_count = t_val
        rem_lines = lines[1:]
        rem_tokens = tokens[1:]
        boundaries: List[Dict[str, int]] = []
        if t_val > 0 and len(rem_lines) > 0 and len(rem_lines) % t_val == 0:
            step = len(rem_lines) // t_val
            for idx in range(t_val):
                boundaries.append({"case_index": idx, "start_line": 1 + idx * step, "end_line": 1 + (idx + 1) * step - 1})
            meta.test_case_boundaries = boundaries
            # Extract first test case as representative parameter structure
            first_case_raw = "\n".join(rem_lines[:step])
            inner_meta = parse_stdin_to_structured(
                first_case_raw,
                ast_params=[p for p in target_params if p.lower() not in ("t", "tests", "test_cases")],
                code=code,
                platform=platform,
                extraction_source=extraction_source,
            )
            meta.parameter_mapping = dict(inner_meta.parameter_mapping)
            meta.has_length_prefix = inner_meta.has_length_prefix
            meta.length_param_name = inner_meta.length_param_name
            meta.matrix_dimensions = inner_meta.matrix_dimensions
            return meta
        meta.parameter_mapping = {"test_cases_raw": rem_lines}
        return meta

    # MIXED_STRUCTURED_INPUT or MULTILINE_STRUCTURED_INPUT
    if len(lines) == 1:
        row_vals = [parse_token_value(t) for t in tokens[0]]
        if len(target_params) == len(row_vals):
            meta.parameter_mapping = {p: v for p, v in zip(target_params, row_vals)}
        elif len(ast_list) == 1 and len(row_vals) > 1:
            meta.parameter_mapping = {ast_list[0]: row_vals}
        else:
            ctx_names = _extract_context_scalar_names(input_format_text, description, len(row_vals))
            default_names = [
                ctx_names[i] if i < len(ctx_names) else (script_vars[i] if i < len(script_vars) else f"arg{i + 1}")
                for i in range(len(row_vals))
            ]
            meta.parameter_mapping = {p: v for p, v in zip(default_names, row_vals)}
        return meta

    # Multi-line structured input without strict length-prefix array match
    parsed_lines = [
        parse_token_value(row[0]) if len(row) == 1 else [parse_token_value(t) for t in row]
        for row in tokens
    ]
    if ast_list and len(ast_list) == len(parsed_lines):
        meta.parameter_mapping = {p: v for p, v in zip(ast_list, parsed_lines)}
    else:
        filtered_script_vars = [v for v in script_vars]
        mapping = {}
        for i, val in enumerate(parsed_lines):
            pname = filtered_script_vars[i] if i < len(filtered_script_vars) else f"line_{i + 1}"
            mapping[pname] = val
        meta.parameter_mapping = mapping
    return meta


def _extract_context_scalar_names(input_format_text: str, description: str, expected_count: int) -> List[str]:
    text = f"{input_format_text or ''}\n{description or ''}"
    m = re.search(
        r"(?:integers?|numbers?|values?)\s+([A-Za-z][A-Za-z0-9_]*)\s*(?:,\s*([A-Za-z][A-Za-z0-9_]*))?\s*(?:,?\s*\band\b\s*([A-Za-z][A-Za-z0-9_]*))",
        text,
    )
    if m:
        names = [g for g in m.groups() if g]
        if len(names) == expected_count:
            return names
    return []


def reconstruct_raw_stdin(
    input_data: Dict[str, Any],
    input_format: Optional[Union[InputFormatType, str]],
    metadata: Optional[StructuredInputMetadata] = None,
    ast_params: Optional[Sequence[str]] = None,
    input_format_text: str = "",
) -> Optional[str]:
    """
    Reconstruct valid platform STDIN text from a candidate's parameter dict
    when the problem uses an STDIN-based InputFormatType. Returns None for pure
    FUNCTION_ARGUMENTS problems (e.g., LeetCode).
    """
    if not isinstance(input_data, dict) or not input_data:
        return None

    if input_format is None:
        return None

    fmt = input_format if isinstance(input_format, InputFormatType) else InputFormatType(str(input_format))
    if fmt == InputFormatType.FUNCTION_ARGUMENTS:
        return None

    if "stdin" in input_data and len(input_data) == 1:
        return str(input_data["stdin"])

    # Helper to format a single case body before optional T=1 wrapper
    def _format_body(inner_fmt: InputFormatType) -> Optional[str]:
        if inner_fmt == InputFormatType.ARRAY_WITH_LENGTH_PREFIX:
            arr_val = None
            extra_scalars = []
            len_name = metadata.length_param_name if metadata else None
            for k, v in input_data.items():
                if isinstance(v, (list, tuple)) and arr_val is None:
                    arr_val = list(v)
                elif len_name and k == len_name:
                    continue
                elif k.lower() in ("n", "m", "len", "length", "size", "count") and isinstance(v, (int, float)):
                    continue
                else:
                    extra_scalars.append(v)
            if arr_val is not None:
                header = f"{len(arr_val)}"
                if extra_scalars:
                    header = f"{len(arr_val)} {' '.join(str(x) for x in extra_scalars)}"
                body = " ".join(str(x) for x in arr_val)
                return f"{header}\n{body}"

        if inner_fmt == InputFormatType.MATRIX_INPUT:
            mat_val = next((v for v in input_data.values() if isinstance(v, (list, tuple))), None)
            if isinstance(mat_val, (list, tuple)):
                rows = len(mat_val)
                cols = len(mat_val[0]) if rows > 0 and isinstance(mat_val[0], (list, tuple)) else 0
                lines = []
                if metadata is None or metadata.has_length_prefix:
                    if metadata and not metadata.has_col_header:
                        lines.append(f"{rows}")
                    else:
                        lines.append(f"{rows} {cols}")
                for row in mat_val:
                    if isinstance(row, (list, tuple)):
                        lines.append(" ".join(str(c) for c in row))
                    else:
                        lines.append(str(row))
                return "\n".join(lines)

        if inner_fmt in (InputFormatType.SINGLE_VALUE_STDIN, InputFormatType.STRING_INPUT):
            first_v = next(iter(input_data.values()))
            if isinstance(first_v, (list, tuple)):
                return " ".join(str(x) for x in first_v)
            return str(first_v)

        if inner_fmt == InputFormatType.MIXED_STRUCTURED_INPUT:
            all_scalars = not any(isinstance(v, (list, tuple)) for v in input_data.values())
            single_line_from_meta = bool(metadata and len(metadata.raw_lines) == 1)
            single_line_from_text = all_scalars and not re.search(
                r"\bsecond\s+line\b|\bseparate\s+lines\b|\bnext\s+line\b",
                input_format_text or "",
                re.IGNORECASE,
            )
            if single_line_from_meta or single_line_from_text:
                parts = []
                for v in input_data.values():
                    if isinstance(v, (list, tuple)):
                        parts.append(" ".join(str(x) for x in v))
                    else:
                        parts.append(str(v))
                return " ".join(parts)

        # General multi-line / mixed fallback
        lines = []
        for k, v in input_data.items():
            if isinstance(v, (list, tuple)):
                if v and all(isinstance(r, (list, tuple)) for r in v):
                    for r in v:
                        lines.append(" ".join(str(x) for x in r))
                else:
                    lines.append(" ".join(str(x) for x in v))
            else:
                lines.append(str(v))
        return "\n".join(lines)

    if fmt == InputFormatType.MULTIPLE_TEST_CASES:
        # Infer inner case structure from parameter shapes
        has_matrix = any(
            isinstance(v, (list, tuple)) and v and isinstance(v[0], (list, tuple))
            for v in input_data.values()
        )
        has_array = any(isinstance(v, (list, tuple)) for v in input_data.values())
        if has_matrix:
            inner_fmt = InputFormatType.MATRIX_INPUT
        elif has_array and (metadata is None or metadata.has_length_prefix):
            inner_fmt = InputFormatType.ARRAY_WITH_LENGTH_PREFIX
        elif len(input_data) > 1 and metadata and metadata.raw_lines and len(metadata.raw_lines) <= 2:
            inner_fmt = InputFormatType.MIXED_STRUCTURED_INPUT
        else:
            inner_fmt = InputFormatType.MULTILINE_STRUCTURED_INPUT
        body = _format_body(inner_fmt)
        return f"1\n{body}" if body is not None else None

    return _format_body(fmt)
