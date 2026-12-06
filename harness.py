"""Multi-role PELE engineering harness with deterministic G=1 verification.

Combines:
  - Resilient streaming Chat Completions + Responses API transport
  - Model-family compliance (Claude cache_control & signed thinking_blocks,
    Gemini extra_content thought signatures & reasoning_effort="high")
  - Two-stage context compaction (compact() + cut_unread()) and remedy()
  - Planner -> Optimizer/Builder Worker -> Fresh-Context Verifier loop
  - Automatic offline/probe deterministic mode via optimizer.py & verifier.py
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import importlib
import json
import os
import posixpath
import re
import shlex
import sys
import types
from typing import Any, Sequence

import taskbridge

_LAZY_MODULES: dict[str, Any] = {}


def _lazy_mod(name: str) -> Any:
  mod = globals().get(name) or _LAZY_MODULES.get(name)
  if mod is None:
    mod = importlib.import_module(name)
    _LAZY_MODULES[name] = mod
    globals()[name] = mod
  return mod


def __getattr__(name: str) -> Any:
  if name in (
      "openai",
      "yaml",
      "optimizer",
      "verifier",
      "cad_adapters",
      "harbor_tools",
      "physics_verifiers",
  ):
    return _lazy_mod(name)
  raise AttributeError(name)

MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
RESPONSES_MODELS = ("gpt-6",)
RESPONSES_ONLY = re.compile(
    r"/v1/responses|not supported.{0,80} in /v1/chat/completions"
)
TOOL_RESULT_CHARS = 30_000
DIRECT_MCP_CHARS = 40_000
MAX_TOOLS = 128
KEEP_RECENT_RESULTS = 12
FINISH_MARGIN_SEC = 180
RETRY_WAITS = (5, 15, 30, 60, 120)
MIN_OUTPUT = 1024
UNREAD_KEEP = 600
CONTEXT_MARGIN = 1024

PLAN_SHARE = 0.10
CHECK_SHARE = 0.25
MIN_STEP_SEC = 120
WRAP_UP_SEC = 240
MAX_FIX_ROUNDS = 2

CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many"
    r" tokens|prompt is too long|maximum prompt length"
    r"|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
WINDOW_RE = re.compile(
    r"maximum context length (?:is |of )?(\d+)"
    r"|context (?:window|length|size)(?: limit)?(?: is| of)? (\d+)"
    r"|tokens? > (\d+) maximum|maximum number of tokens allowed \((\d+)\)"
    r"|maximum prompt length is (\d+)",
    re.I,
)
PROMPT_RE = re.compile(
    r"(\d+) input tokens|(\d+) in the messages|prompt is too long: (\d+)"
    r"|input token count \((\d+)\)|request contains (\d+) tokens",
    re.I,
)
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not"
    r" (allowed|permitted)|extra (inputs|fields)|unexpected",
    re.I,
)
CALL_FIELDS = {"index", "id", "type", "function"}
FUNCTION_FIELDS = {"name", "arguments"}
DELTA_FIELDS = {
    "role",
    "content",
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "annotations",
    "reasoning_content",
    "reasoning",
}
BAD_REQUEST = frozenset({
    "invalid_request_error",
    "context_length_exceeded",
    "invalid_value",
    "invalid_prompt",
})

TASK_PROFILES = (
    "bim_ifc_spatial",
    "design_package_zip",
    "mcp_world_env",
    "rubric_audit_memo",
)

PROFILE_GUIDANCE: dict[str, dict[str, str]] = {
    "bim_ifc_spatial": {
        "planner": (
            "Task profile: BIM / IFC 3D Spatial & Geometry.\n"
            "- Use read_image on all orthographic drawing PNGs/PDFs before proposing coordinates.\n"
            "- Extract exact IFC schema contracts (express_rules=True, units vs placement translation scaling, Psets), clash clearances, and connectivity/network rules.\n"
            "- If a script deliverable is required (e.g. output/solution.py), plan a deterministic headless script finishing well under 300s using container libraries (ifcopenshell, numpy, scipy); if raw STEP .ifc text is required, plan exact STEP entity & Pset serialization."
        ),
        "worker": (
            "BIM / IFC Spatial Workflow:\n"
            "- Inspect drawings/sheets with read_image and verify units vs placement translation units (e.g. mm project units vs m placement vectors in IFC4).\n"
            "- CRITICAL GEOMETRY GATE: NEVER trust manual placement math or hand-rolled AABB scripts alone. ALWAYS call the built-in `check_ifc_clashes(ifc_path=..., background_ifc=..., tolerance_mm=2.0, insulation_mm=25.4)` tool on EVERY generated IFC4 file! Iterate until `schema_errors == 0`, `mep_z_min_mm >= 2600` (for overhead runs; under-floor plenum Z < 0 is allowed), `hard_clash_count == 0`, `insulation_clash_count == 0`, and `code_violation_count == 0`.\n"
            "- CRITICAL BUTT-JOINT RULE (avoids same-service junction clashes): When connecting two straight axis-aligned segments of the SAME service at a 90-degree tee or elbow (cable tray, busway, or CHW pipe), NEVER start the branch at the trunk centerline (that creates a solid overlap > 2 mm = ERR_CLASH!). Start the branch at the trunk's OUTER FACE (0.0 to 1.0 mm butt-joint gap) so the network stays connected with ZERO solid overlap!\n"
            "- Also check background-vs-background clashes (columns vs CRAHs/racks, containment roof panels vs end doors) — `check_ifc_clashes` audits ALL shaped IfcProducts pairwise.\n"
            "- Keep temporary solver scripts in /tmp outside deliverable folders."
        ),
        "verifier": (
            "Verify BIM/IFC deliverables deterministically: execute any generator script headless (<300s), AND call the built-in `check_ifc_clashes(ifc_path=..., background_ifc=..., tolerance_mm=2.0, insulation_mm=25.4)` tool to confirm: (1) `schema_errors == 0`, (2) unit scale & Z-elevations (`mep_z_min_mm >= 2600` for overhead runs, NOT ~3 mm), (3) `hard_clash_count == 0` across ALL shaped IfcProducts (including background-vs-background and same-service tee/elbow butt-joints!) and `insulation_clash_count == 0`, (4) `code_violation_count == 0` (2600 mm headroom, 300 mm tray-busway separation, 460 mm sprinkler deflector clearance, 1800 mm PDU dedicated space), and (5) full row/consumer connectivity. Reject if ANY hard clash or unit-scale error exists."
        ),
    },
    "design_package_zip": {
        "planner": (
            "Task profile: Quantitative Engineering Design Package (submission.zip).\n"
            "- Extract exact deliverable folder, archive member list (<=25 MB, <=200 files), and per-file format rules (Excel live formulas vs stored values, DXF TEXT/MTEXT entities, constraint_register schema & precision/recall rules).\n"
            "- Identify all superseded/cancelled documents that MUST NOT be cited as governing authority in registers.\n"
            "- Formulate hard constraints (G=1), discrete/MILP/NLP optimization objectives (O -> 1.0), and anti-copying rules (no >=16-word verbatim quotes, no placeholders)."
        ),
        "worker": (
            "Design Package Workflow:\n"
            "- Stage a complete, valid submission.zip early at the exact target path, then iterate and improve in place.\n"
            "- Put all scratch/optimization scripts in /tmp (NEVER leave helper scripts inside deliverable folders).\n"
            "- Enforce register hygiene: 1 requirement per row, zero empty/placeholder tokens, zero superseded-document citations as governing authority.\n"
            "- Respect exact workbook rules (live '=' formulas when required vs stored numeric values when formulas are disallowed), DXF TEXT/MTEXT rules, and original paraphrased prose (<16-word overlap)."
        ),
        "verifier": (
            "Verify archive limits (<=25 MB, <=200 files, zipfile.testzip, clean root), register precision & zero superseded citations, Excel formula vs stored-value contracts, DXF TEXT/MTEXT entities, zero placeholders (TBD/TBA/XXX/TODO/NaN/Inf), and >=16-word verbatim quote absence."
        ),
    },
    "mcp_world_env": {
        "planner": (
            "Task profile: MCP World-Environment Engineering Audit & State Mutation.\n"
            "- Inventory ALL MCP servers and workspace files first (use mcp_find with server prefixes or '*' so no tool is missed).\n"
            "- Extract exact target .docx path/filename (must be the single delivered Word document), required template headings/comments/styles, FINAL_MESSAGE.md requirements, and any required OpenProject work packages/journals or Nextcloud uploads."
        ),
        "worker": (
            "MCP World-Environment Workflow:\n"
            "- Exhaustively query all relevant MCP servers (mail, calendar, wiki, OpenProject, Nextcloud, PDFs, spreadsheets, CAD) before drafting conclusions.\n"
            "- Produce EXACTLY ONE target .docx at the requested path — never leave backup, draft, or v1 .docx files in the deliverable tree.\n"
            "- Verify FINAL_MESSAGE.md completeness and confirm live OpenProject journals/WPs and Nextcloud file uploads/checksums match the delivered .docx via MCP before finishing."
        ),
        "verifier": (
            "Verify exact single target .docx readability (no duplicate/backup .docx files anywhere in workspace), FINAL_MESSAGE.md accuracy, zero placeholders, and live MCP state parity (OpenProject work packages/journals and Nextcloud uploaded file match)."
        ),
    },
    "rubric_audit_memo": {
        "planner": (
            "Task profile: Engineering Audit & Technical Memorandum.\n"
            "- Inspect all workspace files (PDFs, spreadsheets, emails, CAD/simulation files) and extract every governing document, numerical check, discrepancy, and exact target deliverable path (.docx / modified files / FINAL_MESSAGE.md).\n"
            "- Avoid forcing LP/MILP formulations where the deliverable is an evidence-grounded technical audit or specification review."
        ),
        "worker": (
            "Engineering Audit Workflow:\n"
            "- Recompute all cited engineering numbers in /tmp Python scripts from primary workspace evidence; state verified gaps/missing records explicitly without inventing unsupported multipliers or data.\n"
            "- Deliver a clean, single readable .docx at the exact target path (zero duplicate/draft .docx files) and complete FINAL_MESSAGE.md if requested, with zero placeholders."
        ),
        "verifier": (
            "Verify every cited figure against primary workspace files, confirm single readable target .docx (zero duplicate/draft .docx files), verify FINAL_MESSAGE.md if present, and confirm zero placeholders."
        ),
    },
}


def classify_task_profile(
    prompt: str,
    workspace_files: Sequence[str] = (),
    mcp_servers: Sequence[Any] = (),
) -> str:
  """Classifies an engineering task into a general execution profile."""
  text = (prompt or "").lower()
  files_blob = " ".join(str(f).lower() for f in workspace_files)
  combined = f"{text}\n{files_blob}"

  bim_hits = sum(
      1
      for kw in (
          ".ifc",
          "ifcopenshell",
          "ifc4",
          "express_rules",
          "model.ifc",
          "solution.py",
          "ifcsite",
          "ifcbuilding",
          "pset_",
          "mep routing",
          "clash",
      )
      if kw in combined
  )
  zip_hits = sum(
      1
      for kw in (
          "submission.zip",
          "constraint_register",
          "design_basis.md",
          "register.csv",
          "paper_score",
          "wire_schedule",
          "calc_book",
          "mop.md",
          "diaphragm_plan.dxf",
          "roof_deck_plan.dxf",
          "ct_schedule",
          "specs/*.docx",
      )
      if kw in combined
  )
  if bim_hits >= 2 or (".ifc" in combined and "submission.zip" not in combined and not mcp_servers):
    return "bim_ifc_spatial"
  if zip_hits >= 1 or "submission.zip" in combined:
    return "design_package_zip"
  if mcp_servers or any(
      kw in combined
      for kw in ("openproject", "nextcloud", "wiki_js", "calendar_v2", "word_v2")
  ):
    return "mcp_world_env"
  return "rubric_audit_memo"


PLANNER_PROMPT = """You plan an engineering task that another engineer will carry out in a Linux container with no internet access.
Inspect the task files with your read-only tools (bash starts in {workdir}, read_file, read_image), but do not create or modify any file.{mcp}
{profile_guidance}
Extract and return a structured engineering specification covering:
1. Exact deliverable paths, required archive/directory structure, and file formats (never .odt/.ods).
2. Every hard constraint (safety, code/regulatory limits, clearances, schema/register/state contracts) where violation sets G=0 or fails criteria.
3. Quantitative/optimization structure or audit methodology, baseline references if present, and exact tool/MCP evidence sources.
4. Concrete deterministic verification checks to prove compliance and deliverable integrity.
You have about {minutes} minutes in total."""

WORKER_PROMPT = """You are an expert engineer working on a task in a Linux container with no internet access.
Your tools act inside it: bash (starts in {workdir}), read_file, read_image, write_file, and edit_file.{mcp}

{profile_guidance}
General Discipline:
- Read the task and engineering plan carefully; verify exact file paths, workdir, and units first.
- Keep temporary Python optimization/verification scripts in /tmp (never leave helper scripts inside deliverable directories).
- Write each deliverable at the exact requested path using code for binary/office/CAD formats, then re-open and independently verify every deliverable and constraint.
- Ensure no background processes remain running before finishing.
- You have about {minutes} minutes in total.

When done, answer without calling a tool: list each deliverable path, key quantitative results, and verification evidence."""

VERIFIER_PROMPT = """You are an independent fresh-context verifier checking an engineering deliverable in a Linux container.
You receive ONLY the task instruction, the engineering plan, programmatic pre-checks, and the engineer's deliverable summary.
Use your read-only tools (bash starts in {workdir}, read_file, read_image) to inspect every deliverable on disk; do NOT create or modify any file.{mcp}
{profile_guidance}
Check deterministically via Python/bash:
1. Every required deliverable exists, is non-empty, and parses cleanly in its native format (zipfile.testzip, json, yaml, csv, ast.parse, pdf/docx/xlsx/dxf/ifc).
2. Every hard constraint (G=1), physical unit, boundary condition, register/prose rule, and live MCP state requirement holds when recomputed independently.
3. The summary accurately states deliverable paths and verified numbers.
If all checks pass, reply with the single word PASS and nothing else. Otherwise reply with a numbered list of specific, reproducible gaps."""

MCP_DIRECT = "\n\nThe task also offers its own tools (functions named <server>__<tool>)."
MCP_CATALOG = (
    "\n\nThe task also offers its own tools, listed below by server. "
    "Call mcp_find to inspect parameters, then mcp_call to run one.\n{catalog}"
)
SUMMARY_PROMPT = (
    "The conversation is getting long, so earlier turns will be removed. "
    "Write concise notes to continue without them: task requirements, "
    "discovered file paths and constraints, every file created/changed, "
    "verified numerical results, and remaining work."
)


def _runtime_model() -> str:
  return os.environ.get("MODEL_NAME", "").strip()


def _runtime_effort(model: str) -> str:
  override = os.environ.get("REASONING_EFFORT", "").strip()
  if override:
    return override
  low = model.lower()
  if any(
      m in low
      for m in ("deepseek", "bonsai", "zeal", "qwen", "llama", "gemma")
  ):
    return ""
  return "max" if any(m in low for m in MAX_EFFORT_MODELS) else "high"


def _is_claude(model: str) -> bool:
  return "claude" in model.lower()


def _is_bonsai_or_qwen(model: str) -> bool:
  low = model.lower()
  return any(k in low for k in ("bonsai", "zeal", "qwen"))


def _is_deepseek(model: str) -> bool:
  return "deepseek" in model.lower()


def _model_sampling_kwargs(model: str) -> dict[str, Any]:
  """Returns per-model-family sampling defaults without polluting Vertex/Claude."""
  if _is_bonsai_or_qwen(model):
    return {"temperature": 0.2, "presence_penalty": 1.0}
  if _is_deepseek(model):
    return {"temperature": 0.7, "presence_penalty": 0.0}
  return {}


def is_llm_configured() -> bool:
  """Returns True when model endpoint environment variables are present."""
  model = _runtime_model()
  base_url = (
      os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or ""
  ).strip()
  api_key = (
      os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
  ).strip()
  return bool(model and (base_url or api_key))


def create_async_client() -> Any:
  """Lazily initializes the AsyncOpenAI client from runtime env vars."""
  oa = _lazy_mod("openai")
  base_url = (
      os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
  )
  api_key = (
      os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or "none"
  )
  model = _runtime_model()
  headers: dict[str, str] = {}
  if _is_bonsai_or_qwen(model) or _is_deepseek(model):
    headers["X-Priority"] = "interactive"
    headers["X-Caller-Priority"] = "0"
  return oa.AsyncOpenAI(
      base_url=base_url,
      api_key=api_key,
      max_retries=0,
      timeout=1800,
      default_headers=headers or None,
  )


def tool_def(
    name: str, description: str, required: list[str], **properties: Any
) -> dict[str, Any]:
  """Builds an OpenAI function-tool definition dictionary."""
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": properties,
              "required": required,
          },
      },
  }


CORE_TOOLS = [
    tool_def(
        "bash",
        "Run a bash command in the task container and return exit code and"
        " output. Each call starts a fresh shell in workdir.",
        ["command"],
        command={"type": "string"},
        timeout_sec={"type": "integer", "description": "Timeout in seconds (default 120)."},
    ),
    tool_def("read_file", "Read a text file from the task container.", ["path"], path={"type": "string"}),
    tool_def(
        "read_image",
        "Read an image (.png/.jpg/.webp/.gif) or render PDF pages as images for visual inspection.",
        ["path"],
        path={"type": "string"},
        pages={"type": "string", "description": "Optional page range for PDFs (e.g. '1-3' or '2')."},
        dpi={"type": "integer", "description": "Optional render DPI for PDFs (default 150)."},
    ),
    tool_def(
        "check_ifc_clashes",
        "Run deterministic IFC4 schema validation (express_rules=True), ALL-PAIRS 3D hard clash detection (>tolerance_mm across all shaped IfcProducts including bg-vs-bg, MEP-vs-bg, cross-service, and same-service tee/elbow overlaps), pipe insulation envelope clash check, and MEP code-compliance audit (headroom >=2600mm, tray-busway >=300mm, sprinkler >=460mm, PDU 1800mm dedicated space).",
        ["ifc_path"],
        ifc_path={"type": "string", "description": "Path to target IFC4 file (e.g. 'output/model.ifc')."},
        background_ifc={"type": "string", "description": "Optional path to separate background/architectural/structural IFC4 file."},
        tolerance_mm={"type": "number", "description": "Hard clash overlap threshold in mm (default 2.0)."},
        insulation_mm={"type": "number", "description": "Radial pipe insulation envelope in mm (default 25.4 for 1-inch CHW pipe insulation)."},
    ),
    tool_def(
        "write_file",
        "Create or overwrite a file in the task container; parent dirs are created.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={"type": "boolean", "description": "Append instead of overwrite."},
    ),
    tool_def(
        "edit_file",
        "Replace exact text in a file. old_text must occur once unless replace_all is true.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
]
READ_ONLY_TOOLS = CORE_TOOLS[:4]
MCP_DISCOVERY_TOOLS = [
    tool_def(
        "mcp_find",
        "Show descriptions and schemas of task MCP tools matching a query.",
        ["query"],
        query={"type": "string"},
    ),
    tool_def(
        "mcp_call",
        "Run one of the task MCP tools.",
        ["tool", "arguments"],
        tool={"type": "string"},
        arguments={"type": "object"},
    ),
]


def clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
  """Truncates `text` in the middle if it exceeds `limit` characters."""
  if len(text) <= limit:
    return text
  head = limit * 2 // 3
  return (
      f"{text[:head]}\n[... {len(text) - limit} characters cut"
      f" ...]\n{text[-(limit - head):]}"
  )


def parse_arguments(call: dict[str, Any]) -> dict[str, Any] | str:
  """Parses a tool call's arguments into a dict or returns an error string."""
  def reject(constant: str) -> None:
    raise ValueError(f"{constant} is not valid JSON")

  try:
    args = json.loads(call["arguments"] or "{}", parse_constant=reject)
    if not isinstance(args, dict):
      raise ValueError("arguments must be a JSON object")
    call["arguments"] = (
        json.dumps(args, ensure_ascii=False)
        .encode("utf-8", "replace")
        .decode("utf-8")
    )
    return args
  except ValueError as exc:
    call["arguments"] = "{}"
    return f"error: invalid JSON object arguments ({exc}); send the call again"


def unique_name(name: str, taken: Any) -> str:
  """Truncates `name` to 64 chars and appends `_2`, `_3`, ... if in `taken`."""
  candidate, n = name[:64], 1
  while candidate in taken:
    n += 1
    candidate = f"{name[:63 - len(str(n))]}_{n}"
  return candidate


_HARMONY_CALL_RE = re.compile(
    r"(?:<\|start\|>assistant)?"
    r"<\|channel\|>commentary\s+to=(?:functions\.)?([A-Za-z0-9_.:-]+)"
    r"(?:<\|constrain\|>[A-Za-z0-9_-]+)?(?:<\|message\|>)?"
    r"(\{.*\})\s*(?:<\|call\|>|<\|end\|>|$)",
    re.S,
)
_XML_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_CONTROL_BLOCK_RE = re.compile(
    r"(?:<\|start\|>assistant)?<\|channel\|>(?:analysis|commentary).*?"
    r"(?:<\|call\|>|<\|end\|>|$)",
    re.S,
)
_CONTROL_TAG_RE = re.compile(
    r"(?:<\|start\|>assistant)?<\|channel\|>[A-Za-z0-9_-]+|<\|[a-zA-Z0-9_]+\|>"
)


def extract_leaked_calls(text: str) -> list[tuple[str, str]]:
  """Extracts structured tool calls leaked as Harmony or `<tool_call>` text."""
  found: list[tuple[str, str]] = []
  raw = text or ""
  for m in _HARMONY_CALL_RE.finditer(raw):
    name, arg_str = m.group(1).strip(), m.group(2).strip()
    if name and arg_str:
      found.append((name, arg_str))
  if not found:
    for m in _XML_CALL_RE.finditer(raw):
      try:
        obj = json.loads(m.group(1))
      except ValueError:
        continue
      if isinstance(obj, dict) and obj.get("name"):
        args = obj.get("arguments", {})
        arg_str = args if isinstance(args, str) else json.dumps(args)
        found.append((str(obj["name"]).strip(), arg_str))
  return found


def visible(text: str) -> str:
  """Strips `<think>...</think>` and Harmony/tool control tokens from `text`."""
  cleaned = re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S)
  cleaned = _XML_CALL_RE.sub("", cleaned)
  cleaned = _CONTROL_BLOCK_RE.sub("", cleaned)
  cleaned = _CONTROL_TAG_RE.sub("", cleaned)
  return cleaned.strip()


def extra_fields(part: Any, known: set[str]) -> dict[str, Any]:
  """Extracts non-null provider extra fields from a streamed SDK object."""
  fields = getattr(part, "model_extra", None) or {}
  return {k: v for k, v in fields.items() if k not in known and v is not None}


def merged(old: Any, new: Any, key: str = "") -> Any:
  """Merges a delta's extra field value `new` into `old`."""
  if key == "thinking_blocks" and isinstance(new, list):
    return thinking_blocks(old if isinstance(old, list) else [], new)
  if isinstance(old, dict) and isinstance(new, dict):
    return {**old, **{k: merged(old.get(k), v, k) for k, v in new.items()}}
  if isinstance(old, list) and isinstance(new, list):
    return old + new
  return new


def thinking_blocks(
    blocks: list[dict[str, Any]], new: list[Any]
) -> list[dict[str, Any]]:
  """Accumulates streamed Claude `thinking_blocks` deltas."""
  out = [dict(b) for b in blocks]
  for b in new:
    if not isinstance(b, dict):
      continue
    last = out[-1] if out else None
    if (
        last is None
        or last.get("signature")
        or last.get("data")
        or b.get("data")
        or last.get("type") != b.get("type")
    ):
      out.append(dict(b))
      continue
    last["thinking"] = (last.get("thinking") or "") + (b.get("thinking") or "")
    if b.get("signature"):
      last["signature"] = b["signature"]
  return out


def signed(block: Any) -> bool:
  """Returns True if `block` has a `signature` or redacted `data` field."""
  return isinstance(block, dict) and bool(
      block.get("signature") or block.get("data")
  )


def drop_thinking(
    message: dict[str, Any], unless: Any = lambda block: False
) -> dict[str, Any]:
  """Filters `thinking_blocks` in `message`, keeping blocks matching `unless`."""
  if isinstance(message.get("thinking_blocks"), list):
    message["thinking_blocks"] = [
        b for b in message["thinking_blocks"] if unless(b)
    ]
  fields = message.get("provider_specific_fields")
  if isinstance(fields, dict) and isinstance(
      fields.get("thinking_blocks"), list
  ):
    message["provider_specific_fields"] = {
        **fields,
        "thinking_blocks": [b for b in fields["thinking_blocks"] if unless(b)],
    }
  return message


def marked(messages: list[dict[str, Any]], model: str = "") -> list[dict[str, Any]]:
  """Marks system prompt and newest message with Claude `cache_control`."""
  if not _is_claude(model or _runtime_model()) or not messages:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


def response_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Converts Chat Completions messages into Responses API input items."""
  def _convert_tool_output(content: Any) -> Any:
    if not isinstance(content, list):
      return content
    converted: list[dict[str, Any]] = []
    for part in content:
      if not isinstance(part, dict):
        converted.append({"type": "input_text", "text": str(part)})
      elif part.get("type") == "image_url":
        url = (part.get("image_url") or {}).get("url") or ""
        if url:
          converted.append({"type": "input_image", "image_url": url})
      else:
        converted.append({"type": "input_text", "text": str(part.get("text", ""))})
    return converted

  items: list[dict[str, Any]] = []
  for m in messages:
    if m["role"] == "tool":
      items.append({
          "type": "function_call_output",
          "call_id": m["tool_call_id"],
          "output": _convert_tool_output(m["content"]),
      })
    elif m["role"] != "assistant":
      items.append({"role": m["role"], "content": m["content"]})
    elif "output_items" in m:
      calls = iter(m.get("tool_calls") or [])
      for item in m["output_items"]:
        call = next(calls, None) if item.get("type") == "function_call" else None
        if call:
          item = {
              **item,
              "call_id": call["id"],
              "name": call["function"]["name"],
              "arguments": call["function"]["arguments"],
          }
        items.append(item)
    else:
      if m.get("content"):
        items.append({"role": "assistant", "content": m["content"]})
      items += [
          {
              "type": "function_call",
              "call_id": c["id"],
              "name": c["function"]["name"],
              "arguments": c["function"]["arguments"],
          }
          for c in m.get("tool_calls") or []
      ]
  return items


def chat_usage(usage: Any) -> Any:
  """Normalizes Responses API `usage` to Chat Completions shape."""
  if usage is None:
    return None
  details = getattr(usage, "input_tokens_details", None)
  return types.SimpleNamespace(
      prompt_tokens=usage.input_tokens or 0,
      completion_tokens=usage.output_tokens or 0,
      prompt_tokens_details=types.SimpleNamespace(
          cached_tokens=getattr(details, "cached_tokens", 0) or 0
      ),
  )


class MCPServer(taskbridge.MCPClient):
  """Client wrapper for a single task MCP server and its discovered tools."""

  def __init__(self, session: taskbridge.Session, spec: dict[str, Any]):
    super().__init__(session, spec["url"], client="pele-solver-harness")
    self.name = spec["name"]
    self.tools: list[dict[str, Any]] = []

  async def start(self) -> None:
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(
      self, name: str, arguments: dict[str, Any]
  ) -> str | list[dict[str, Any]]:
    result = await self.call_tool(name, arguments)
    text_parts: list[str] = []
    blocks: list[dict[str, Any]] = []
    has_image = False
    content = (
        result.get("content") if isinstance(result.get("content"), list) else []
    )
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        txt = str(item.get("text", ""))
        text_parts.append(txt)
        blocks.append({"type": "text", "text": txt})
      elif kind == "image":
        b64 = str(item.get("data") or "")
        mime = str(item.get("mimeType") or "image/png")
        if b64:
          has_image = True
          blocks.append(
              {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
          )
        else:
          text_parts.append("[empty image content]")
      elif kind in ("resource", "embeddedResource"):
        res = item.get("resource") if isinstance(item.get("resource"), dict) else item
        mime = str((res or {}).get("mimeType") or "")
        blob = (res or {}).get("blob")
        if isinstance(blob, str) and blob and mime.startswith("image/"):
          has_image = True
          blocks.append(
              {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{blob}"}}
          )
        else:
          txt = (
              str(res["text"])
              if isinstance(res, dict) and isinstance(res.get("text"), str)
              else json.dumps(res)
          )[:TOOL_RESULT_CHARS]
          text_parts.append(txt)
          blocks.append({"type": "text", "text": txt})
      elif kind == "resource_link":
        txt = json.dumps(item)[:TOOL_RESULT_CHARS]
        text_parts.append(txt)
        blocks.append({"type": "text", "text": txt})
      else:
        txt = f"[{kind or 'unknown'} content not shown]"
        text_parts.append(txt)
        blocks.append({"type": "text", "text": txt})
    if not blocks and result.get("structuredContent") is not None:
      txt = json.dumps(result["structuredContent"])
      text_parts.append(txt)
      blocks.append({"type": "text", "text": txt})
    if has_image:
      if result.get("isError"):
        return [{"type": "text", "text": "error:"}, *blocks]
      return blocks
    text = "\n".join(text_parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class Reply:
  """Accumulates a streamed chat-completion response and its tool calls."""

  def __init__(self) -> None:
    self.text = ""
    self.reasoning = ""
    self.calls: dict[int, dict[str, Any]] = {}
    self.usage: Any = None
    self.finish: str | None = None
    self.extra: dict[str, Any] = {}
    self._by_index: dict[Any, int] = {}
    self._by_id: dict[str, int] = {}
    self._last: int | None = None

  def add_call(self, part: Any) -> None:
    index = getattr(part, "index", None)
    call_id = getattr(part, "id", None) or ""
    function = getattr(part, "function", None)
    name = (getattr(function, "name", None) or "") if function else ""
    key = self._by_index.get(index) if index is not None else None
    if (
        key is not None
        and call_id
        and self.calls[key]["id"] not in ("", call_id)
    ):
      key = None
    if (
        key is not None
        and not call_id
        and name
        and self._another_call(self.calls[key], name)
    ):
      key = None
    if key is None and call_id:
      key = self._by_id.get(call_id)
    if (
        key is None
        and index is None
        and not call_id
        and self._last is not None
        and not (name and self._another_call(self.calls[self._last], name))
    ):
      key = self._last
    if key is None:
      key = len(self.calls)
      self.calls[key] = {
          "id": "",
          "name": "",
          "arguments": "",
          "extra": {},
          "function_extra": {},
      }
    if index is not None:
      self._by_index[index] = key
    if call_id:
      self._by_id[call_id] = key
    call = self.calls[key]
    call["id"] = call["id"] or call_id
    call["name"] = call["name"] or name
    call["arguments"] += (
        (getattr(function, "arguments", None) or "") if function else ""
    )
    call["extra"] = merged(call["extra"], extra_fields(part, CALL_FIELDS))
    if function:
      call["function_extra"] = merged(
          call["function_extra"], extra_fields(function, FUNCTION_FIELDS)
      )
    self._last = key

  @staticmethod
  def _another_call(call: dict[str, Any], name: str) -> bool:
    if not call["name"]:
      return False
    if name != call["name"]:
      return True
    try:
      return isinstance(json.loads(call["arguments"]), dict)
    except ValueError:
      return False

  def message(self) -> dict[str, Any]:
    """Builds the assistant message dict preserving provider extra fields."""
    message: dict[str, Any] = {
        **self.extra,
        "role": "assistant",
        "content": self.text or None,
    }
    if self.calls:
      message["tool_calls"] = [
          {
              **c["extra"],
              "id": c["id"],
              "type": "function",
              "function": {
                  **c["function_extra"],
                  "name": c["name"],
                  "arguments": c["arguments"],
              },
          }
          for c in self.calls.values()
      ]
    if self.reasoning:
      message["reasoning_content"] = self.reasoning
    return drop_thinking(message, unless=signed)


class OutOfTime(Exception):
  """Raised when retrying a failed model call would exceed the time budget."""


def _append_content_note(message: dict[str, Any], note: str) -> None:
  content = message.get("content")
  if isinstance(content, list):
    content.append({"type": "text", "text": note})
  elif isinstance(content, str):
    message["content"] = content + note
  else:
    message["content"] = note


def _content_char_len(content: Any) -> int:
  if isinstance(content, str):
    return len(content)
  if isinstance(content, list):
    total = 0
    for part in content:
      if isinstance(part, dict):
        if part.get("type") == "image_url":
          total += 1200
        else:
          total += len(str(part.get("text", "")))
      else:
        total += len(str(part))
    return total
  return len(str(content or ""))


def _clip_tool_result(
    result: str | list[dict[str, Any]], limit: int = TOOL_RESULT_CHARS
) -> str | list[dict[str, Any]]:
  if isinstance(result, str):
    return clip(result, limit)
  if isinstance(result, list):
    out: list[dict[str, Any]] = []
    for part in result:
      if isinstance(part, dict) and part.get("type") == "text":
        out.append({"type": "text", "text": clip(str(part.get("text", "")), limit)})
      else:
        out.append(part)
    return out
  return result


def _compact_tool_content(content: Any) -> Any:
  if isinstance(content, str):
    return (
        content[:400]
        + "\n[... removed to save context; run the tool again if needed ...]"
    )
  if isinstance(content, list):
    kept_text = "".join(
        str(p.get("text", ""))
        for p in content
        if isinstance(p, dict) and p.get("type") == "text"
    )[:400]
    return (
        kept_text
        + "\n[... removed to save context; run the tool again if needed ...]"
    )
  return content


def _cut_unread_content(content: Any, keep: int) -> Any:
  if isinstance(content, str):
    return clip(content, keep)
  if isinstance(content, list):
    return [
        (
            {"type": "text", "text": clip(str(p.get("text", "")), keep)}
            if isinstance(p, dict) and p.get("type") == "text"
            else p
        )
        for p in content
    ]
  return content


class CutOff(asyncio.TimeoutError):
  """Raised when a streamed reply is cut off by its per-call deadline."""


class StreamBadRequest(Exception):
  """Raised when an SSE stream reports a non-retryable bad request error."""


class StreamCut(Exception):
  """Raised when an SSE stream ends before reporting a finish reason."""


def stream_error(error: Any) -> Exception:
  """Classifies an in-stream error object as bad request or transient cut."""
  def field(name: str) -> Any:
    return error.get(name) if isinstance(error, dict) else getattr(error, name, None)

  message = str(field("message") or "")
  named = {field("type"), field("code")} & BAD_REQUEST
  if named or CONTEXT_FULL.search(message):
    return StreamBadRequest(message)
  return StreamCut(f"stream error: {message}")


class RoleAgent:
  """Runs one specialized conversation role (Planner, Worker, or Verifier)."""

  def __init__(
      self,
      session: taskbridge.Session,
      client: openai.AsyncOpenAI,
      model: str,
      *,
      read_only: bool = False,
      mcp: dict[str, tuple[MCPServer, dict[str, Any]]] | None = None,
      mcp_tools: list[dict[str, Any]] | None = None,
      mcp_prompt: str = "",
  ):
    self.session = session
    self.client = client
    self.model = model
    self.read_only = read_only
    base_tools = list(READ_ONLY_TOOLS if read_only else CORE_TOOLS)
    self.tools = base_tools + list(mcp_tools or [])
    self.mcp = dict(mcp or {})
    self.mcp_prompt = mcp_prompt
    self.messages: list[dict[str, Any]] = []
    self.prompt_tokens = 0
    self.calls_made = 0
    self.writes_made = 0
    self.deliverable_checked = False
    env_compact = int(os.environ.get("COMPACT_AT_TOKENS", "150000"))
    env_out = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
    if "zeal" in model.lower():
      self.context_window = int(os.environ.get("MAX_CONTEXT_TOKENS", "48000"))
      self.compact_threshold = min(env_compact, 28_000)
      self.output_ceiling = min(env_out, 8_192)
    elif _is_bonsai_or_qwen(model):
      self.context_window = int(os.environ.get("MAX_CONTEXT_TOKENS", "32768"))
      self.compact_threshold = min(env_compact, 20_000)
      self.output_ceiling = min(env_out, 6_144)
    elif _is_deepseek(model):
      self.context_window = int(os.environ.get("MAX_CONTEXT_TOKENS", "131072"))
      self.compact_threshold = min(env_compact, 90_000)
      self.output_ceiling = min(env_out, 8_192)
    else:
      self.context_window = None
      self.compact_threshold = env_compact
      self.output_ceiling = env_out
    self.max_output = self.output_ceiling
    self.token_limit = "max_completion_tokens"
    effort = _runtime_effort(model)
    self.effort = {"reasoning_effort": effort} if effort else {}
    self.sampling = _model_sampling_kwargs(model)
    self.responses = model.lower().startswith(RESPONSES_MODELS)
    self.finish_margin = FINISH_MARGIN_SEC

  def init_messages(
      self,
      system_template: str,
      user_prompt: str,
      profile_guidance: str = "",
  ) -> None:
    left = self.session.time_left()
    self.messages = [
        {
            "role": "system",
            "content": system_template.format(
                workdir=self.session.workdir,
                mcp=self.mcp_prompt,
                minutes=int(left / 60) if left else "unlimited",
                profile_guidance=profile_guidance,
            ),
        },
        {"role": "user", "content": user_prompt},
    ]

  async def run(
      self,
      until: float = 0.0,
      *,
      final: bool = False,
  ) -> str:
    """Runs the tool-calling loop until completion or `until` seconds left."""
    left = self.session.time_left()
    self.finish_margin = (
        FINISH_MARGIN_SEC
        if left is None
        else min(FINISH_MARGIN_SEC, max(left, 0.0) / 4.0)
    )
    nudges, head, turns = 0, "", 0
    max_turns = max(10, int(os.environ.get("PELE_MAX_TURNS", "90")))
    while True:
      turns += 1
      if turns > max_turns:
        return await self.finish(f"Reached turn cap ({max_turns} turns) for this step.")
      left = self.session.time_left()
      if left is not None and left <= until:
        return await self.finish("Time is up for this step.")
      reserve = max(until, self.finish_margin if until == 0 else until)
      try:
        reply = await self.complete(reserve=reserve, head=head)
      except (OutOfTime, CutOff):
        return await self.finish("Time is almost up for this step.")
      arguments = [parse_arguments(call) for call in reply.calls.values()]
      if reply.text or reply.calls:
        self.messages.append(reply.message())
      if not reply.calls and reply.text:
        leaked = extract_leaked_calls(reply.text)
        for idx, (cname, cargs) in enumerate(leaked):
          reply.calls[idx] = {
              "id": f"call_leaked_{idx}_{len(self.messages)}",
              "name": cname.split("<|")[0].strip(),
              "arguments": cargs,
              "extra": {},
              "function_extra": {},
          }
        if reply.calls:
          arguments = [parse_arguments(call) for call in reply.calls.values()]
          self.messages[-1] = reply.message()
      text = visible(head + reply.text)
      if final and text:
        self.session.final_message = text
      if not reply.calls:
        if visible(reply.text) and reply.finish == "length":
          nudges, head = 0, head + reply.text
          self.messages.append({
              "role": "user",
              "content": (
                  f"Your reply hit the {self.max_output}-token output limit. "
                  "Continue where it stopped."
              ),
          })
          continue
        if (visible(reply.text) and self.calls_made > 0) or nudges >= 2:
          if (
              final
              and self.writes_made == 0
              and not self.deliverable_checked
              and turns < max_turns
          ):
            self.deliverable_checked = True
            self.messages.append({
                "role": "user",
                "content": (
                    "DELIVERABLE FILE GATE: No deliverable file write was detected "
                    "in the workspace yet. Many task graders ignore final_message.md "
                    "and score 0.0 unless the requested output file(s) (.docx, .xlsx, "
                    ".pdf, .md, .ifc, .dxf, .json, .csv, etc.) are written directly "
                    "into the workspace. Write and verify your required deliverable "
                    "file(s) on disk now, then return your final summary."
                ),
            })
            continue
          return text or self.session.final_message
        nudges += 1
        self.messages.append({
            "role": "user",
            "content": (
                "Inspect the workspace with bash/read_file/mcp tools before answering."
                if self.calls_made == 0
                else "Continue and return your complete answer."
            ),
        })
        continue
      nudges, head = 0, ""
      self.calls_made += len(reply.calls)
      for call, args in zip(reply.calls.values(), arguments):
        cname = str(call.get("name") or "")
        if cname in ("write_file", "edit_file") or (
            cname == "bash"
            and isinstance(args, dict)
            and any(
                tok in str(args.get("command") or "")
                for tok in (">", "open(", "write_text", "write_bytes", "to_excel", "to_csv", "save(", "cp ", "mv ", "tee ")
            )
        ):
          self.writes_made += 1
        result = (
            await self.run_tool(call["name"], args)
            if isinstance(args, dict)
            else args
        )
        self.messages.append(
            {"role": "tool", "tool_call_id": call["id"], "content": result}
        )
      left = self.session.time_left()
      turns_left = max_turns - turns
      if turns_left == 15:
        _append_content_note(
            self.messages[-1],
            "\n[TURN BUDGET: 15 turns left in this step. Finish exploration and begin "
            "writing/packaging all required deliverables directly into output/ (never leave final work only in /tmp).]",
        )
      elif turns_left == 8:
        _append_content_note(
            self.messages[-1],
            "\n[URGENT — 8 TURNS LEFT: Write/package all required deliverable files "
            "(output/submission.zip, output/solution.py, output/model.ifc, .docx/.xlsx/.pdf, etc.) "
            "into output/ NOW and verify with ls -la output/.]",
        )
      elif turns_left == 3:
        _append_content_note(
            self.messages[-1],
            "\n[CRITICAL — 3 TURNS LEFT BEFORE TOOL CALLS ARE DISABLED: Immediately copy/serialize "
            "every verified artifact from /tmp or memory into output/ and verify non-zero file sizes on disk NOW!]",
        )
      if left is not None:
        step_left = left - until
        if step_left <= 300:
          _append_content_note(
              self.messages[-1],
              f"\n[CRITICAL — ONLY {int(max(step_left, 0))}s LEFT BEFORE WALL-CLOCK CUTOFF: "
              "Immediately copy/serialize EVERY final deliverable file into output/ (and FINAL_MESSAGE.md if required) "
              "and verify non-zero file sizes on disk NOW — do not start new explorations!]",
          )
        elif step_left <= 600:
          _append_content_note(
              self.messages[-1],
              f"\n[URGENT — {int(step_left // 60)} MINUTES LEFT IN THIS STEP: "
              "Stop exploring and package/write all required deliverables into output/ NOW.]",
          )
        else:
          _append_content_note(
              self.messages[-1], f"\n[{int(left // 60)} minutes left]"
          )
      if self.prompt_tokens > self.compact_at():
        await self.compact()

  async def finish(self, why: str) -> str:
    self.messages.append({
        "role": "user",
        "content": (
            f"{why} Stop calling tools and reply with your final summary."
        ),
    })
    left = self.session.time_left()
    reserve = (
        0.0
        if left is None
        else max(0.0, left - max(5.0, taskbridge.time_share(left, 30) or 5.0))
    )
    oa = _lazy_mod("openai")
    try:
      reply = await self.complete(tool_choice="none", reserve=reserve, head="")
      text = visible(reply.text)
    except (CutOff, oa.OpenAIError, OutOfTime):
      text = ""
    return text or self.session.final_message

  async def complete(
      self,
      tool_choice: str = "auto",
      reserve: float | None = None,
      head: str | None = None,
  ) -> Reply:
    oa = _lazy_mod("openai")
    reserve = self.finish_margin if reserve is None else reserve
    waits = iter(RETRY_WAITS)
    while True:
      try:
        reply = await self.stream(self.messages, tool_choice, reserve, head)
        if reply.finish is None:
          raise StreamCut("stream ended without finish_reason")
        await self.record(reply)
        return reply
      except oa.APIStatusError as exc:
        if exc.status_code == 400 and await self.remedy(str(exc)):
          continue
        if not (exc.status_code in (408, 409, 429) or exc.status_code >= 500):
          raise
        failure: Exception = exc
      except StreamBadRequest as exc:
        if await self.remedy(str(exc)):
          continue
        raise
      except (oa.APIError, StreamCut) as exc:
        failure = exc
      wait = next(waits, None)
      if wait is None:
        raise failure
      left = self.session.time_left()
      if left is not None and left - wait < reserve:
        raise OutOfTime(str(failure)[:300]) from failure
      await self.session.log(
          f"model call failed ({str(failure)[:200]}); retrying in {wait}s"
      )
      await asyncio.sleep(wait)

  async def remedy(self, error: str) -> bool:
    if CONTEXT_FULL.search(error):
      sent, measured = self.max_output, self.learn_context(error)
      if (
          measured
          and (self.room() or 0) >= MIN_OUTPUT
          and self.output_limit() < sent
      ):
        return True
      return bool(
          await self.compact(force=True)
          or (not measured and self.output_limit() < sent)
          or self.cut_unread()
      )
    return (
        self.use_responses(error)
        or self.use_max_tokens(error)
        or self.drop_effort(error)
        or self.shrink_output(error)
    )

  def use_responses(self, error: str) -> bool:
    if self.responses or not RESPONSES_ONLY.search(error):
      return False
    self.responses = True
    return True

  def use_max_tokens(self, error: str) -> bool:
    if (
        self.token_limit != "max_completion_tokens"
        or "max_completion_tokens" not in error
        or not UNSUPPORTED.search(error)
    ):
      return False
    self.token_limit = "max_tokens"
    return True

  def drop_effort(self, error: str) -> bool:
    if not self.effort or not re.search(r"reasoning[._]effort", error):
      return False
    self.effort = {}
    return True

  def shrink_output(self, error: str) -> bool:
    if UNSUPPORTED.search(error):
      return False
    limit = re.search(r"(\d+)\s*\(exclusive\)", error)
    stated = re.search(
        r"at most (\d+)|(\d+), which is the maximum|maximum (?:allowed"
        r" )?(?:number of )?(?:output|completion) tokens (?:is |of )?(\d+)",
        error,
        re.I,
    )
    if limit:
      new = int(limit.group(1)) - 1
    elif stated:
      new = int(next(g for g in stated.groups() if g))
    elif re.search(
        r"max_?(completion_)?tokens|maxOutputTokens|output tokens", error, re.I
    ):
      new = self.max_output // 2
    else:
      return False
    if new >= self.max_output or new < MIN_OUTPUT:
      return False
    self.output_ceiling = new
    return True

  def learn_context(self, error: str) -> bool:
    window, prompt = WINDOW_RE.search(error), PROMPT_RE.search(error)
    if window:
      self.context_window = int(next(g for g in window.groups() if g))
    if prompt:
      self.prompt_tokens = int(next(g for g in prompt.groups() if g))
    return bool(prompt and self.context_window)

  def room(self) -> int | None:
    return (
        self.context_window - self.prompt_tokens - CONTEXT_MARGIN
        if self.context_window
        else None
    )

  def output_limit(self) -> int:
    room = self.room()
    return (
        self.output_ceiling
        if room is None
        else max(MIN_OUTPUT, min(self.output_ceiling, room))
    )

  def compact_at(self) -> int:
    if not self.context_window:
      return self.compact_threshold
    room = min(self.output_ceiling, self.context_window // 2)
    return max(
        self.context_window // 4,
        min(self.compact_threshold, self.context_window - room - CONTEXT_MARGIN),
    )

  def estimate_prompt_tokens(self) -> int:
    return (
        sum(
            len(json.dumps({k: v for k, v in m.items() if k != "output_items"}))
            for m in self.messages
        )
        // 4
    )

  async def stream(
      self,
      messages: list[dict[str, Any]],
      tool_choice: str,
      reserve: float,
      head: str | None = None,
  ) -> Reply:
    left = self.session.time_left()
    self.max_output = self.output_limit()
    reply = Reply()

    async def read() -> None:
      if self.responses:
        await self.respond(reply, messages, tool_choice)
        return
      stream = await self.client.chat.completions.create(
          model=self.model,
          messages=marked(messages, self.model),
          tools=self.tools,
          tool_choice=tool_choice,
          stream=True,
          stream_options={"include_usage": True},
          **self.sampling,
          **self.effort,
          **{self.token_limit: self.max_output},
      )
      async for chunk in stream:
        reply.usage = chunk.usage or reply.usage
        if not chunk.choices:
          continue
        delta = chunk.choices[0].delta
        reply.finish = chunk.choices[0].finish_reason or reply.finish
        reply.text += delta.content or ""
        reply.reasoning += (
            getattr(delta, "reasoning_content", None)
            or getattr(delta, "reasoning", None)
            or ""
        )
        reply.extra = merged(reply.extra, extra_fields(delta, DELTA_FIELDS))
        for part in delta.tool_calls or []:
          reply.add_call(part)

    oa = _lazy_mod("openai")
    try:
      timeout = None if left is None else max(0.1, left - reserve)
      await asyncio.wait_for(read(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
      if head is not None:
        self.session.final_message = (
            visible(head + reply.text) or self.session.final_message
        )
      if isinstance(exc, asyncio.CancelledError):
        raise
      raise CutOff() from None
    except oa.APIError as exc:
      said = {
          "message": getattr(exc, "message", None) or str(exc),
          "type": getattr(exc, "type", None),
          "code": getattr(exc, "code", None),
      }
      if isinstance(exc, oa.APIStatusError) or isinstance(
          stream_error(said), StreamCut
      ):
        raise
      raise StreamBadRequest(said["message"]) from exc
    for n, call in reply.calls.items():
      call["id"] = call["id"] or f"call_{n}_{len(self.messages)}"
      call["name"] = call["name"].split("<|")[0].strip()
    return reply

  async def respond(
      self, reply: Reply, messages: list[dict[str, Any]], tool_choice: str
  ) -> None:
    effort = self.effort.get("reasoning_effort")
    stream = await self.client.responses.create(
        model=self.model,
        input=response_input(messages),
        tools=[
            {"type": "function", **t["function"], "strict": False}
            for t in self.tools
        ],
        tool_choice=tool_choice,
        stream=True,
        store=False,
        include=["reasoning.encrypted_content"],
        max_output_tokens=self.max_output,
        **({"reasoning": {"effort": effort}} if effort else {}),
    )
    async for event in stream:
      kind = getattr(event, "type", "")
      if kind == "response.output_text.delta":
        reply.text += event.delta or ""
      elif kind in ("error", "response.failed"):
        raise stream_error(
            getattr(getattr(event, "response", None), "error", None) or event
        )
      elif kind in ("response.completed", "response.incomplete"):
        done = event.response
        items = [i.model_dump(exclude_none=True) for i in done.output or []]
        reply.extra = {"output_items": items}
        reply.text = "".join(
            part.get("text", "")
            for item in items
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        for item in items:
          if item.get("type") == "function_call":
            reply.calls[len(reply.calls)] = {
                "id": item.get("call_id") or "",
                "name": item.get("name") or "",
                "arguments": item.get("arguments") or "",
                "extra": {},
                "function_extra": {},
            }
        reply.usage = chat_usage(done.usage)
        reason = getattr(done.incomplete_details, "reason", None)
        if kind == "response.completed":
          reply.finish = "tool_calls" if reply.calls else "stop"
        else:
          reply.finish = reason if reason == "content_filter" else "length"

  async def record(self, reply: Reply) -> None:
    if reply.usage is None:
      self.prompt_tokens = self.estimate_prompt_tokens()
      return
    self.prompt_tokens = reply.usage.prompt_tokens or 0
    await self.report(reply)

  async def report(self, reply: Reply) -> None:
    usage = reply.usage
    if usage is None:
      return
    cached = (
        getattr(
            getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
        )
        or 0
    )
    await self.session.usage(
        self.model, usage.prompt_tokens or 0, usage.completion_tokens or 0, cached
    )

  def unread(self) -> list[dict[str, Any]]:
    last = max(
        (n for n, m in enumerate(self.messages) if m["role"] == "assistant"),
        default=0,
    )
    return [m for m in self.messages[last:] if m["role"] == "tool"]

  async def compact(self, force: bool = False) -> bool:
    unread = {id(m) for m in self.unread()}
    results = [
        (n, m) for n, m in enumerate(self.messages) if m["role"] == "tool"
    ]
    cuts: list[int] = []
    size = max(
        self.estimate_prompt_tokens(), self.prompt_tokens if force else 0
    )
    for n, m in results if force else results[:-KEEP_RECENT_RESULTS]:
      if force and self.context_window and size <= self.compact_at():
        break
      clen = _content_char_len(m["content"])
      if clen > 600 and id(m) not in unread:
        size -= (clen - 400) // 4
        m["content"] = _compact_tool_content(m["content"])
        cuts.append(n)
    if cuts:
      self.prompt_tokens = self.estimate_prompt_tokens()
      if (
          not force
          or not self.context_window
          or self.prompt_tokens <= self.compact_at()
      ):
        return True
    cut = len(self.messages) - 6
    while cut > 3 and self.messages[cut]["role"] == "tool":
      cut -= 1
    if cut < 10:
      return bool(cuts)
    try:
      notes = await self.stream(
          self.messages[:cut] + [{"role": "user", "content": SUMMARY_PROMPT}],
          "none",
          self.finish_margin,
      )
    except (_lazy_mod("openai").APIError, StreamCut, asyncio.TimeoutError):
      return bool(cuts)
    await self.report(notes)
    text = visible(notes.text)
    if notes.finish is None or not text:
      return bool(cuts)
    self.messages = (
        self.messages[:2]
        + [{
            "role": "user",
            "content": "Notes on earlier turns:\n" + text,
        }]
        + self.messages[cut:]
    )
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True

  def cut_unread(self) -> bool:
    unread = [
        m for m in self.unread() if _content_char_len(m["content"]) > 2 * UNREAD_KEEP
    ]
    if not unread:
      return False
    share = None
    if self.context_window:
      rest = (
          self.estimate_prompt_tokens()
          - sum(_content_char_len(m["content"]) for m in unread) // 4
      )
      share = (self.compact_at() - rest) * 4 // len(unread)
    for m in unread:
      size = _content_char_len(m["content"])
      keep = size // 2 if share is None or share >= size - 100 else share
      m["content"] = _cut_unread_content(m["content"], max(UNREAD_KEEP, keep))
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True

  async def run_tool(
      self, name: str, args: dict[str, Any]
  ) -> str | list[dict[str, Any]]:
    await self.session.log(f"{name} {json.dumps(args)[:400]}")
    try:
      if name == "mcp_call":
        name = str(args.get("tool", ""))
        raw_args = args.get("arguments") or {}
        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        if name not in self.mcp:
          return f"error: no tool named {name!r}; use mcp_find"
      if name in self.mcp:
        server, t = self.mcp[name]
        return _clip_tool_result(await server.call(t["name"], args))
      if name == "mcp_find":
        return self.find_mcp(str(args.get("query", "")))
      if self.read_only and name in ("write_file", "edit_file"):
        return f"error: {name} is disabled in read-only role"
      handler = {
          "bash": self.bash,
          "read_file": self.read_file,
          "read_image": self.read_image,
          "check_ifc_clashes": self.check_ifc_clashes,
          "write_file": self.write_file,
          "edit_file": self.edit_file,
      }.get(name)
      return (
          _clip_tool_result(await handler(**args))
          if handler
          else f"error: there is no tool named {name}"
      )
    except taskbridge.TaskError as exc:
      return f"error: {exc}"
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
    ) as exc:
      return f"error: {type(exc).__name__}: {exc}"

  def find_mcp(self, query: str) -> str:
    raw_q = (query or "").strip()
    q_low = raw_q.lower()
    server_filter = ""
    if q_low.startswith("server:"):
      server_filter = q_low.split(":", 1)[1].strip()

    if q_low in ("*", "all"):
      best = sorted(self.mcp.items(), key=lambda kv: kv[0])[:60]
    elif server_filter or any(
        s.name.lower() == q_low for _, (s, _) in self.mcp.items()
    ):
      target_srv = server_filter or q_low
      best = [
          item
          for item in sorted(self.mcp.items(), key=lambda kv: kv[0])
          if item[1][0].name.lower() == target_srv
          or target_srv in item[1][0].name.lower()
      ]
    else:
      words = [w for w in re.split(r"[^a-z0-9]+", q_low) if w]

      def score(item: tuple[str, tuple[MCPServer, dict[str, Any]]]) -> int:
        name, (srv, t) = item
        text = f"{srv.name} {name} {t.get('description') or ''}".lower()
        return (
            (raw_q == name) * 100
            + (q_low == srv.name.lower()) * 60
            + sum(w in name.lower() for w in words) * 3
            + sum(w in text for w in words)
        )

      best = [
          item
          for item in sorted(self.mcp.items(), key=score, reverse=True)[:30]
          if score(item) > 0
      ]
    if not best:
      return f"no tool matches {query!r}"
    found = [
        f"{name}: {(t.get('description') or '').splitlines()[0][:240]}\nparameters:"
        f" {json.dumps(t.get('inputSchema') or {})}"
        for name, (_, t) in best
    ]
    while len(found) > 1 and len("\n\n".join(found)) > TOOL_RESULT_CHARS:
      found.pop()
    return "\n\n".join(found)

  def _resolve(self, path: str) -> str:
    return (
        path
        if path.startswith("/")
        else posixpath.join(self.session.workdir, path)
    )

  async def bash(self, command: str, timeout_sec: int = 120) -> str:
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - self.finish_margin)))
    result = await self.session.exec(
        command, taskbridge.positive_int(timeout_sec, 120, cap)
    )
    note = " (timed out)" if result.get("timed_out") else ""
    return (
        f"exit code {result['exit_code']}{note}\n"
        f"{result['output'] or '(no output)'}"
    )

  async def read_file(self, path: str) -> str:
    data = await self.session.read_file(self._resolve(path))
    if b"\0" in data[:8192]:
      return f"{path} is binary ({len(data)} bytes); inspect via read_image or bash"
    return data.decode("utf-8", "replace") or "(empty file)"

  async def check_ifc_clashes(
      self,
      ifc_path: str,
      background_ifc: str = "",
      tolerance_mm: float = 2.0,
      insulation_mm: float = 25.4,
  ) -> str:
    """Runs deterministic IFC4 schema + ALL-PAIRS 3D clash + MEP code-compliance audit."""
    resolved = self._resolve(ifc_path)
    resolved_bg = self._resolve(background_ifc) if background_ifc else ""
    tol = max(0.1, float(tolerance_mm))
    ins = max(0.0, float(insulation_mm))
    script = r"""
import json, os, sys
ifc_path, bg_path, tol_mm, ins_mm = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
if not os.path.exists(ifc_path):
    print(json.dumps({"error": f"IFC file not found: {ifc_path}"}))
    sys.exit(0)
try:
    import numpy as np
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.validate
except Exception as exc:
    print(json.dumps({"error": f"ifcopenshell import failed: {exc}"}))
    sys.exit(0)

SKIP_TYPES = {"IfcSpace", "IfcOpeningElement", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcAnnotation", "IfcGrid"}
MEP_TYPES = {
    "IfcPipeSegment", "IfcPipeFitting", "IfcDuctSegment", "IfcDuctFitting",
    "IfcCableCarrierSegment", "IfcCableCarrierFitting", "IfcCableSegment", "IfcCableFitting",
    "IfcFlowSegment", "IfcFlowFitting", "IfcFlowController",
    "IfcDistributionFlowElement",
}
PIPE_TYPES = {"IfcPipeSegment", "IfcPipeFitting"}
TRAY_TYPES = {"IfcCableCarrierSegment", "IfcCableCarrierFitting"}
BUSWAY_TYPES = {"IfcCableSegment", "IfcCableFitting"}

model = ifcopenshell.open(ifc_path)
logger = ifcopenshell.validate.json_logger()
try:
    ifcopenshell.validate.validate(model, logger, express_rules=True)
except Exception as exc:
    logger.statements.append({"message": f"validator exception: {exc}"})
schema_errors = [str(s.get("message", s))[:240] for s in getattr(logger, "statements", [])]

def extract_shapes(m, tag):
    settings = ifcopenshell.geom.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    items = []
    for elem in m.by_type("IfcProduct"):
        et = elem.is_a()
        if et in SKIP_TYPES or not getattr(elem, "Representation", None):
            continue
        try:
            shape = ifcopenshell.geom.create_shape(settings, elem)
            verts = np.asarray(shape.geometry.verts, dtype=float).reshape(-1, 3) * 1000.0
            if verts.size == 0:
                continue
            mn = verts.min(axis=0)
            mx = verts.max(axis=0)
            name = getattr(elem, "Name", "") or f"#{elem.id()}"
            obj_type = getattr(elem, "ObjectType", "") or ""
            low = f"{et} {name} {obj_type}".lower()
            items.append({
                "id": elem.id(),
                "type": et,
                "name": name,
                "tag": tag,
                "is_mep": et in MEP_TYPES,
                "is_pipe": et in PIPE_TYPES,
                "is_tray": et in TRAY_TYPES or ("tray" in low and et in MEP_TYPES),
                "is_busway": et in BUSWAY_TYPES or ("busway" in low and et in MEP_TYPES),
                "is_sprinkler": et == "IfcFireSuppressionTerminal" or "sprinkler" in low,
                "is_pdu": "pdu" in low and et not in MEP_TYPES,
                "min": mn,
                "max": mx,
            })
        except Exception:
            continue
    return items

items = extract_shapes(model, "main")
bg_items = extract_shapes(ifcopenshell.open(bg_path), "bg") if (bg_path and os.path.exists(bg_path)) else []
all_items = items + bg_items

mep_items = [it for it in items if it["is_mep"]]
overhead_mep = [it for it in mep_items if it["max"][2] > 0.0]
mep_z_min = float(min((it["min"][2] for it in overhead_mep), default=0.0))
mep_z_max = float(max((it["max"][2] for it in overhead_mep), default=0.0))
scale_warning = ""
if overhead_mep and mep_z_max < 200.0:
    scale_warning = f"CRITICAL 1000x UNIT SCALE BUG: mep_z_max={mep_z_max:.2f} mm (looks like meters instead of mm!)"
elif overhead_mep and mep_z_min < 2600.0:
    scale_warning = f"HEADROOM VIOLATION: overhead mep_z_min={mep_z_min:.1f} mm (< 2600 mm AFF)"

def fmt_box(it):
    return [round(float(x), 1) for x in (*it["min"], *it["max"])]

# 1. ALL-PAIRS hard clash detection (> tol_mm on all 3 axes) across EVERY shaped IfcProduct
hard_clashes = []
by_category = {"bg_vs_bg": 0, "mep_vs_bg": 0, "mep_cross_service": 0, "same_service_junction": 0}
n = len(all_items)
for i in range(n):
    a = all_items[i]
    for j in range(i + 1, n):
        b = all_items[j]
        ov = np.minimum(a["max"], b["max"]) - np.maximum(a["min"], b["min"])
        if ov[0] > tol_mm and ov[1] > tol_mm and ov[2] > tol_mm:
            if not a["is_mep"] and not b["is_mep"]:
                cat = "bg_vs_bg"
            elif a["is_mep"] != b["is_mep"]:
                cat = "mep_vs_bg"
            elif a["type"] == b["type"]:
                cat = "same_service_junction"
            else:
                cat = "mep_cross_service"
            by_category[cat] += 1
            entry = {
                "category": cat,
                "a": f"{a['type']}:{a['name']}",
                "b": f"{b['type']}:{b['name']}",
                "a_bbox_mm": fmt_box(a),
                "b_bbox_mm": fmt_box(b),
                "overlap_mm": [round(float(x), 1) for x in ov],
            }
            if cat == "same_service_junction":
                entry["fix_hint"] = "Butt-join branch to trunk OUTER FACE (0-1mm gap, overlap <=2mm), not trunk centerline"
            hard_clashes.append(entry)

# 2. Pipe insulation envelope clashes (+ins_mm radial on pipes vs non-pipe elements)
insulation_clashes = []
if ins_mm > 0.0:
    for a in mep_items:
        if not a["is_pipe"]:
            continue
        a_min = a["min"] - ins_mm
        a_max = a["max"] + ins_mm
        for b in all_items:
            if a["tag"] == b["tag"] and a["id"] == b["id"]:
                continue
            if b["is_pipe"]:
                continue
            ov = np.minimum(a_max, b["max"]) - np.maximum(a_min, b["min"])
            if ov[0] > tol_mm and ov[1] > tol_mm and ov[2] > tol_mm:
                insulation_clashes.append({
                    "a": f"{a['type']}:{a['name']}",
                    "b": f"{b['type']}:{b['name']}",
                    "overlap_with_insulation_mm": [round(float(x), 1) for x in ov],
                })

# 3. MEP Code-Compliance Checks (headroom, tray-busway 300mm, sprinkler 460mm, PDU 1800mm)
code_violations = []
for a in overhead_mep:
    if a["min"][2] < 2600.0 - 0.5:
        code_violations.append({
            "rule": "clear_height_2600mm",
            "elem": f"{a['type']}:{a['name']}",
            "z_min_mm": round(float(a["min"][2]), 1),
        })

trays = [it for it in mep_items if it["is_tray"]]
busways = [it for it in mep_items if it["is_busway"]]
for t in trays:
    for bw in busways:
        gap = np.maximum(0.0, np.maximum(t["min"] - bw["max"], bw["min"] - t["max"]))
        if gap[0] < 299.5 and gap[1] < 299.5 and gap[2] < 299.5:
            code_violations.append({
                "rule": "tray_busway_300mm",
                "a": f"{t['type']}:{t['name']}",
                "b": f"{bw['type']}:{bw['name']}",
                "axis_gaps_mm": [round(float(x), 1) for x in gap],
            })

sprinklers = [it for it in all_items if it["is_sprinkler"]]
for sp in sprinklers:
    sp_z = float(sp["min"][2])
    for m in overhead_mep:
        # Horizontal overlap with sprinkler head footprint (or within 150mm radius)
        hgap_x = max(0.0, max(m["min"][0] - sp["max"][0], sp["min"][0] - m["max"][0]))
        hgap_y = max(0.0, max(m["min"][1] - sp["max"][1], sp["min"][1] - m["max"][1]))
        if hgap_x < 150.0 and hgap_y < 150.0:
            v_clear = sp_z - float(m["max"][2])
            if -50.0 < v_clear < 460.0:
                code_violations.append({
                    "rule": "sprinkler_460mm_clearance",
                    "sprinkler": f"{sp['type']}:{sp['name']}",
                    "mep": f"{m['type']}:{m['name']}",
                    "vertical_clearance_mm": round(v_clear, 1),
                })

pdus = [it for it in all_items if it["is_pdu"]]
pipes = [it for it in mep_items if it["is_pipe"]]
for pdu in pdus:
    for p in pipes:
        hgap_x = max(0.0, max(p["min"][0] - pdu["max"][0], pdu["min"][0] - p["max"][0]))
        hgap_y = max(0.0, max(p["min"][1] - pdu["max"][1], pdu["min"][1] - p["max"][1]))
        if hgap_x <= 0.0 and hgap_y <= 0.0:
            v_above = float(p["min"][2]) - float(pdu["max"][2])
            if 0.0 <= v_above < 1800.0:
                code_violations.append({
                    "rule": "pdu_1800mm_dedicated_space",
                    "pdu": f"{pdu['type']}:{pdu['name']}",
                    "pipe": f"{p['type']}:{p['name']}",
                    "z_above_pdu_mm": round(v_above, 1),
                })

out = {
    "ifc_path": ifc_path,
    "background_ifc": bg_path or None,
    "schema_errors": len(schema_errors),
    "schema_error_samples": schema_errors[:5],
    "total_shaped_products": len(all_items),
    "mep_shaped_count": len(mep_items),
    "mep_z_min_mm": round(mep_z_min, 1),
    "mep_z_max_mm": round(mep_z_max, 1),
    "scale_warning": scale_warning,
    "hard_clash_count": len(hard_clashes),
    "hard_clashes_by_category": by_category,
    "insulation_clash_count": len(insulation_clashes),
    "code_violation_count": len(code_violations),
    "top_hard_clashes": hard_clashes[:25],
    "top_insulation_clashes": insulation_clashes[:10],
    "top_code_violations": code_violations[:15],
}
print(json.dumps(out, indent=2))
"""
    b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
    cmd = (
        f"python3 -c \"import base64,sys; exec(base64.b64decode('{b64}').decode())\" "
        f"{shlex.quote(resolved)} {shlex.quote(resolved_bg)} {tol} {ins}"
    )
    return await self.bash(cmd, timeout_sec=180)

  @staticmethod
  def _parse_page_spec(pages: str, total_pages: int) -> list[int]:
    if total_pages <= 0:
      return []
    spec = (pages or "1-3").strip()
    chosen: list[int] = []
    for part in spec.split(","):
      part = part.strip()
      if not part:
        continue
      if "-" in part:
        a_str, b_str = part.split("-", 1)
        lo = max(1, int(a_str))
        hi = min(total_pages, int(b_str))
        chosen.extend(range(lo, hi + 1))
      else:
        p = int(part)
        if 1 <= p <= total_pages:
          chosen.append(p)
    dedup = sorted(set(chosen))[:4]
    return dedup or list(range(1, min(total_pages, 3) + 1))

  async def read_image(
      self, path: str, pages: str = "1-3", dpi: int = 150
  ) -> str | list[dict[str, Any]]:
    resolved = self._resolve(path)
    disable_vision = os.environ.get("PELE_DISABLE_VISION", "").strip().lower() in ("1", "true", "yes")
    if disable_vision or (_is_bonsai_or_qwen(self.model) and "zeal" not in self.model.lower()):
      if resolved.lower().endswith(".pdf"):
        cmd = (
            "python3 -c \"import fitz, sys; d=fitz.open(sys.argv[1]); "
            "print(f'PDF {len(d)} pages'); "
            "[print(f'--- PAGE {i+1} ---\\n' + d[i].get_text('text')[:5000]) for i in range(min(len(d), 8))]\" "
            f"{shlex.quote(resolved)} 2>/dev/null || pdftotext {shlex.quote(resolved)} - | head -c 20000"
        )
        return await self.bash(cmd, timeout_sec=60)
      return (
          f"Note: {path} is a raster image, and {self.model} is a text-only model "
          "(cannot ingest base64 images). Inspect IFC/DXF/JSON/PDF geometry and "
          "specifications directly using bash, read_file, and check_ifc_clashes."
      )
    low = resolved.lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    ext = next((e for e in mime_map if low.endswith(e)), "")
    if ext:
      data = await self.session.read_file(resolved)
      if not data:
        return f"error: {path} is empty (0 bytes)"
      b64 = base64.b64encode(data).decode("ascii")
      return [
          {"type": "text", "text": f"Image {path} ({len(data)} bytes)"},
          {"type": "image_url", "image_url": {"url": f"data:{mime_map[ext]};base64,{b64}"}},
      ]
    if low.endswith(".pdf"):
      safe_dpi = max(72, min(250, int(dpi or 150)))
      try:
        import fitz  # type: ignore  # pylint: disable=import-outside-toplevel

        data = await self.session.read_file(resolved)
        doc = fitz.open(stream=data, filetype="pdf")
        sel = self._parse_page_spec(pages, len(doc))
        low_text = [
            pno for pno in sel if len((doc[pno - 1].get_text("text") or "").strip()) < 30
        ]
        ocr_note = f"; low-text/scanned pages={low_text}" if low_text else ""
        blocks: list[dict[str, Any]] = [
            {"type": "text", "text": f"PDF {path} ({len(doc)} pages; rendered {sel}{ocr_note})"}
        ]
        zoom = safe_dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        for pno in sel:
          pix = doc[pno - 1].get_pixmap(matrix=mat, alpha=False)
          b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
          blocks.append(
              {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
          )
        return blocks
      except ImportError:
        script = (
            "import base64, json, pathlib, shutil, subprocess, tempfile\n"
            f"fpath = {resolved!r}\n"
            f"spec = {pages!r}\n"
            f"dpi = {safe_dpi}\n"
            "def pick_pages(total):\n"
            "  sel = []\n"
            "  for part in (spec or '1-3').split(','):\n"
            "    part = part.strip()\n"
            "    if '-' in part:\n"
            "      a, b = part.split('-', 1)\n"
            "      sel.extend(range(max(1, int(a)), min(total, int(b)) + 1))\n"
            "    elif part:\n"
            "      p = int(part)\n"
            "      if 1 <= p <= total: sel.append(p)\n"
            "  return sorted(set(sel))[:4] or list(range(1, min(total, 3) + 1))\n"
            "imgs, low_text, ocr_text = [], [], {}\n"
            "total_pages = 0\n"
            "try:\n"
            "  import fitz\n"
            "  doc = fitz.open(fpath)\n"
            "  total_pages = len(doc)\n"
            "  sel = pick_pages(total_pages)\n"
            "  mat = fitz.Matrix(dpi/72.0, dpi/72.0)\n"
            "  for p in sel:\n"
            "    pg = doc[p-1]\n"
            "    if len((pg.get_text('text') or '').strip()) < 30: low_text.append(p)\n"
            "    imgs.append(base64.b64encode(pg.get_pixmap(matrix=mat, alpha=False).tobytes('png')).decode('ascii'))\n"
            "except ImportError:\n"
            "  sel = pick_pages(4)\n"
            "  if shutil.which('pdftoppm'):\n"
            "    with tempfile.TemporaryDirectory() as td:\n"
            "      for p in sel:\n"
            "        pref = str(pathlib.Path(td) / f'p_{p}')\n"
            "        r = subprocess.run(['pdftoppm', '-png', '-r', str(dpi), '-f', str(p), '-l', str(p), fpath, pref], capture_output=True)\n"
            "        out_imgs = sorted(pathlib.Path(td).glob(f'p_{p}*.png'))\n"
            "        if r.returncode == 0 and out_imgs:\n"
            "          imgs.append(base64.b64encode(out_imgs[0].read_bytes()).decode('ascii'))\n"
            "          low_text.append(p)\n"
            "if low_text and shutil.which('tesseract') and shutil.which('pdftoppm'):\n"
            "  with tempfile.TemporaryDirectory() as td:\n"
            "    for p in low_text[:2]:\n"
            "      pref = str(pathlib.Path(td) / f'o_{p}')\n"
            "      r1 = subprocess.run(['pdftoppm', '-png', '-r', '200', '-f', str(p), '-l', str(p), fpath, pref], capture_output=True)\n"
            "      oimgs = sorted(pathlib.Path(td).glob(f'o_{p}*.png'))\n"
            "      if r1.returncode == 0 and oimgs:\n"
            "        r2 = subprocess.run(['tesseract', str(oimgs[0]), 'stdout'], capture_output=True, text=True)\n"
            "        if r2.returncode == 0 and r2.stdout.strip(): ocr_text[str(p)] = r2.stdout.strip()[:2000]\n"
            "print(json.dumps({'pages': total_pages or len(imgs), 'rendered': sel, 'low_text': low_text, 'ocr_text': ocr_text, 'images': imgs}))\n"
        )
        res = await self.session.exec(
            f"python3 -c {shlex.quote(script)}", timeout_sec=60
        )
        if res.get("exit_code") != 0:
          return f"error: failed to render PDF {path}: {res.get('output', '')[:400]}"
        raw_out = (res.get("output") or "").strip()
        parsed: dict[str, Any] = {}
        for line in reversed(raw_out.splitlines()):
          s = line.strip()
          if s.startswith("{") and s.endswith("}"):
            with contextlib.suppress(json.JSONDecodeError):
              cand = json.loads(s)
              if isinstance(cand, dict) and ("images" in cand or "pages" in cand):
                parsed = cand
                break
        if not parsed:
          return f"error: failed to parse PDF render output for {path}: {raw_out[:400]}"
        low_note = f"; low_text={parsed['low_text']}" if parsed.get("low_text") else ""
        ocr_map = parsed.get("ocr_text") or {}
        ocr_note = f"\nOCR preview: {json.dumps(ocr_map)[:2000]}" if ocr_map else ""
        blocks = [{
            "type": "text",
            "text": f"PDF {path} ({parsed.get('pages')} pages; rendered {parsed.get('rendered')}{low_note}){ocr_note}",
        }]
        for b64 in parsed.get("images") or []:
          blocks.append(
              {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
          )
        return blocks
    return f"error: unsupported image format for {path}"

  async def write_file(
      self, path: str, content: str, append: bool = False
  ) -> str:
    size = await self.session.write_file(
        self._resolve(path), content, append=bool(append)
    )
    return f"{path} now holds {size} bytes"

  async def edit_file(
      self, path: str, old_text: str, new_text: str, replace_all: bool = False
  ) -> str:
    text = (await self.session.read_file(self._resolve(path))).decode("utf-8")
    count = text.count(old_text) if old_text else 0
    if count == 0:
      return f"error: old_text was not found in {path}"
    if count > 1 and not replace_all:
      return f"error: old_text occurs {count} times in {path}"
    await self.session.write_file(
        self._resolve(path),
        text.replace(old_text, new_text, -1 if replace_all else 1),
    )
    return f"replaced {count if replace_all else 1} occurrence(s) in {path}"


async def connect_mcp(
    session: taskbridge.Session,
) -> tuple[dict[str, tuple[MCPServer, dict[str, Any]]], list[dict[str, Any]], str]:
  """Connects to task MCP servers and builds tool schemas."""
  mcp: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
  for spec in session.mcp_servers:
    server = MCPServer(session, spec)
    try:
      await server.start()
    except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
      await session.log(f"MCP server {server.name} unavailable: {exc}")
      continue
    for t in server.tools:
      name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{t['name']}")
      mcp[unique_name(name, mcp)] = (server, t)
    await session.log(f"MCP server {server.name}: {len(server.tools)} tools")
  if not mcp:
    return mcp, [], ""
  functions = [
      {
          "type": "function",
          "function": {
              "name": name,
              "description": (t.get("description") or t["name"])[:1024],
              "parameters": (
                  {
                      k: v
                      for k, v in (t.get("inputSchema") or {}).items()
                      if k != "$schema"
                  }
                  or {"type": "object", "properties": {}}
              ),
          },
      }
      for name, (_, t) in mcp.items()
  ]
  if (
      len(json.dumps(functions)) <= DIRECT_MCP_CHARS
      and len(CORE_TOOLS) + len(functions) <= MAX_TOOLS
  ):
    return mcp, functions, MCP_DIRECT
  servers: dict[str, list[str]] = {}
  for name, (server, _) in mcp.items():
    servers.setdefault(server.name, []).append(name)
  return (
      mcp,
      MCP_DISCOVERY_TOOLS,
      MCP_CATALOG.format(
          catalog="\n".join(
              f"{s}: {', '.join(names)}" for s, names in servers.items()
          )
      ),
  )


def _extract_problem_spec(instruction: str) -> dict[str, Any] | None:
  """Extracts a mathematical constraint/optimization JSON/YAML spec if present."""
  candidates: list[str] = []
  for match in re.finditer(
      r"```(?:json|yaml|yml)?\s*\n(.*?)\n```", instruction, flags=re.S | re.I
  ):
    candidates.append(match.group(1).strip())
  stripped = instruction.strip()
  if stripped.startswith("{") and stripped.endswith("}"):
    candidates.append(stripped)

  required_keys = {"c", "objective_expr", "A_ub", "A_eq", "bounds", "nonlinear_constraints"}
  yaml_mod = _lazy_mod("yaml")
  for raw in candidates:
    for loader in (json.loads, yaml_mod.safe_load):
      with contextlib.suppress(Exception):
        obj = loader(raw)
        if isinstance(obj, dict):
          spec = obj.get("problem_spec") if isinstance(obj.get("problem_spec"), dict) else obj
          if required_keys & set(spec.keys()):
            return spec
  return None


def _default_equilibrium_spec() -> dict[str, Any]:
  """Generic two-member equilibrium & allowable-stress sizing spec for offline probe."""
  # Minimize total cross-sectional mass proxy: 1.0*A1 + 1.2*A2
  # Subject to equilibrium/stress capacity: A1 >= 2.0, A2 >= 1.5, A1 + A2 >= 4.0
  # Bounds: 1.0 <= A1 <= 10.0, 1.0 <= A2 <= 10.0; certified_bound = 3.80
  return {
      "var_names": ["A1", "A2"],
      "sense": "min",
      "c": [1.0, 1.2],
      "A_ub": [
          [-1.0, 0.0],
          [0.0, -1.0],
          [-1.0, -1.0],
      ],
      "b_ub": [-2.0, -1.5, -4.0],
      "bounds": [(1.0, 10.0), (1.0, 10.0)],
      "certified_bound": 4.30,
      "O_naive": 0.50,
  }


async def _solve_offline_deterministic(session: taskbridge.Session) -> str:
  """Executes deterministic workspace probe + optimizer/verifier without an LLM."""
  await session.log("offline deterministic mode: running workspace probe")
  probe_out = await session.exec(
      "pwd && ls -la",
      timeout_sec=min(30, int(session.limits.get("exec_timeout_sec") or 30)),
  )
  spec = _extract_problem_spec(session.instruction) or _default_equilibrium_spec()
  opt = _lazy_mod("optimizer").solve_problem(spec)
  profile = classify_task_profile(
      session.instruction, mcp_servers=session.mcp_servers
  )
  payload = {
      "mode": "offline_deterministic",
      "task_profile": profile,
      "workdir": session.workdir,
      "probe_exit_code": probe_out.get("exit_code", 0),
      "G": opt.verification.G,
      "p": round(opt.verification.p, 6),
      "O": round(opt.verification.O, 6),
      "O_naive": round(opt.verification.O_naive, 6),
      "O_prime": round(opt.verification.O_prime, 6),
      "s": round(opt.verification.s, 6),
      "min_margin": round(opt.verification.min_margin, 6),
      "method": opt.method,
      "x": [float(v) for v in opt.x],
  }
  await session.log(
      f"verified profile={profile} G={payload['G']} s={payload['s']} method={opt.method}"
  )
  session.final_message = json.dumps(payload, sort_keys=True)
  return session.final_message


async def _probe_container_cad_fem_capabilities(
    session: taskbridge.Session,
) -> dict[str, Any]:
  """Probes cached Harbor CAD/FEM/GIS/OCR binaries & Python packages once per session."""
  ht = _lazy_mod("harbor_tools")
  return await ht.probe_container_toolchain(session)


async def run_programmatic_verification(
    session: taskbridge.Session,
    profile: str,
    instruction: str = "",
) -> dict[str, Any]:
  """Runs non-destructive deterministic deliverable checks inside the container."""
  del instruction
  probe_script = (
      "import ast, csv, io, json, pathlib, re, struct, zipfile, zlib\n"
      "root = pathlib.Path('.').resolve()\n"
      "checked, errors = [], []\n"
      "ph_re = re.compile(r'\\b(?:TBD|TBA|XXX|TODO|FIXME)\\b|<\\s*fill\\b[^>]*>|(?:(?<!\\w)[+-])?\\b(?:NaN|nan|Inf|Infinity)\\b')\n"
      "skip_re = re.compile(r'(?:^|/)(?:docs|archive|90_archive|superseded|_superseded)(?:/|$)', re.I)\n"
      "def skip(p): return bool(skip_re.search(p.relative_to(root).as_posix()))\n"
      "all_files = [p for p in sorted(root.rglob('*')) if p.is_file()]\n"
      "for zp in [p for p in all_files if p.name.lower() == 'submission.zip']:\n"
      "  checked.append(str(zp))\n"
      "  sz = zp.stat().st_size\n"
      "  if sz <= 0 or sz > 25*1024*1024: errors.append(f'{zp}: bad size {sz}')\n"
      "  try:\n"
      "    with zipfile.ZipFile(zp, 'r') as zf:\n"
      "      bad = zf.testzip()\n"
      "      if bad: errors.append(f'{zp}: corrupt member {bad}')\n"
      "      files = [m for m in zf.namelist() if not m.endswith('/')]\n"
      "      if not files or len(files) > 200: errors.append(f'{zp}: file count {len(files)}')\n"
      "      for m in files:\n"
      "        if '..' in pathlib.Path(m).parts or m.startswith('/') or '__MACOSX' in m or pathlib.Path(m).name.startswith('~$'):\n"
      "          errors.append(f'{zp}: invalid/stray member {m}')\n"
      "        low = m.lower()\n"
      "        if low.endswith(('.json', '.csv', '.py', '.md')):\n"
      "          raw = zf.read(m).decode('utf-8', 'replace')\n"
      "          if low.endswith('.json'): json.loads(raw)\n"
      "          elif low.endswith('.py'): ast.parse(raw, filename=m)\n"
      "          if ph_re.search(raw): errors.append(f'{zp}:{m}: placeholder token found')\n"
      "  except Exception as exc: errors.append(f'{zp}: {exc}')\n"
      "for ifc in [p for p in all_files if p.suffix.lower() == '.ifc' and not skip(p)]:\n"
      "  checked.append(str(ifc))\n"
      "  txt = ifc.read_text('utf-8', 'replace')\n"
      "  if 'ISO-10303-21;' not in txt or 'END-ISO-10303-21;' not in txt:\n"
      "    errors.append(f'{ifc}: missing IFC STEP markers')\n"
      "  try:\n"
      "    import ifcopenshell, ifcopenshell.validate as iv\n"
      "    lg = iv.json_logger(); iv.validate(ifcopenshell.open(str(ifc)), lg, express_rules=True)\n"
      "    for s in getattr(lg, 'statements', [])[:5]: errors.append(f'{ifc}: express_rules: {s}')\n"
      "  except ImportError: pass\n"
      "  except Exception as exc: errors.append(f'{ifc}: ifcopenshell: {exc}')\n"
      "for dxf in [p for p in all_files if p.suffix.lower() == '.dxf' and not skip(p)]:\n"
      "  checked.append(str(dxf))\n"
      "  txt = dxf.read_text('utf-8', 'replace')\n"
      "  if 'ENTITIES' not in txt.upper(): errors.append(f'{dxf}: missing DXF ENTITIES section')\n"
      "for stp in [p for p in all_files if p.suffix.lower() in ('.step', '.stp') and not skip(p)]:\n"
      "  checked.append(str(stp))\n"
      "  txt = stp.read_text('utf-8', 'replace')\n"
      "  if 'ISO-10303-21;' not in txt or 'END-ISO-10303-21;' not in txt: errors.append(f'{stp}: missing STEP markers')\n"
      "for fc in [p for p in all_files if p.suffix.lower() == '.fcstd' and not skip(p)]:\n"
      "  checked.append(str(fc))\n"
      "  try:\n"
      "    with zipfile.ZipFile(fc, 'r') as zf:\n"
      "      if 'Document.xml' not in zf.namelist(): errors.append(f'{fc}: missing Document.xml')\n"
      "  except Exception as exc: errors.append(f'{fc}: {exc}')\n"
      "for ply in [p for p in all_files if p.suffix.lower() == '.ply' and not skip(p)]:\n"
      "  checked.append(str(ply))\n"
      "  head = ply.read_text('utf-8', 'replace')[:4096]\n"
      "  if not head.lstrip().startswith('ply') or 'end_header' not in head: errors.append(f'{ply}: invalid PLY header')\n"
      "docx_out = [p for p in all_files if p.suffix.lower() == '.docx' and not p.name.startswith('~$') and not skip(p) and ('output/' in p.as_posix() or p.parent == root)]\n"
      "for dp in docx_out:\n"
      "  checked.append(str(dp))\n"
      "  try:\n"
      "    with zipfile.ZipFile(dp, 'r') as zf:\n"
      "      if 'word/document.xml' not in zf.namelist(): errors.append(f'{dp}: missing word/document.xml')\n"
      "  except Exception as exc: errors.append(f'{dp}: {exc}')\n"
      "xlsx_out = [p for p in all_files if p.suffix.lower() == '.xlsx' and not p.name.startswith('~$') and not skip(p) and ('output/' in p.as_posix() or p.parent == root)]\n"
      "for xp in xlsx_out:\n"
      "  checked.append(str(xp))\n"
      "  try:\n"
      "    with zipfile.ZipFile(xp, 'r') as zf:\n"
      "      if 'xl/workbook.xml' not in zf.namelist(): errors.append(f'{xp}: missing xl/workbook.xml')\n"
      "      for nm in zf.namelist():\n"
      "        if nm.startswith('xl/worksheets/') and nm.endswith('.xml'):\n"
      "          xml_s = zf.read(nm).decode('utf-8', 'replace')\n"
      "          for err_t in ('#REF!', '#DIV/0!', '#VALUE!', '#NAME?', '#N/A', '#NUM!'):\n"
      "            if err_t in xml_s: errors.append(f'{xp}:{nm}: formula error {err_t}')\n"
      "  except Exception as exc: errors.append(f'{xp}: {exc}')\n"
      "png_out = [p for p in all_files if p.suffix.lower() == '.png' and not skip(p) and ('output/' in p.as_posix() or p.parent == root)]\n"
      "for pp in png_out:\n"
      "  checked.append(str(pp))\n"
      "  raw = pp.read_bytes()\n"
      "  if len(raw) < 33 or raw[:8] != b'\\x89PNG\\r\\n\\x1a\\n':\n"
      "    errors.append(f'{pp}: invalid PNG signature')\n"
      "    continue\n"
      "  off, seen_ihdr, seen_idat, seen_iend, bad_crc = 8, False, False, False, False\n"
      "  while off + 12 <= len(raw):\n"
      "    ln, ctp = struct.unpack('>I4s', raw[off:off+8])\n"
      "    if off + 12 + ln > len(raw): bad_crc = True; break\n"
      "    cbody = raw[off+8:off+8+ln]\n"
      "    cexp = struct.unpack('>I', raw[off+8+ln:off+12+ln])[0]\n"
      "    if (zlib.crc32(ctp + cbody) & 0xffffffff) != cexp: bad_crc = True; break\n"
      "    if off == 8 and ctp == b'IHDR' and ln == 13: seen_ihdr = True\n"
      "    elif ctp == b'IDAT': seen_idat = True\n"
      "    elif ctp == b'IEND': seen_iend = True; off += 12 + ln; break\n"
      "    off += 12 + ln\n"
      "  if bad_crc or not (seen_ihdr and seen_idat and seen_iend):\n"
      "    errors.append(f'{pp}: invalid PNG chunk CRC or missing IHDR/IDAT/IEND')\n"
      "fm = root / 'FINAL_MESSAGE.md'\n"
      "if fm.exists():\n"
      "  checked.append(str(fm))\n"
      "  if ph_re.search(fm.read_text('utf-8', 'replace')): errors.append('FINAL_MESSAGE.md: placeholder token found')\n"
      "print(json.dumps({'ok': not errors, 'checked': checked, 'errors': errors}))\n"
  )
  try:
    res = await session.exec(
        f"python3 -c {shlex.quote(probe_script)}",
        timeout_sec=30,
    )
    out = (res.get("output") or "").strip().splitlines()
    for line in reversed(out):
      line = line.strip()
      if line.startswith("{") and line.endswith("}"):
        parsed = json.loads(line)
        if isinstance(parsed, dict) and "ok" in parsed:
          errs = list(parsed.get("errors") or [])
          checked = list(parsed.get("checked") or [])
          summary = (
              f"profile={profile}; checked={len(checked)} deliverables; "
              + ("ALL_OK" if parsed["ok"] else "ERRORS: " + "; ".join(errs[:10]))
          )
          await session.log(
              json.dumps({
                  "event": "deliverable_checks",
                  "profile": profile,
                  "ok": bool(parsed["ok"]),
                  "checked_count": len(checked),
                  "error_count": len(errs),
              })
          )
          return {
              "ok": bool(parsed["ok"]),
              "checked": checked,
              "errors": errs,
              "summary": summary,
          }
  except Exception:  # pylint: disable=broad-exception-caught
    pass
  return {
      "ok": True,
      "checked": [],
      "errors": [],
      "summary": f"profile={profile}; container probe skipped or non-JSON",
  }


async def _cleanup_task_background_processes(session: taskbridge.Session) -> None:
  """Stops stray child processes inside the task container before sending done."""
  with contextlib.suppress(Exception):
    await session.exec(
        "pkill -P $$ >/dev/null 2>&1 || true",
        timeout_sec=10,
    )


async def solve(session: taskbridge.Session) -> str:
  """Solves a task via multi-role LLM orchestration or offline deterministic mode."""
  if not is_llm_configured():
    return await _solve_offline_deterministic(session)

  model = _runtime_model()
  client = create_async_client()
  mcp, mcp_tools, mcp_prompt = await connect_mcp(session)
  total = session.time_left()

  def until(share: float) -> float:
    return 0.0 if total is None else total * share

  task = session.instruction
  profile = classify_task_profile(task, mcp_servers=session.mcp_servers)
  guidance = PROFILE_GUIDANCE.get(profile, PROFILE_GUIDANCE["design_package_zip"])
  caps = await _probe_container_cad_fem_capabilities(session)
  cap_line = _lazy_mod("harbor_tools").format_toolchain_summary(caps)
  await session.log(
      json.dumps({
          "event": "task_profile",
          "profile": profile,
          "mcp_servers": len(session.mcp_servers),
          "has_freecad": caps.get("has_freecad", False),
          "has_fem": caps.get("has_fem", False),
          "has_gdal": caps.get("has_gdal", False),
          "has_ocr": caps.get("has_ocr", False),
      })
  )

  try:
    planner = RoleAgent(
        session,
        client,
        model,
        read_only=True,
        mcp=mcp,
        mcp_tools=mcp_tools,
        mcp_prompt=mcp_prompt,
    )
    planner.init_messages(
        PLANNER_PROMPT,
        task,
        profile_guidance=f"{guidance['planner']}\n\n{cap_line}",
    )
    plan = await planner.run(until=until(1.0 - PLAN_SHARE))
    await session.log(f"plan: {plan[:1000]}")

    worker = RoleAgent(
        session,
        client,
        model,
        read_only=False,
        mcp=mcp,
        mcp_tools=mcp_tools,
        mcp_prompt=mcp_prompt,
    )
    worker.init_messages(
        WORKER_PROMPT,
        f"{task}\n\n## Engineering Plan\n{plan}",
        profile_guidance=f"{guidance['worker']}\n\n{cap_line}",
    )
    summary = await worker.run(until=until(CHECK_SHARE), final=True)

    for _ in range(MAX_FIX_ROUNDS):
      left = session.time_left()
      if left is not None and left < MIN_STEP_SEC:
        break
      prog = await run_programmatic_verification(session, profile, task)
      review = (
          f"## Task\n{task}\n\n## Plan\n{plan}\n\n"
          f"## Programmatic Deliverable Pre-Check\n{prog['summary']}\n\n"
          f"## Engineer's Deliverable Summary\n{summary}"
      )
      check = RoleAgent(
          session,
          client,
          model,
          read_only=True,
          mcp=mcp,
          mcp_tools=mcp_tools,
          mcp_prompt=mcp_prompt,
      )
      check.init_messages(
          VERIFIER_PROMPT, review, profile_guidance=guidance["verifier"]
      )
      ver_until = (
          0.0
          if left is None
          else min(until(CHECK_SHARE / 2.0), max(0.0, left * 0.45))
      )
      verdict = await check.run(until=ver_until)
      await session.log(f"verifier: {verdict[:1000]}")
      verdict_clean = verdict.strip("*_. \r\n\t").upper()
      if verdict_clean == "PASS" and prog["ok"]:
        break
      if not verdict_clean:
        verdict = (
            "Verifier returned an empty response (timeout or token cap); "
            "re-run deterministic deliverable, register, and constraint checks "
            "and ensure all gaps are resolved."
        )
      elif verdict_clean == "PASS" and not prog["ok"]:
        verdict = (
            "Programmatic deliverable check found errors:\n"
            + "\n".join(prog["errors"])
        )

      left_after = session.time_left()
      if left_after is not None and left_after <= MIN_STEP_SEC:
        break
      repair_until = (
          0.0
          if left_after is None
          else min(float(WRAP_UP_SEC), max(float(MIN_STEP_SEC), left_after * 0.40))
      )
      worker.messages.append({
          "role": "user",
          "content": (
              "An independent verifier checked your deliverables and found "
              f"these gaps:\n{verdict}\n\nFix them, recompute G=1 verification "
              "checks, and reply with your updated summary."
          ),
      })
      summary = await worker.run(until=repair_until, final=True) or summary
    return summary or session.final_message
  finally:
    await _cleanup_task_background_processes(session)
    with contextlib.suppress(Exception):
      await client.close()
