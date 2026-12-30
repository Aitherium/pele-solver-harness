"""Deterministic tool-call schema validator, loop/stall breaker, and pre-submission deliverable oracle.

Components:
  1. ToolCallValidator: validates OpenAI function-tool calls against JSON Schema,
     rejecting missing required keys, wrong types, malformed JSON, and NaN/Inf.
  2. LoopStallBreaker: detects repeated identical calls, 2-cycles (A->B->A->B),
     consecutive errors, and no-progress stalls across long 6-hour runs.
  3. DeliverableOracle: verifies every required deliverable exists, is non-empty,
     parses cleanly (JSON/CSV/DXF/MD/PY/ZIP), has zero NaN/Inf or placeholder tokens,
     and passes all registered physics/constraint checks before allowing finalization.
"""

from __future__ import annotations

import ast
import collections
import csv
import dataclasses
import hashlib
import io
import json
import math
import os
import posixpath
import re
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

_PLACEHOLDER_RE = re.compile(
    r"\b(?:TBD|TBA|XXX|TODO|FIXME)\b|<\s*fill\b[^>]*>",
    re.I,
)
_NAN_INF_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[+-]?(?:NaN|Infinity|Inf))(?![A-Za-z0-9_])",
    re.I,
)


def _contains_non_finite(obj: Any) -> bool:
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, dict):
        return any(_contains_non_finite(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_non_finite(v) for v in obj)
    return False


def recommended_inference_params(
    model_name: str | None = None,
    *,
    requested_max_tokens: int | None = None,
    requested_max_turns: int | None = None,
) -> dict[str, Any]:
    """Returns per-model-family inference guardrails for PLE-Bench harnesses.

    Enforces verified family-specific sampling & token/turn floors:
    - DeepSeek V4 / V4.1 Flash: `max_tokens >= 8192`, `temperature=0.7`, `presence_penalty=0.0`
    - Bonsai 2.5 (`awzeal-bonsai-c` / Qwen3.5): `max_tokens >= 4096`, `temperature=0.2`,
      `presence_penalty=1.0`, `tool_choice="auto"` (never `"required"`)
    - `openai/gpt-oss-120b` (Harmony): `max_tokens >= 4096`, `max_turns >= 32`, `tool_choice="auto"`
    """
    resolved = (model_name if model_name is not None else os.environ.get("MODEL_NAME", "")).strip()
    low = resolved.lower()

    if "deepseek" in low:
        family = "deepseek_v4_flash"
        min_tokens = 8192
        min_turns = 32
        temperature = 0.7
        presence_penalty = 0.0
    elif "bonsai" in low or "qwen3.5" in low:
        family = "bonsai_2_5"
        min_tokens = 4096
        min_turns = 32
        temperature = 0.2
        presence_penalty = 1.0
    elif "gpt-oss" in low:
        family = "gpt_oss_120b"
        min_tokens = 4096
        min_turns = 32
        temperature = 0.2
        presence_penalty = 0.0
    else:
        family = "default"
        min_tokens = 4096
        min_turns = 32
        temperature = 0.2
        presence_penalty = 0.0

    max_tokens = max(min_tokens, int(requested_max_tokens)) if requested_max_tokens is not None else min_tokens
    max_turns = max(min_turns, int(requested_max_turns)) if requested_max_turns is not None else min_turns

    return {
        "model_family": family,
        "max_tokens": max_tokens,
        "max_turns": max_turns,
        "temperature": temperature,
        "presence_penalty": presence_penalty,
        "tool_choice": "auto",
    }


def _validate_xlsx_bytes(raw: bytes, label: str) -> list[str]:
    """Validates an `.xlsx` workbook via `openpyxl` if installed, else OOXML zip structure."""
    if not raw:
        return [f"{label}: empty xlsx payload"]
    try:
        import openpyxl  # type: ignore[import-untyped]
    except ImportError:
        try:
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
                if zf.testzip() is not None:
                    return [f"{label}: corrupt xlsx zip structure"]
                if "[Content_Types].xml" not in zf.namelist():
                    return [f"{label}: invalid xlsx (missing [Content_Types].xml)"]
        except (zipfile.BadZipFile, OSError) as exc:
            return [f"{label}: invalid xlsx ({exc})"]
        return []

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            if not wb.sheetnames:
                return [f"{label}: xlsx workbook has 0 sheets"]
        finally:
            wb.close()
    except Exception as exc:
        return [f"{label}: invalid xlsx via openpyxl ({exc})"]
    return []


def _validate_pdf_bytes(raw: bytes, label: str) -> list[str]:
    """Validates a `.pdf` document header and parses via `pypdf` if installed."""
    if not raw.startswith(b"%PDF-"):
        return [f"{label}: invalid PDF header (expected %PDF-)"]
    try:
        import pypdf  # type: ignore[import-untyped]
    except ImportError:
        return []

    try:
        reader = pypdf.PdfReader(io.BytesIO(raw))
        if len(reader.pages) == 0:
            return [f"{label}: PDF has 0 pages"]
    except Exception as exc:
        return [f"{label}: invalid PDF via pypdf ({exc})"]
    return []


@dataclasses.dataclass(frozen=True)
class ToolValidationResult:
    """Result of deterministic tool-call schema validation."""

    ok: bool
    errors: list[str]
    normalized_args: dict[str, Any] | None = None


class ToolCallValidator:
    """Validates tool names and argument payloads against OpenAI tool definitions."""

    def __init__(self, tool_defs: Sequence[dict[str, Any]] = ()) -> None:
        self._schemas: dict[str, dict[str, Any]] = {}
        for t in tool_defs:
            self.register_tool(t)

    def register_tool(self, tool_def: dict[str, Any]) -> None:
        fn = tool_def.get("function", tool_def)
        name = str(fn.get("name", "")).strip()
        if not name:
            raise ValueError("tool definition missing function.name")
        self._schemas[name] = dict(fn.get("parameters") or {"type": "object", "properties": {}})

    @staticmethod
    def _matches_type(val: Any, expected_type: str) -> bool:
        if expected_type == "string":
            return isinstance(val, str)
        if expected_type == "integer":
            return isinstance(val, int) and not isinstance(val, bool)
        if expected_type == "number":
            return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)
        if expected_type == "boolean":
            return isinstance(val, bool)
        if expected_type == "array":
            return isinstance(val, list)
        if expected_type == "object":
            return isinstance(val, dict)
        return True

    def validate(self, name: str, raw_arguments: Any) -> ToolValidationResult:
        """Validates a tool call before execution."""
        if name not in self._schemas:
            return ToolValidationResult(ok=False, errors=[f"unknown tool: {name!r}"])

        if isinstance(raw_arguments, str):
            def _reject_const(tok: str) -> None:
                raise ValueError(f"non-standard JSON constant {tok!r} is forbidden")

            try:
                parsed = json.loads(raw_arguments or "{}", parse_constant=_reject_const)
            except ValueError as exc:
                return ToolValidationResult(ok=False, errors=[f"invalid JSON arguments: {exc}"])
        elif isinstance(raw_arguments, dict):
            parsed = raw_arguments
        else:
            return ToolValidationResult(
                ok=False,
                errors=[f"arguments must be a JSON object or dict, got {type(raw_arguments).__name__}"],
            )

        if not isinstance(parsed, dict):
            return ToolValidationResult(ok=False, errors=["arguments must decode to a JSON object"])
        if _contains_non_finite(parsed):
            return ToolValidationResult(ok=False, errors=["arguments contain NaN or Inf values"])

        schema = self._schemas[name]
        errors: list[str] = []
        required = list(schema.get("required") or [])
        props = dict(schema.get("properties") or {})

        for req_key in required:
            if req_key not in parsed:
                errors.append(f"missing required argument {req_key!r} for tool {name!r}")

        for key, val in parsed.items():
            if key in props and isinstance(props[key], dict):
                expected = props[key].get("type")
                if isinstance(expected, str) and not self._matches_type(val, expected):
                    errors.append(
                        f"argument {key!r} expected type {expected!r}, got {type(val).__name__}"
                    )
                enum_vals = props[key].get("enum")
                if isinstance(enum_vals, list) and val not in enum_vals:
                    errors.append(f"argument {key!r} value {val!r} not in enum {enum_vals}")

        return ToolValidationResult(
            ok=len(errors) == 0,
            errors=errors,
            normalized_args=parsed if not errors else None,
        )


@dataclasses.dataclass(frozen=True)
class StallCheck:
    """Result of loop/stall detection after a tool turn."""

    stalled: bool
    reason: str = ""
    intervention_prompt: str = ""


class LoopStallBreaker:
    """Detects identical-call loops, A-B-A-B oscillations, and consecutive error stalls."""

    def __init__(
        self,
        *,
        max_identical_calls: int = 3,
        max_consecutive_errors: int = 4,
        window_size: int = 12,
    ) -> None:
        self.max_identical_calls = max(2, int(max_identical_calls))
        self.max_consecutive_errors = max(2, int(max_consecutive_errors))
        self._history: collections.deque[tuple[str, str]] = collections.deque(maxlen=window_size)
        self._consecutive_errors = 0

    @staticmethod
    def _fingerprint(name: str, args: dict[str, Any]) -> str:
        payload = json.dumps({"n": name, "a": args}, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def record(self, name: str, args: dict[str, Any], result: Any) -> StallCheck:
        """Records a tool call + result and checks for stall patterns."""
        fp = self._fingerprint(name, args)
        res_str = str(result or "")
        is_err = res_str.lower().startswith("error:") or "exit code 1" in res_str.lower()[:40]
        self._history.append((name, fp))

        if is_err:
            self._consecutive_errors += 1
        else:
            self._consecutive_errors = 0

        if self._consecutive_errors >= self.max_consecutive_errors:
            return StallCheck(
                stalled=True,
                reason=f"{self._consecutive_errors} consecutive tool errors",
                intervention_prompt=(
                    "Stall breaker triggered: consecutive tool calls are failing. "
                    "Re-read the exact error, inspect workspace paths/schemas, and change strategy."
                ),
            )

        # Check consecutive identical calls
        hist = list(self._history)
        if len(hist) >= self.max_identical_calls:
            tail = hist[-self.max_identical_calls :]
            if all(item == tail[0] for item in tail):
                return StallCheck(
                    stalled=True,
                    reason=f"identical call to {name!r} repeated {self.max_identical_calls} times",
                    intervention_prompt=(
                        f"Stall breaker triggered: you called {name!r} with identical arguments "
                        f"{self.max_identical_calls} times. Do not repeat the same call; "
                        "advance to the next engineering step or adjust parameters."
                    ),
                )

        # Check A -> B -> A -> B ping-pong cycle
        if len(hist) >= 4 and hist[-1] == hist[-3] and hist[-2] == hist[-4] and hist[-1] != hist[-2]:
            return StallCheck(
                stalled=True,
                reason=f"oscillating 2-cycle detected between {hist[-2][0]!r} and {hist[-1][0]!r}",
                intervention_prompt=(
                    "Stall breaker triggered: oscillating A->B->A->B tool loop detected. "
                    "Summarize current findings and switch to a deterministic calculation or edit."
                ),
            )

        return StallCheck(stalled=False)


def deduplicate_deliverable_paths(
    paths: Sequence[str],
    workdir: str = "",
) -> list[str]:
    """Deduplicates candidate deliverable paths, dropping relative suffixes of fuller paths.

    Example:
        `["/filesystem/proj/output/submission.zip", "output/submission.zip", "submission.zip"]`
        -> `["/filesystem/proj/output/submission.zip"]`.
    """
    wd = posixpath.normpath(workdir.strip()) if workdir and workdir.strip() else ""
    cleaned: list[str] = []
    seen_exact: set[str] = set()
    for raw in paths:
        s = str(raw or "").strip()
        if not s:
            continue
        is_abs = s.startswith("/")
        norm = posixpath.normpath(s)
        if not is_abs:
            norm = norm.lstrip("./")
        if not norm or norm in (".", "/"):
            continue
        if norm not in seen_exact:
            seen_exact.add(norm)
            cleaned.append(norm)

    def _resolve(p: str) -> str:
        if p.startswith("/"):
            return posixpath.normpath(p)
        return posixpath.normpath(posixpath.join(wd, p)) if wd else p

    resolved = [_resolve(p) for p in cleaned]
    keep: list[str] = []
    for i, p in enumerate(cleaned):
        p_low = p.lower()
        r_i = resolved[i].lower()
        is_rel = not p.startswith("/")
        redundant = False
        for j, other in enumerate(cleaned):
            if i == j:
                continue
            o_low = other.lower()
            r_j = resolved[j].lower()
            # Same resolved physical path: prefer absolute or longer/earlier canonical path
            if r_i == r_j:
                if (is_rel and other.startswith("/")) or (
                    is_rel == (not other.startswith("/")) and j < i
                ):
                    redundant = True
                    break
            # Relative path is a strict trailing path suffix of a fuller path (abs or deeper rel)
            if is_rel and (o_low.endswith("/" + p_low) or r_j.endswith("/" + p_low)):
                if other.startswith("/") or len(other) > len(p):
                    redundant = True
                    break
        if not redundant:
            keep.append(p)
    # When a .zip archive deliverable is declared, bare relative filenames without directory
    # separators (other than FINAL_MESSAGE.md or another .zip) are archive members inside the
    # zip rather than standalone loose files on disk.
    if any(p.lower().endswith(".zip") for p in keep):
        keep = [
            p
            for p in keep
            if ("/" in p)
            or p.lower().endswith(".zip")
            or p.lower() == "final_message.md"
        ]
    return keep


@dataclasses.dataclass(frozen=True)
class DeliverableSpec:
    """Declarative specification for one required task deliverable."""

    rel_path: str
    fmt: str = "auto"  # auto | json | csv | dxf | md | txt | py | zip | xlsx | pdf
    required_keys: tuple[str, ...] = ()
    min_rows: int = 1
    allow_placeholders: bool = False
    required_members: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class DeliverableAuditReport:
    """Pre-submission gate output."""

    ok: bool
    checked_files: list[str]
    missing_files: list[str]
    errors: list[str]
    physics_results: dict[str, dict[str, Any]]
    completeness_p: float


PhysicsCheckFn = Callable[[Path], dict[str, Any] | tuple[bool, str]]


class DeliverableOracle:
    """Pre-submission deliverable integrity + physics/constraint verification gate."""

    def __init__(self, specs: Sequence[DeliverableSpec] = ()) -> None:
        self._specs: list[DeliverableSpec] = list(specs)
        self._physics_checks: dict[str, PhysicsCheckFn] = {}

    def add_deliverable(self, spec: DeliverableSpec) -> None:
        self._specs.append(spec)

    def register_physics_check(self, name: str, fn: PhysicsCheckFn) -> None:
        """Registers a callable returning `{'ok': bool, 'errors': [...]}` or `(bool, str)`."""
        self._physics_checks[name] = fn

    @staticmethod
    def _infer_format(path: Path, fmt: str) -> str:
        if fmt != "auto":
            return fmt.lower()
        return path.suffix.lower().lstrip(".") or "txt"

    def _check_single_file(self, root: Path, spec: DeliverableSpec) -> list[str]:
        errs: list[str] = []
        path = Path(spec.rel_path) if spec.rel_path.startswith("/") else (root / spec.rel_path)
        if not path.exists() or not path.is_file():
            return [f"missing deliverable: {spec.rel_path}"]
        if path.stat().st_size == 0:
            return [f"empty deliverable (0 bytes): {spec.rel_path}"]

        fmt = self._infer_format(path, spec.fmt)
        if fmt == "zip":
            try:
                with zipfile.ZipFile(path, "r") as zf:
                    bad = zf.testzip()
                    if bad is not None:
                        errs.append(f"{spec.rel_path}: corrupt zip member CRC {bad}")
                    members = [m for m in zf.namelist() if not m.endswith("/")]
                    if not members:
                        errs.append(f"{spec.rel_path}: zip archive has 0 entries")
                    if spec.required_members:
                        lower_members = [m.lower() for m in members]
                        lower_basenames = [Path(m).name.lower() for m in members]
                        for req in spec.required_members:
                            req_low = req.lower()
                            if req_low.startswith("."):
                                matched = any(m.endswith(req_low) for m in lower_members)
                            else:
                                matched = req_low in lower_members or req_low in lower_basenames
                            if not matched:
                                errs.append(
                                    f"{spec.rel_path}: missing required zip member {req!r}"
                                )
                    if bad is None:
                        for member in members:
                            m_low = member.lower()
                            if m_low.endswith(".xlsx"):
                                errs.extend(
                                    _validate_xlsx_bytes(zf.read(member), f"{spec.rel_path}!{member}")
                                )
                            elif m_low.endswith(".pdf"):
                                errs.extend(
                                    _validate_pdf_bytes(zf.read(member), f"{spec.rel_path}!{member}")
                                )
                            elif m_low.endswith(".json"):
                                def _reject_zip_const(tok: str) -> None:
                                    raise ValueError(f"forbidden JSON constant {tok!r}")

                                try:
                                    raw_json = zf.read(member).decode("utf-8", errors="replace")
                                    data = json.loads(raw_json, parse_constant=_reject_zip_const)
                                    if _contains_non_finite(data):
                                        errs.append(
                                            f"{spec.rel_path}!{member}: contains NaN/Inf numeric value"
                                        )
                                except ValueError as exc:
                                    errs.append(f"{spec.rel_path}!{member}: invalid JSON ({exc})")
            except (zipfile.BadZipFile, OSError) as exc:
                errs.append(f"{spec.rel_path}: invalid zip ({exc})")
            return errs

        if fmt == "xlsx":
            return _validate_xlsx_bytes(path.read_bytes(), spec.rel_path)

        if fmt == "pdf":
            return _validate_pdf_bytes(path.read_bytes(), spec.rel_path)

        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            return [f"whitespace-only deliverable: {spec.rel_path}"]

        if fmt == "json":
            def _reject_const(tok: str) -> None:
                raise ValueError(f"forbidden JSON constant {tok!r}")

            try:
                data = json.loads(text, parse_constant=_reject_const)
                if _contains_non_finite(data):
                    errs.append(f"{spec.rel_path}: contains NaN/Inf numeric value")
                if spec.required_keys and isinstance(data, dict):
                    for key in spec.required_keys:
                        if key not in data:
                            errs.append(f"{spec.rel_path}: missing required JSON key {key!r}")
            except ValueError as exc:
                errs.append(f"{spec.rel_path}: invalid JSON ({exc})")

        elif fmt == "csv":
            try:
                rows = list(csv.reader(text.splitlines()))
                if len(rows) < max(1, spec.min_rows + 1):
                    errs.append(
                        f"{spec.rel_path}: expected header + >= {spec.min_rows} row(s), got {len(rows)} line(s)"
                    )
                for r_idx, row in enumerate(rows, start=1):
                    for cell in row:
                        if _NAN_INF_RE.search(cell):
                            errs.append(f"{spec.rel_path}:L{r_idx}: NaN/Inf token in CSV cell {cell!r}")
                            break
            except csv.Error as exc:
                errs.append(f"{spec.rel_path}: invalid CSV ({exc})")

        elif fmt == "dxf":
            upper = text.upper()
            if "SECTION" not in upper or "ENTITIES" not in upper or "EOF" not in upper:
                errs.append(f"{spec.rel_path}: invalid DXF structure (requires SECTION, ENTITIES, EOF)")
            if _NAN_INF_RE.search(text):
                errs.append(f"{spec.rel_path}: NaN/Inf coordinate detected in DXF")

        elif fmt == "py":
            try:
                ast.parse(text, filename=spec.rel_path)
            except SyntaxError as exc:
                errs.append(f"{spec.rel_path}: Python syntax error ({exc})")

        elif fmt in ("md", "txt") and _NAN_INF_RE.search(text):
            errs.append(f"{spec.rel_path}: NaN/Inf value found in report text")

        if not spec.allow_placeholders and _PLACEHOLDER_RE.search(text):
            errs.append(f"{spec.rel_path}: unresolved placeholder token (TBD/TBA/XXX/TODO/FIXME)")

        return errs

    def verify(self, workdir: str | Path) -> DeliverableAuditReport:
        """Runs all deliverable file checks and registered physics checks."""
        root = Path(workdir).resolve()
        checked: list[str] = []
        missing: list[str] = []
        errors: list[str] = []
        passed_files = 0

        for spec in self._specs:
            checked.append(spec.rel_path)
            file_errs = self._check_single_file(root, spec)
            if file_errs:
                if any(e.startswith("missing deliverable:") for e in file_errs):
                    missing.append(spec.rel_path)
                errors.extend(file_errs)
            else:
                passed_files += 1

        physics_results: dict[str, dict[str, Any]] = {}
        for name, fn in self._physics_checks.items():
            try:
                res = fn(root)
                if isinstance(res, dict):
                    ok = bool(res.get("ok", False))
                    p_errs = [str(e) for e in (res.get("errors") or [])]
                    physics_results[name] = {"ok": ok, "errors": p_errs, "metrics": res.get("metrics", {})}
                elif isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1])
                    p_errs = [] if ok else [msg]
                    physics_results[name] = {"ok": ok, "errors": p_errs}
                else:
                    ok = bool(res)
                    p_errs = [] if ok else [f"physics check {name!r} returned falsy"]
                    physics_results[name] = {"ok": ok, "errors": p_errs}
                if not ok:
                    errors.extend(f"[{name}] {e}" for e in (p_errs or ["failed"]))
            except Exception as exc:
                physics_results[name] = {"ok": False, "errors": [str(exc)]}
                errors.append(f"[{name}] exception: {exc}")

        total_items = len(self._specs)
        completeness_p = (passed_files / total_items) if total_items > 0 else 1.0
        return DeliverableAuditReport(
            ok=len(errors) == 0,
            checked_files=checked,
            missing_files=missing,
            errors=errors,
            physics_results=physics_results,
            completeness_p=round(completeness_p, 6),
        )
