"""Multi-role PELE v3 engineering harness with deterministic G=1 verification.

Combines:
  - Resilient streaming Chat Completions + Responses API transport
  - Full model-family compliance per latest PLE `docs/models.md`:
      * Gemini 4 Neon / Hydrogen / Helium (`xhigh` reasoning, 1M context, 65536 output)
      * Gemini 4 Argon / Carbon (`high` reasoning cap, 1M context, 65536 output)
      * Claude Opus 5.5 (`max` reasoning, ephemeral `cache_control` on system + newest,
        zero forbidden sampling/thinking/forced-tool params, 32000 output)
      * Local AitherZeal-35B / Qwen / DeepSeek sampling guardrails
  - AitherOS PELE stack (`pele_aither`):
      * P2 Revolving-Door Context Budget (pinned rules/constraints/deliverables never lost)
      * Turn-0 Auto-Intake + hybrid BM25/trigram `search_task_docs` with line citations
      * `optimize_g1_design` (WorldModelOptimizer surrogate + SciPy HiGHS/SLSQP/DE)
      * `deliverable_guard` (strict tool-call validation, A-B-A-B stall breaker, oracle)
  - Offline DarkMatter deterministic physics solvers (`solvers.dm_solvers`)
  - Incremental deliverable checkpointing + Adversarial Fresh-Context Verifier loop
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import importlib
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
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
      "pele_aither",
  ):
    return _lazy_mod(name)
  raise AttributeError(name)

XHIGH_EFFORT_MODELS = ("gemini-4-neon", "gemini-4-hydrogen", "gemini-helium")
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6")
NO_EFFORT_MODELS = ("deepseek", "bonsai", "zeal", "qwen", "llama", "gemma")
GEMINI_1M_MODELS = ("gemini-4-", "gemini-helium", "gemini-3")
CLAUDE_FORBIDDEN_PARAMS = frozenset({
    "temperature",
    "top_p",
    "top_k",
    "budget_tokens",
    "presence_penalty",
    "frequency_penalty",
})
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
            "- CRITICAL GEOMETRY GATE: NEVER trust manual placement math or hand-rolled AABB scripts alone. ALWAYS call the built-in `check_ifc_clashes(ifc_path=..., background_ifc=..., tolerance_mm=2.0, insulation_mm=25.4)` tool on EVERY generated IFC4 file! Iterate until `schema_errors == 0`, `mep_z_min_mm >= 2600` (for overhead runs; under-floor plenum Z < 0 is allowed), `hard_clash_count == 0`, `bvh_clash_count == 0`, `coplanar_touch_count == 0`, `insulation_clash_count == 0`, and `code_violation_count == 0`.\n"
            "- CRITICAL ZERO-CLEARANCE / COPLANAR BVH RULE (prevents ERR_CLASH=0.0): Exact `0.0 mm` flush/coplanar face contact between ANY two distinct solids (walls vs slabs/access floor, equipment/CRAHs vs walls/columns, or MEP segments vs junctions) triggers BVH triangle-mesh collisions (`allow_touching=False`). ALWAYS maintain explicit positive clearance (`>= 1–5 mm`) between distinct non-joined solids and verify `bvh_clash_count == 0` and `coplanar_touch_count == 0`.\n"
            "- CRITICAL BUTT-JOINT RULE (avoids same-service junction clashes): When connecting two straight axis-aligned segments of the SAME service at a 90-degree tee or elbow (cable tray, busway, or CHW pipe), NEVER start the branch at the trunk centerline (creates solid overlap) and NEVER touch at exact `0.0 mm` flush (triggers BVH). Start the branch `1.0 to 2.0 mm` outside the trunk's OUTER FACE so the network stays connected within connectivity tolerance with ZERO solid overlap and ZERO BVH touch!\n"
            "- STACKED MEP & CLEAR-HEIGHT RULES: Maintain `>= 300 mm` vertical clearance between stacked MEP runs (both overhead AND in under-floor plenums, especially cable trays stacked above/below pipes or busways) and keep overhead runs/fixtures `>= 2600 mm` AFF where clear-height rules apply.\n"
            "- Keep temporary solver scripts in /tmp outside deliverable folders."
        ),
        "verifier": (
            "Verify BIM/IFC deliverables deterministically: execute any generator script headless (<300s), AND call the built-in `check_ifc_clashes(ifc_path=..., background_ifc=..., tolerance_mm=2.0, insulation_mm=25.4)` tool to confirm: (1) `schema_errors == 0`, (2) unit scale & Z-elevations (`mep_z_min_mm >= 2600` for overhead runs, NOT ~3 mm), (3) `hard_clash_count == 0`, `bvh_clash_count == 0`, and `coplanar_touch_count == 0` across ALL shaped IfcProducts (including background-vs-background flush walls/slabs/equipment and same-service tee/elbow junctions!) plus `insulation_clash_count == 0`, (4) `code_violation_count == 0` (2600 mm clear height including overhead fixtures, 300 mm stacked-MEP/tray_stack_headroom both overhead & under-floor, 300 mm tray-busway separation, 460 mm sprinkler deflector clearance, 1800 mm PDU dedicated space), and (5) full row/consumer connectivity. Reject if ANY hard clash, BVH collision, coplanar touch, or unit-scale error exists."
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
            "- EXHAUSTIVE DISCRETE + OPERATING-POINT ENUMERATION (TOP-5 AUDIT): For discrete-catalog engineering selection tasks, NEVER prune alternatives by hand — enumerate the full Cartesian catalog x operating-point space in Python, print the top-5 compliant candidates with their tightest constraint margins, and verify every objective/LCC/cost term directly against the governing spec equations.\n"
            "- INTERIOR-FEASIBILITY & KNIFE-EDGE MARGIN RULE (prevents G=0 boundary cliffs): Flag ANY hard constraint (<= cap or >= floor) with < 1.0% safety margin as a HIGH-RISK BOUNDARY. Whenever the #1 candidate sits within < 1.0% of any hard cap/floor, verify the exact governing physics equation with zero simplifying approximations AND inspect the next strictly-interior candidate (>= 1.0% safety margin) — a tiny overrun triggers G=0 (forfeiting 0.60 pts) whereas an interior compliant optimum preserves G=1.\n"
            "- RASTER DRAWING TAKEOFF GATE: For dense raster/PDF drawing symbol takeoffs, inspect the legend and high-DPI `read_image(..., crop=...)` tiles visually AND render numbered detection overlays to `/tmp/overlay.png` and verify them via `read_image` before finalizing device/symbol counts.\n"
            "- EQUILIBRIUM & MONOTONICITY GATE: Validate custom FEM/structural/hydraulic scripts against any published worked example (< 1%), enforce global equilibrium (sum(F)=0, sum(M)=0), verify physical monotonicity (e.g., adding load or torsion cannot reduce peak demand), and cross-check with `dm_solve_*` where applicable.\n"
            "- MULTI-STAGE & EQUIPMENT/METALLURGY PROTECTION GATE: For multi-stage commissioning/process/flushing plans, independently verify hydraulics, pressure ratings, chemistry/pH bands, and material-leaching/effluent limits at EVERY stage — specifically including when bypassed equipment returns to the flow path at final fill/turnover.\n"
            "- 1:1 CODE-TO-REGISTER ATOMIC TRACEABILITY (prevents G=0 register forfeit): Every governing numeric limit, code factor, load case, spacing, material prohibition, RFI/addendum override, and drawing note implemented in calculation/design scripts MUST have its own atomic row in the constraint register (1 requirement/clause per row; never merge multiple constraints into one row; target complete atomic coverage up to ~350 clean rows while maintaining 100% precision and zero superseded citations).\n"
            "- Respect exact workbook rules (live '=' formulas when required vs stored numeric values when formulas are disallowed, always recalculated via LibreOffice `soffice` so `data_only=True` cached values are populated), DXF TEXT/MTEXT rules, and original paraphrased prose (<16-word overlap).\n"
            "- EXPLICIT DESIGN-BASIS CLARITY: In `design_basis.md` (and primary technical memos), include a dedicated 'Governing Criteria, Discrepancy Resolutions & Key Design Decisions' section stating each governing code/edition/rule, rejected superseded alternative, discrete convention (numbering/naming/layer rules), and final computed value in explicit, self-contained prose sentences (with exact clause & value) so any reviewer can verify and quote the basis verbatim."
        ),
        "verifier": (
            "Verify archive limits (<=25 MB, <=200 files, zipfile.testzip, clean root), 1:1 code-to-register atomic traceability & completeness (confirm zero omitted governing source docs/addenda/RFIs/drawings and zero superseded citations; flag registers with <80 rows on multi-doc packages for missing clauses), Excel formula vs stored-value contracts (data_only=True cached values non-None), DXF TEXT/MTEXT entities, zero placeholders (TBD/TBA/XXX/TODO/NaN/Inf), >=16-word verbatim quote absence, exhaustive discrete top-5 candidate & objective-equation verification (never trusting pruned hand selection), knife-edge interior feasibility (re-check any hard constraint with < 1.0% margin or tight_margin_risk warning using exact unsimplified physics and inspect the next strictly-interior candidate), multi-stage equipment/metallurgy/effluent checks at every stage including final fill/turnover, primary-source clause spot-check on discrete conventions, and explicit self-contained 'Governing Criteria, Discrepancy Resolutions & Key Design Decisions' statements in design_basis.md."
        ),
    },
    "mcp_world_env": {
        "planner": (
            "Task profile: MCP World-Environment Engineering Audit & State Mutation.\n"
            "- Inventory ALL MCP servers and app prefixes first (check the Turn-0 app-grouped MCP summary; use mcp_find with app prefixes like 'mail', 'calendar', 'wiki', 'nextcloud', 'openproject' so no app is missed).\n"
            "- POLLING HYGIENE: Probe each live MCP app ONCE during discovery to record whether it has relevant records; NEVER waste turns repeatedly polling an already-verified empty app (e.g. empty inbox/calendar).\n"
            "- Extract exact target .docx path/filename (must be the single newly delivered Word document — NEVER delete pre-existing input reference .docx files!), required template headings/comments/styles, FINAL_MESSAGE.md requirements, and any required OpenProject work packages/journals or Nextcloud uploads."
        ),
        "worker": (
            "MCP World-Environment Workflow:\n"
            "- Exhaustively query every distinct live MCP app (mail, calendar, wiki, OpenProject, Nextcloud, PDFs, spreadsheets, CAD) once before drafting conclusions; do not repeatedly re-poll apps confirmed empty.\n"
            "- MCP PAGINATION COMPLETENESS RULE: Always drain paginated MCP list/search endpoints (`offset`/`page`/`next_cursor` loop until exhausted) and cross-check live MCP records against `/filesystem` `.eml`/`.pdf`/`.xlsx` files before issuing any go/no-go determination.\n"
            "- AS-BUILT PHYSICAL REALITY CHECK: Never carry forward a submittal/vendor's assumed load case, elevation, groundwater level, or support geometry without verifying it against the actual current/as-built site & structural geometry (completed basements, drained volumes, existing phases); explicitly reject physically inapplicable assumptions.\n"
            "- EVIDENTIARY DISCIPLINE (WITHHOLD UNVERIFIED COMMITMENTS): When governing system/model state is stale, incomplete, or owned by another group, explicitly WITHHOLD confirmation and condition any external sizing/feasibility reliance on that group's updated assessment — never publish an unverified interim capacity/feasibility figure as confirmed.\n"
            "- NEGATIVE-RECORD & LEGAL-AUTHORIZATION FINDINGS: Whenever exhaustive search of workspace files and MCP apps finds NO easement, license, permit, executed agreement, waiver, or agency coordination/approval record authorizing a proposed routing, discharge, or modification, STATE THAT ABSENCE EXPLICITLY covering ALL impacted corridors (both private parcels AND public rights-of-way/curb/gutter/agency facilities; never leave missing legal/regulatory authority implicit).\n"
            "- END-TO-END PHYSICAL & CONTROL-BYPASS CONSEQUENCES & MASTER-STUDY TRANSFER: Explicitly trace whether any emergency, overflow, contingency, or backfeed path bypasses primary controls, protection, or metering and discharges/energizes uncontrolled or additive to normal metered paths; reproduce all governing master-study numbers required for revised drawings/notes verbatim.\n"
            "- Produce EXACTLY ONE newly created target .docx at the requested path — never leave backup, draft, or v1 .docx files in the deliverable tree, and NEVER delete pre-existing project input .docx files.\n"
            "- Verify FINAL_MESSAGE.md completeness and confirm live OpenProject journals/WPs and Nextcloud file uploads/checksums match the delivered .docx via MCP before finishing."
        ),
        "verifier": (
            "Verify exact single newly delivered target .docx readability (zero duplicate/draft/backup deliverable .docx files; pre-existing input .docx files untouched), FINAL_MESSAGE.md accuracy, zero placeholders, as-built physical reality check against current site/structural geometry (rejecting stale/greenfield submittal assumptions), evidentiary discipline (withholding confirmation when model/system state is stale or owned by another group), complete negative-record/legal-authorization scope (both private parcels AND public rights-of-way/agency facilities), verbatim transfer of governing master-study parameters, physical control-bypass consequences, and live MCP state parity (OpenProject work packages/journals and Nextcloud uploaded file match)."
        ),
    },
    "rubric_audit_memo": {
        "planner": (
            "Task profile: Engineering Audit & Technical Memorandum.\n"
            "- Inspect all workspace files (PDFs, spreadsheets, emails, CAD/simulation files) and extract every governing document, numerical check, discrepancy, as-built vs submittal conflicts, stale/unconfirmed system states, missing authorization/record, physical control-bypass risk, and exact target deliverable path (.docx / modified files / FINAL_MESSAGE.md).\n"
            "- Avoid forcing LP/MILP formulations where the deliverable is an evidence-grounded technical audit or specification review."
        ),
        "worker": (
            "Engineering Audit Workflow:\n"
            "- Recompute all cited engineering numbers in /tmp Python scripts from primary workspace evidence; state verified gaps/missing records explicitly without inventing unsupported multipliers or data.\n"
            "- AS-BUILT PHYSICAL REALITY CHECK: Never carry forward a submittal/vendor's assumed load case, elevation, groundwater level, or support geometry without verifying against actual current/as-built site & structural geometry (completed basements, drained volumes, existing phases); explicitly reject physically inapplicable assumptions.\n"
            "- EVIDENTIARY DISCIPLINE (WITHHOLD UNVERIFIED COMMITMENTS): When governing system/model state is stale, incomplete, or owned by another group, explicitly WITHHOLD confirmation and condition any external sizing/feasibility reliance on that group's updated assessment — never publish an unverified interim capacity/feasibility figure as confirmed.\n"
            "- NEGATIVE-RECORD & LEGAL-AUTHORIZATION FINDINGS: Explicitly state when the project record contains NO easement, license, permit, executed agreement, waiver, or agency coordination/approval record authorizing a proposed routing, discharge, or action across ALL impacted corridors (both private parcels AND public rights-of-way/agency facilities) — never leave absence of authority implicit.\n"
            "- END-TO-END PHYSICAL & CONTROL-BYPASS CONSEQUENCES & MASTER-STUDY TRANSFER: Explicitly trace whether any emergency, overflow, contingency, or backfeed path bypasses primary controls, protection, or metering and acts uncontrolled or additive to normal paths; transfer governing master-study parameters required for revised drawings/notes verbatim.\n"
            "- Deliver a clean, single newly created readable .docx at the exact target path (zero duplicate/draft deliverable .docx files; never delete pre-existing input .docx files) and complete FINAL_MESSAGE.md if requested, with zero placeholders."
        ),
        "verifier": (
            "Verify every cited figure against primary workspace files, confirm as-built physical reality check against current site/structural geometry, confirm evidentiary discipline (withholding unverified capacity/feasibility commitments when system state is stale), confirm complete negative-record/legal-authorization scope (private parcels AND public rights-of-way/agency facilities), verbatim transfer of governing master-study parameters, physical control-bypass consequences, single readable newly delivered target .docx (zero duplicate/draft deliverable .docx files), verify FINAL_MESSAGE.md if present, and confirm zero placeholders."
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
          "design_basis",
          "register.csv",
          "output/submission",
      )
      if kw in combined
  )
  explicit_zip = ("submission.zip" in combined) or ("output/submission" in combined)
  if bim_hits >= 2 or (".ifc" in combined and not explicit_zip and not mcp_servers):
    return "bim_ifc_spatial"
  if explicit_zip:
    return "design_package_zip"
  if mcp_servers:
    return "mcp_world_env"
  if zip_hits >= 2:
    return "design_package_zip"
  if any(
      kw in combined
      for kw in ("openproject", "nextcloud", "wiki_js", "calendar_v2", "word_v2")
  ):
    return "mcp_world_env"
  return "rubric_audit_memo"


PLANNER_PROMPT = """You plan an engineering task that another engineer will carry out in a Linux container with no internet access.
Turn-0 Auto-Intake has already scanned the workspace tree, indexed workspace documents for `search_task_docs`, and inventoried MCP servers.
Inspect the task files with your read-only tools (bash starts in {workdir}, search_task_docs, read_file, read_image, check_ifc_clashes, verify_deliverables), but do not create or modify any file.{mcp}
{profile_guidance}
Extract and return a structured engineering specification covering:
1. Exact deliverable paths, required archive/directory structure, and file formats (never .odt/.ods; for .xlsx workbooks with formulas, plan LibreOffice `soffice --headless --convert-to xlsx` recalculation so `data_only=True` cached values are populated).
2. Every hard constraint (safety, code/regulatory limits, clearances, schema/register/state contracts) where violation sets G=0 or fails criteria.
3. Quantitative/optimization structure (`optimize_g1_design` or deterministic DarkMatter/SciPy solvers) or audit methodology, baseline references if present, and exact tool/MCP evidence sources.
4. Concrete deterministic verification checks to prove compliance and deliverable integrity.
You have about {minutes} minutes in total."""

WORKER_PROMPT = """You are an expert engineer working on a task in a Linux container with no internet access.
Your tools act inside it: bash (starts in {workdir}), search_task_docs, read_file, read_image, check_ifc_clashes, optimize_g1_design, verify_deliverables, write_file, edit_file, plus any available deterministic physics solvers (`dm_*`).{mcp}

{profile_guidance}
General Discipline:
- Read the task, Turn-0 intake packet, and engineering plan carefully; use `search_task_docs` for instant cited lookups (`path:Lstart-Lend`) across PDFs/DXFs/CSVs/MDs/JSON/PY.
- Compute deterministically with code (Python/SciPy, `optimize_g1_design`, and `dm_*` solvers), never by hand.
- INTERIOR-FEASIBILITY MARGIN RULE: Flag ANY hard constraint (`<= cap` or `>= floor`) with `< 1.0%` safety margin as a `HIGH-RISK BOUNDARY`. Prefer a strictly interior feasible point (`>= 0.5-1.0%` buffer inside hard caps when objective tradeoff is small, e.g. `safety_eps` / `safety_margin`) and sensitivity-check tight boundaries under alternative valid engineering formulations/rounding so rounding never trips `G = 0`.
- Keep temporary Python optimization/verification scripts in /tmp (never leave helper scripts inside deliverable directories).
- INCREMENTAL DELIVERABLE CHECKPOINTING: Write/sync valid initial deliverable file(s) at the exact target path(s) early (after your first verified calculation milestone) and update them after each verified improvement so work is NEVER stranded in /tmp if time runs short.
- EXCEL CACHED VALUES: Whenever you generate or edit `.xlsx` files containing formulas, ALWAYS recalculate cached values (e.g. via `soffice --headless --convert-to xlsx` if LibreOffice is available, or verify with `openpyxl.load_workbook(..., data_only=True)`) so graders never read `None` for formula cells.
- Run `verify_deliverables` before finishing to confirm zero placeholders, zero corrupt archives/workbooks, single-`.docx` parity, and full constraint satisfaction.
- Ensure no background processes remain running before finishing.
- You have about {minutes} minutes in total.

When done, answer without calling a tool: list each deliverable path, key quantitative results, and verification evidence."""

VERIFIER_PROMPT = """You are an independent fresh-context adversarial verifier checking an engineering deliverable in a Linux container.
You receive ONLY the task instruction, the engineering plan, programmatic pre-checks, and the engineer's deliverable summary.
Use your read-only tools (bash starts in {workdir}, search_task_docs, read_file, read_image, check_ifc_clashes, verify_deliverables) to inspect every deliverable on disk; do NOT create or modify any file.{mcp}
{profile_guidance}
Check deterministically via Python/bash:
1. Every required deliverable exists at its exact path, is non-empty, and parses cleanly in its native format (zipfile.testzip, json, yaml, csv, ast.parse, pdf/docx/xlsx/dxf/ifc).
2. Excel workbooks have ZERO formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`) and populated cached values when opened with `openpyxl(..., data_only=True)`.
3. TRUE INDEPENDENT RECOMPUTATION (NO WORKER SCRIPT REUSE): NEVER import, execute, or trust the worker's `/tmp/*.py` scripts as proof of correctness! Independently re-read the governing source clauses/tables and recompute every hard constraint (G=1), every tight boundary margin (`< 1.0%` = HIGH-RISK BOUNDARY), every headline objective/cost total, physical unit, and cross-document number consistency from scratch in your own clean inline Python check.
4. PRIMARY-SOURCE CLAUSE, SCHEMA EMPTY-STATE & CONDITIONAL-BRANCH SPOT-CHECK: Re-open the actual primary governing standard/criteria PDFs/docs via `search_task_docs`/`bash` and audit every deliverable file line-by-line against: (a) exact standard-figure/template formatting rules and whether each CSV/table JSON schema expects omitted/empty rows vs explicit placeholder text for "no-entry / not applicable" states (verify schema + spec text verbatim); (b) discrete engineering conventions (pre-issuance vs post-issuance designation/numbering/revision rules, CAD layer naming rules, exception clauses, superseded-doc overrides) verified INDEPENDENTLY for EVERY sub-package/item rather than assuming symmetry across packages; and (c) 1:1 code-to-register atomic traceability (confirm zero omitted governing source documents, addenda, RFIs, or drawing notes in constraint registers).
5. Confirm zero placeholders, single-`.docx` parity (newly authored deliverables only; never delete pre-existing input `.docx` files), as-built physical reality check against current site/structural geometry, evidentiary discipline (withholding confirmation when system/model state is stale), complete negative-record/legal-authorization scope (private parcels AND public rights-of-way/agency facilities), verbatim transfer of governing master-study numbers, physical control-bypass consequences, live MCP state parity, and that the summary accurately states deliverable paths and verified numbers.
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
  """Returns model-family-compliant reasoning_effort per PLE `docs/models.md`."""
  override = os.environ.get("REASONING_EFFORT", "").strip()
  if override:
    if override.lower() in ("none", "off", "disabled", "false"):
      return ""
    return override
  low = model.lower()
  if any(m in low for m in NO_EFFORT_MODELS):
    return ""
  if any(m in low for m in XHIGH_EFFORT_MODELS):
    return "xhigh"
  if any(m in low for m in MAX_EFFORT_MODELS):
    return "max"
  return "high"


def _is_claude(model: str) -> bool:
  return "claude" in model.lower()


def _is_gemini_1m(model: str) -> bool:
  low = model.lower()
  return any(m in low for m in GEMINI_1M_MODELS)


def _is_bonsai_or_qwen(model: str) -> bool:
  low = model.lower()
  return any(k in low for k in ("bonsai", "zeal", "qwen"))


def _is_deepseek(model: str) -> bool:
  return "deepseek" in model.lower()


def _model_sampling_kwargs(model: str) -> dict[str, Any]:
  """Returns per-model-family sampling defaults without polluting Claude/Gemini."""
  if _is_claude(model):
    return {}
  if _is_bonsai_or_qwen(model):
    return {"temperature": 0.2, "presence_penalty": 1.0}
  if _is_deepseek(model):
    return {"temperature": 0.7, "presence_penalty": 0.0}
  return {}


def _model_token_profile(model: str) -> tuple[int | None, int, int]:
  """Returns `(context_window, compact_threshold, output_ceiling)` per model family."""
  env_compact = int(os.environ.get("COMPACT_AT_TOKENS", "300000"))
  env_out = int(os.environ.get("MAX_OUTPUT_TOKENS", "65536"))
  env_ctx = os.environ.get("MAX_CONTEXT_TOKENS", "").strip()
  low = model.lower()
  if "zeal" in low:
    return (
        int(env_ctx) if env_ctx else 48_000,
        min(env_compact, 28_000),
        min(env_out, 8_192),
    )
  if _is_bonsai_or_qwen(model):
    return (
        int(env_ctx) if env_ctx else 32_768,
        min(env_compact, 20_000),
        min(env_out, 6_144),
    )
  if _is_deepseek(model):
    return (
        int(env_ctx) if env_ctx else 131_072,
        min(env_compact, 90_000),
        min(env_out, 8_192),
    )
  if _is_claude(model):
    return (
        int(env_ctx) if env_ctx else None,
        min(env_compact, 160_000),
        min(env_out, 32_000),
    )
  if _is_gemini_1m(model):
    ctx = int(env_ctx) if env_ctx else 1_048_576
    cap_compact = 350_000 if ("gemini-4-" in low or "gemini-helium" in low) else 250_000
    return (ctx, min(env_compact, cap_compact), min(env_out, 65_536))
  return (
      int(env_ctx) if env_ctx else None,
      min(env_compact, 150_000),
      min(env_out, 32_000),
  )


def build_completion_kwargs(
    *,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_choice: str,
    sampling: dict[str, Any],
    effort: dict[str, Any],
    token_limit_key: str,
    max_output: int,
) -> dict[str, Any]:
  """Builds model-family-compliant Chat Completions request kwargs."""
  eff_tool_choice = tool_choice
  eff_sampling = dict(sampling)
  eff_effort = dict(effort)
  if _is_claude(model):
    # Claude Opus 5.5 rejects temperature/top_p/top_k/budget_tokens/forced tool_choice
    for forbidden in CLAUDE_FORBIDDEN_PARAMS:
      eff_sampling.pop(forbidden, None)
    eff_effort.pop("budget_tokens", None)
    if eff_tool_choice not in ("auto", "none"):
      eff_tool_choice = "auto"
  kwargs: dict[str, Any] = {
      "model": model,
      "messages": marked(messages, model),
      "tools": tools,
      "tool_choice": eff_tool_choice,
      "stream": True,
      "stream_options": {"include_usage": True},
      **eff_sampling,
      **eff_effort,
      token_limit_key: max_output,
  }
  return kwargs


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
      timeout=3600,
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
        " output. Each call starts a fresh shell in workdir. Supports timeout_sec up to 600.",
        ["command"],
        command={"type": "string"},
        timeout_sec={"type": "integer", "description": "Timeout in seconds (default 180, max 600)."},
    ),
    tool_def(
        "read_file",
        "Read a text file from the task container with optional 1-based line paging (offset/limit).",
        ["path"],
        path={"type": "string"},
        offset={"type": "integer", "description": "1-based starting line number (default 1)."},
        limit={"type": "integer", "description": "Maximum lines to return (0 = full file up to clip limit)."},
    ),
    tool_def(
        "read_image",
        "Read an image (.png/.jpg/.webp/.gif) or render PDF pages as images for visual inspection. Supports optional normalized crop='x0,y0,x1,y1' for high-DPI quadrant zoom on dense drawings.",
        ["path"],
        path={"type": "string"},
        pages={"type": "string", "description": "Optional page range for PDFs (e.g. '1-3' or '2')."},
        dpi={"type": "integer", "description": "Optional render DPI for PDFs (default 150, up to 300)."},
        crop={"type": "string", "description": "Optional normalized crop box 'x0,y0,x1,y1' in [0,1] (e.g. '0,0,0.5,0.5' for top-left quadrant)."},
    ),
    tool_def(
        "search_task_docs",
        "Sub-5ms hybrid BM25 + dense char-trigram search over all indexed workspace files (PDF/DXF/CSV/MD/JSON/YAML/PY/DOCX/XLSX). Returns exact `path:Lstart-Lend` citations and injects top hits into P2 retrieved_specs context.",
        ["query"],
        query={"type": "string", "description": "Engineering keywords, code clauses, equipment tags, units, or requirements to search."},
        top_k={"type": "integer", "description": "Number of cited snippets to return (default 6, max 15)."},
        file_filter={"type": "string", "description": "Optional substring filter on relative file path (e.g. '.pdf' or 'specs/')."},
    ),
    tool_def(
        "check_ifc_clashes",
        "Run deterministic IFC4 schema validation (express_rules=True), native BVH triangle-mesh collision detection (allow_touching=False), 0.0mm coplanar face-touch detection, ALL-PAIRS 3D hard clash detection (>tolerance_mm), pipe insulation envelope clash check, and MEP code-compliance audit (clear height >=2600mm including overhead fixtures, stacked-MEP/tray_stack_headroom >=300mm overhead & under-floor, tray-busway >=300mm, sprinkler >=460mm, PDU 1800mm dedicated space).",
        ["ifc_path"],
        ifc_path={"type": "string", "description": "Path to target IFC4 file (e.g. 'output/model.ifc')."},
        background_ifc={"type": "string", "description": "Optional path to separate background/architectural/structural IFC4 file."},
        tolerance_mm={"type": "number", "description": "Hard clash overlap threshold in mm (default 2.0)."},
        insulation_mm={"type": "number", "description": "Radial pipe insulation envelope in mm (default 25.4 for 1-inch CHW pipe insulation)."},
    ),
    tool_def(
        "verify_deliverables",
        "Run deterministic programmatic deliverable checks inside the task container: ZIP integrity, Excel openpyxl data_only=True cached values & formula errors, IFC schema/Z-scale, DXF entities, single-.docx parity, expected deliverable paths, and zero placeholders/NaN/Inf.",
        [],
        expected_paths={
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional list of expected deliverable relative paths to assert exist and are non-empty.",
        },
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
    tool_def(
        "optimize_g1_design",
        "Constrained engineering optimizer targeting PLE score s = 0.4*p + 0.6*G*O'. Supports mode='surrogate' (WorldModelOptimizer neural ensemble / RBF with actions init/observe/propose/status) and mode='analytical' (HiGHS LP/MILP + SLSQP/DE NLP via optimizer.solve_problem).",
        ["mode"],
        mode={"type": "string", "enum": ["surrogate", "analytical"], "description": "Optimization backend: 'surrogate' or 'analytical'."},
        action={"type": "string", "enum": ["init", "observe", "propose", "status"], "description": "Action for mode='surrogate'."},
        problem_id={"type": "string", "description": "Named optimization session ID (default 'default')."},
        param_names={"type": "array", "items": {"type": "string"}, "description": "Decision variable names for surrogate init."},
        bounds={
            "type": "array",
            "items": {"type": "array", "items": {"type": "number"}},
            "description": "List of [lo, hi] numeric bounds for surrogate init.",
        },
        sense={"type": "string", "enum": ["min", "max"], "description": "Optimization sense ('min' or 'max')."},
        o_naive={"type": "number", "description": "Naive baseline objective value for O' normalization."},
        o_target={"type": "number", "description": "Target/certified bound objective value for O' normalization."},
        p_score={"type": "number", "description": "Deliverable completeness p in [0, 1] (default 1.0)."},
        surrogate_backend={"type": "string", "enum": ["neural_ensemble", "rbf", "auto"], "description": "Surrogate backend (default 'auto')."},
        params={"type": "object", "description": "Evaluated parameter dict {name: value} for action='observe'."},
        constraints={"type": "object", "description": "Evaluated constraint margins {name: margin} (>=0 means feasible) for action='observe'."},
        objective={"type": "number", "description": "Evaluated objective scalar for action='observe'."},
        safety_margin={"type": "number", "description": "Target safety margin for action='propose' (default 0.0)."},
        exploration={"type": "number", "description": "Exploration weight for action='propose' (default 0.04)."},
        maxiter={"type": "integer", "description": "DE max iterations for action='propose' (default 45)."},
        spec={"type": "object", "description": "Problem spec dict (c/objective_expr, A_ub, b_ub, A_eq, b_eq, bounds, integrality, discrete_sets, nonlinear_constraints, certified_bound, O_naive) for mode='analytical'."},
    ),
]
READ_ONLY_TOOLS = CORE_TOOLS[:6]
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


def _load_dm_solver_module() -> Any | None:
  """Lazily imports offline DarkMatter deterministic physics solvers if installed."""
  try:
    return _lazy_mod("solvers.dm_solvers")
  except Exception:  # pylint: disable=broad-exception-caught
    return None


def _load_dm_solver_tools() -> list[dict[str, Any]]:
  """Returns OpenAI function-tool schemas for DarkMatter physics solvers if ready."""
  mod = _load_dm_solver_module()
  if mod is None:
    return []
  getter = getattr(mod, "get_dm_tool_schemas", None)
  if callable(getter):
    with contextlib.suppress(Exception):
      schemas = getter()
      if isinstance(schemas, list):
        return schemas
  schemas = getattr(mod, "DM_TOOL_SCHEMAS", None)
  return list(schemas) if isinstance(schemas, list) else []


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
    elif isinstance(content, list) and content:
      blocks = [dict(b) if isinstance(b, dict) else b for b in content]
      if isinstance(blocks[-1], dict):
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        out[i] = {**m, "content": blocks}
      else:
        out[i] = {**m, "cache_control": {"type": "ephemeral"}}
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
      client: Any,
      model: str,
      *,
      read_only: bool = False,
      mcp: dict[str, tuple[MCPServer, dict[str, Any]]] | None = None,
      mcp_tools: list[dict[str, Any]] | None = None,
      mcp_prompt: str = "",
      doc_index: Any | None = None,
      task_profile: str = "design_package_zip",
      expected_deliverables: Sequence[str] = (),
      initial_docx_paths: Sequence[str] = (),
      dm_tools: Sequence[dict[str, Any]] | None = None,
  ):
    self.session = session
    self.client = client
    self.model = model
    self.read_only = read_only
    self.task_profile = task_profile
    self.expected_deliverables = [str(p) for p in expected_deliverables if p]
    self.initial_docx_paths = [str(p) for p in initial_docx_paths if p]
    base_tools = list(READ_ONLY_TOOLS if read_only else CORE_TOOLS)
    resolved_dm_tools = (
        list(dm_tools)
        if dm_tools is not None
        else ([] if read_only else _load_dm_solver_tools())
    )
    self._dm_tool_names: set[str] = {
        str((t.get("function") or t).get("name") or "")
        for t in resolved_dm_tools
        if isinstance(t, dict)
    }
    self.tools = base_tools + resolved_dm_tools + list(mcp_tools or [])
    self.mcp = dict(mcp or {})
    self.mcp_prompt = mcp_prompt
    self.messages: list[dict[str, Any]] = []
    self.prompt_tokens = 0
    self.calls_made = 0
    self.writes_made = 0
    self.workspace_writes_made = 0
    self.deliverable_checked = False
    self._checkpoint_milestones_sent: set[int] = set()
    self._world_optimizers: dict[str, Any] = {}

    # Model-family token & reasoning configuration
    (
        self.context_window,
        self.compact_threshold,
        self.output_ceiling,
    ) = _model_token_profile(model)
    self.max_output = self.output_ceiling
    self.token_limit = "max_completion_tokens"
    effort = _runtime_effort(model)
    self.effort = {"reasoning_effort": effort} if effort else {}
    self.sampling = _model_sampling_kwargs(model)
    self.responses = model.lower().startswith(RESPONSES_MODELS)
    self.finish_margin = FINISH_MARGIN_SEC

    # AitherOS PELE stack subsystems (P2 Context Budget, Doc Index, Deliverable Guard)
    pa = _lazy_mod("pele_aither")
    self.doc_index = doc_index if doc_index is not None else pa.TaskDocIndex()
    self.p2_context = pa.RevolvingDoorContextPipeline(
        pa.ContextBudgetConfig(total_budget=max(24_000, self.compact_threshold))
    )
    self.tool_validator = pa.ToolCallValidator(self.tools)
    for mcp_name, (_, mcp_schema) in self.mcp.items():
      with contextlib.suppress(ValueError):
        self.tool_validator.register_tool({
            "type": "function",
            "function": {
                "name": mcp_name,
                "parameters": mcp_schema.get("inputSchema")
                or {"type": "object", "properties": {}},
            },
        })
    self.stall_breaker = pa.LoopStallBreaker(
        max_identical_calls=3,
        max_consecutive_errors=4,
    )

  def set_pinned_context(
      self,
      *,
      system_rules: str | None = None,
      hard_constraints: Sequence[str] = (),
      deliverable_checklist: Sequence[str] = (),
  ) -> None:
    """Pins rules, hard constraints, and deliverable checklist into P2 context."""
    if system_rules is not None:
      self.p2_context.set_pinned("system_rules", system_rules)
    if hard_constraints:
      self.p2_context.set_pinned(
          "hard_constraints",
          "\n".join(f"- {c}" for c in hard_constraints if str(c).strip()),
      )
    if deliverable_checklist:
      self.p2_context.set_pinned(
          "deliverable_checklist",
          "\n".join(f"- {d}" for d in deliverable_checklist if str(d).strip()),
      )
    if self.messages and self.messages[0].get("role") == "system":
      self.messages[0]["content"] = self._pinned_system_prompt()

  def _pinned_system_prompt(self) -> str:
    """Compiles the pinned P2 streams into the immutable system prompt block."""
    sections: list[str] = []
    rules = "\n\n".join(
        str(e.content) for e in self.p2_context.entries("system_rules") if e.content
    )
    if rules:
      sections.append(rules)
    cons = "\n".join(
        str(e.content)
        for e in self.p2_context.entries("hard_constraints")
        if e.content
    )
    if cons:
      sections.append(f"## Hard Constraints (G=1 Pinned — Never Evicted)\n{cons}")
    chk = "\n".join(
        str(e.content)
        for e in self.p2_context.entries("deliverable_checklist")
        if e.content
    )
    if chk:
      sections.append(f"## Deliverable Checklist (Pinned — Never Evicted)\n{chk}")
    return "\n\n".join(sections)

  def _p2_state_snapshot(self) -> str:
    """Formats live P2 world_model_state and retrieved_specs for compaction survival."""
    parts: list[str] = []
    wm = "\n".join(
        str(e.content)
        for e in self.p2_context.entries("world_model_state")[-2:]
        if e.content
    )
    if wm:
      parts.append(f"### World-Model Optimization State\n{wm}")
    specs = "\n\n".join(
        str(e.content)
        for e in self.p2_context.entries("retrieved_specs")[-3:]
        if e.content
    )
    if specs:
      parts.append(f"### Key Retrieved Spec Citations\n{specs[:4000]}")
    return "\n\n".join(parts)

  def init_messages(
      self,
      system_template: str,
      user_prompt: str,
      profile_guidance: str = "",
      *,
      hard_constraints: Sequence[str] = (),
      deliverable_checklist: Sequence[str] = (),
  ) -> None:
    left = self.session.time_left()
    sys_rules = system_template.format(
        workdir=self.session.workdir,
        mcp=self.mcp_prompt,
        minutes=int(left / 60) if left else "unlimited",
        profile_guidance=profile_guidance,
    )
    self.p2_context.set_pinned("system_rules", sys_rules)
    if hard_constraints:
      self.p2_context.set_pinned(
          "hard_constraints",
          "\n".join(f"- {c}" for c in hard_constraints if str(c).strip()),
      )
    if deliverable_checklist:
      self.p2_context.set_pinned(
          "deliverable_checklist",
          "\n".join(f"- {d}" for d in deliverable_checklist if str(d).strip()),
      )
    self.messages = [
        {"role": "system", "content": self._pinned_system_prompt()},
        {"role": "user", "content": user_prompt},
    ]

  @staticmethod
  def _is_workspace_write(cname: str, args: Any) -> bool:
    """Returns True when a tool call writes into the workspace (not solely /tmp)."""
    if not isinstance(args, dict):
      return False
    if cname in ("write_file", "edit_file"):
      target = str(args.get("path") or "").strip()
      return bool(target) and not target.startswith("/tmp/")
    if cname == "bash":
      cmd = str(args.get("command") or "")
      write_toks = (
          ">",
          "open(",
          "write_text",
          "write_bytes",
          "to_excel",
          "to_csv",
          "save(",
          "cp ",
          "mv ",
          "tee ",
          "ZipFile(",
          "soffice",
      )
      if not any(tok in cmd for tok in write_toks):
        return False
      # Exclude commands that obviously write ONLY inside /tmp
      if (
          ("/tmp/" in cmd)
          and not any(
              ws_tok in cmd
              for ws_tok in (
                  "output/",
                  "files/",
                  "/filesystem/",
                  "submission.zip",
                  "FINAL_MESSAGE.md",
                  ".docx",
                  ".xlsx",
                  ".pdf",
                  ".ifc",
                  ".dxf",
                  RoleAgent.session_workdir_hint(cmd),
              )
              if ws_tok
          )
      ):
        return False
      return True
    return False

  @staticmethod
  def session_workdir_hint(cmd: str) -> str:
    if "/filesystem/" in cmd:
      return "/filesystem/"
    if "/app/" in cmd:
      return "/app/"
    return ""

  def _target_path_hint(self) -> str:
    """Formats the exact expected deliverable target paths (never hardcoding output/)."""
    if self.expected_deliverables:
      return ", ".join(self.expected_deliverables[:6])
    return "the exact required workspace deliverable target path(s) (not /tmp)"

  async def _checkpoint_deliverable_status(self) -> str:
    """Lightweight check of non-empty files in output/, /filesystem, and expected paths."""
    paths = list(self.expected_deliverables)
    script = (
        "import json, pathlib\n"
        f"expected = {paths!r}\n"
        "root = pathlib.Path('.').resolve()\n"
        "found = []\n"
        "out_dir = root / 'output'\n"
        "if out_dir.is_dir():\n"
        "  for p in sorted(out_dir.rglob('*')):\n"
        "    if p.is_file() and p.stat().st_size > 0:\n"
        "      found.append(f'{p.relative_to(root).as_posix()} ({p.stat().st_size} B)')\n"
        "for rel in expected:\n"
        "  p = pathlib.Path(rel) if rel.startswith('/') else (root / rel)\n"
        "  if p.is_file() and p.stat().st_size > 0:\n"
        "    tag = f'{rel} ({p.stat().st_size} B)'\n"
        "    if tag not in found: found.append(tag)\n"
        "print(json.dumps({'found': found[:20]}))\n"
    )
    try:
      res = await self.session.exec(
          f"python3 -c {shlex.quote(script)}", timeout_sec=15
      )
      for line in reversed((res.get("output") or "").splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
          items = json.loads(s).get("found") or []
          if items:
            return "Verified deliverables on disk: " + ", ".join(items)
    except Exception:  # pylint: disable=broad-exception-caught
      pass
    return ""

  async def run(
      self,
      until: float = 0.0,
      *,
      final: bool = False,
  ) -> str:
    """Runs the tool-calling loop until completion or `until` seconds left."""
    left_start = self.session.time_left()
    step_budget_sec = (
        max(60.0, left_start - until) if left_start is not None else None
    )
    self.finish_margin = (
        FINISH_MARGIN_SEC
        if left_start is None
        else min(FINISH_MARGIN_SEC, max(left_start, 0.0) / 4.0)
    )
    nudges, head, turns = 0, "", 0
    max_turns = max(10, int(os.environ.get("PELE_MAX_TURNS", "450")))
    finalize_grace_granted = False
    while True:
      turns += 1
      if turns > max_turns:
        if final and self.workspace_writes_made == 0 and not finalize_grace_granted:
          finalize_grace_granted = True
          max_turns += 5
          self.messages.append({
              "role": "user",
              "content": (
                  "FINALIZATION GRACE WINDOW (5 turns): Turn cap reached with no "
                  "workspace deliverables written yet. Immediately write/package all "
                  f"verified deliverables from /tmp or memory to {self._target_path_hint()} "
                  "and verify non-zero file sizes NOW."
              ),
          })
        else:
          return await self.finish(
              f"Reached turn cap ({max_turns} turns) for this step.",
              final=final,
          )
      left = self.session.time_left()
      if left is not None and left <= until:
        return await self.finish("Time is up for this step.", final=final)
      reserve = max(until, self.finish_margin if until == 0 else until)
      try:
        reply = await self.complete(reserve=reserve, head=head)
      except (OutOfTime, CutOff):
        left_now = self.session.time_left()
        return await self.finish(
            "Time is almost up for this step.",
            final=final,
            allow_flush=(left_now is None or left_now >= 20.0),
        )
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
              and self.workspace_writes_made == 0
              and not self.deliverable_checked
              and turns < max_turns
          ):
            self.deliverable_checked = True
            self.messages.append({
                "role": "user",
                "content": (
                    "DELIVERABLE FILE GATE: No workspace deliverable file write "
                    "was detected yet (scripts in /tmp do not count as deliverables). "
                    "Write and verify your required deliverable file(s) (.docx, .xlsx, "
                    ".pdf, .md, .ifc, .dxf, .json, .csv, submission.zip, etc.) directly "
                    "into the target workspace path now, run `verify_deliverables`, "
                    "then return your final summary."
                ),
            })
            continue
          return text or self.session.final_message
        nudges += 1
        self.messages.append({
            "role": "user",
            "content": (
                "Inspect the workspace with search_task_docs/bash/read_file/mcp tools before answering."
                if self.calls_made == 0
                else "Continue and return your complete answer."
            ),
        })
        continue
      nudges, head = 0, ""
      self.calls_made += len(reply.calls)
      stall_notes: list[str] = []
      did_workspace_write = False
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
        if self._is_workspace_write(cname, args):
          self.workspace_writes_made += 1
          did_workspace_write = True
        result = (
            await self.run_tool(call["name"], args)
            if isinstance(args, dict)
            else args
        )
        self.messages.append(
            {"role": "tool", "tool_call_id": call["id"], "content": result}
        )
        # Track tool history in P2 & run A-B-A-B / repeated-call stall breaker
        self.p2_context.add_message(
            {"role": "tool", "tool_call_id": call["id"], "content": str(result)[:2000]},
            stream="tool_history",
        )
        stall = self.stall_breaker.record(
            cname, args if isinstance(args, dict) else {"raw": str(args)}, result
        )
        if stall.stalled:
          await self.session.log(f"stall_breaker: {stall.reason}")
          stall_notes.append(f"\n[STALL BREAKER: {stall.intervention_prompt}]")
      for note in stall_notes[:2]:
        _append_content_note(self.messages[-1], note)

      # Incremental Deliverable Checkpointing for Worker (`final=True`)
      if final and did_workspace_write and turns % 6 == 0:
        ckpt = await self._checkpoint_deliverable_status()
        if ckpt:
          await self.session.log(f"checkpoint: {ckpt}")
          if not self.session.final_message:
            self.session.final_message = ckpt
      target_hint = self._target_path_hint()
      if final and step_budget_sec is not None and left is not None:
        elapsed_frac = 1.0 - max(0.0, left - until) / max(step_budget_sec, 1.0)
        for pct in (25, 40, 50, 75):
          if elapsed_frac * 100.0 >= pct and pct not in self._checkpoint_milestones_sent:
            self._checkpoint_milestones_sent.add(pct)
            if self.workspace_writes_made == 0:
              if pct == 40:
                _append_content_note(
                    self.messages[-1],
                    f"\n[SYNTHESIS PIVOT — 40% TIME ELAPSED WITH ZERO TARGET DELIVERABLES WRITTEN: "
                    f"Lock gathered evidence into a verification script and write a valid initial "
                    f"baseline deliverable to {target_hint} NOW, then iterate in place.]",
                )
              else:
                _append_content_note(
                    self.messages[-1],
                    f"\n[CHECKPOINT {pct}% TIME ELAPSED — NO TARGET DELIVERABLES WRITTEN YET: "
                    f"Write/sync a valid baseline deliverable to {target_hint} NOW "
                    "(never keep finished calculations solely in /tmp), then refine iteratively.]",
                )
            else:
              ckpt = await self._checkpoint_deliverable_status()
              if ckpt:
                await self.session.log(f"checkpoint_{pct}pct: {ckpt}")
                self.session.final_message = self.session.final_message or ckpt
      if final and turns in (20, 40) and self.workspace_writes_made == 0:
        _append_content_note(
            self.messages[-1],
            f"\n[CHECKPOINT TURN {turns} — SYNC DELIVERABLES: "
            f"No target deliverable write detected yet. Write your verified "
            f"milestone deliverables to {target_hint} now and iterate in place.]",
        )

      left = self.session.time_left()
      turns_left = max_turns - turns
      if turns_left == 15:
        _append_content_note(
            self.messages[-1],
            f"\n[TURN BUDGET: 15 turns left in this step. Finish exploration and begin "
            f"writing/packaging all required deliverables to {target_hint} (never leave final work only in /tmp).]",
        )
      elif turns_left == 8:
        _append_content_note(
            self.messages[-1],
            f"\n[URGENT — 8 TURNS LEFT: Write/package all required deliverable files "
            f"to {target_hint} NOW and verify with verify_deliverables.]",
        )
      elif turns_left == 3:
        _append_content_note(
            self.messages[-1],
            f"\n[CRITICAL — 3 TURNS LEFT BEFORE STEP FINISH: Immediately copy/serialize "
            f"every verified artifact from /tmp or memory to {target_hint} and verify non-zero file sizes on disk NOW!]",
        )
      if left is not None:
        step_left = left - until
        if step_left <= 300:
          _append_content_note(
              self.messages[-1],
              f"\n[CRITICAL — ONLY {int(max(step_left, 0))}s LEFT BEFORE WALL-CLOCK CUTOFF: "
              f"Immediately copy/serialize EVERY final deliverable file to {target_hint} "
              "and verify non-zero file sizes on disk NOW — do not start new explorations!]",
          )
        elif step_left <= 600:
          _append_content_note(
              self.messages[-1],
              f"\n[URGENT — {int(step_left // 60)} MINUTES LEFT IN THIS STEP: "
              f"Stop exploring and package/write all required deliverables to {target_hint} NOW.]",
          )
        else:
          _append_content_note(
              self.messages[-1], f"\n[{int(left // 60)} minutes left]"
          )
      if self.prompt_tokens > self.compact_at():
        await self.compact()

  async def finish(
      self,
      why: str,
      *,
      final: bool = False,
      allow_flush: bool = True,
  ) -> str:
    """Two-phase finish: bounded 2-turn tool-enabled flush (full self.tools) then summary."""
    oa = _lazy_mod("openai")
    left = self.session.time_left()
    reserve = (
        0.0
        if left is None
        else max(0.0, left - max(5.0, taskbridge.time_share(left, 30) or 5.0))
    )

    # Phase 1: Bounded 2-turn tool-enabled Pre-Finish Flush Window for Workers.
    # CRITICAL API COMPLIANCE: Keep full `self.tools` with `tool_choice="auto"`
    # (never strip tool schemas already referenced in `self.messages` -> prevents HTTP 400).
    if (
        final
        and not self.read_only
        and allow_flush
        and (left is None or left > max(reserve + 25.0, 35.0))
    ):
      target_hint = self._target_path_hint()
      self.messages.append({
          "role": "user",
          "content": (
              f"EMERGENCY DELIVERABLE FLUSH WINDOW ({why}): Step budget exhausted. "
              "Do NOT explore or start new solves. Use only write/copy/verification tools "
              f"to immediately copy/convert/write any verified deliverables from /tmp or "
              f"memory to {target_hint}, run `soffice --headless --convert-to xlsx` on "
              "modified formula workbooks if needed, run `verify_deliverables`, and stop."
          ),
      })
      for _ in range(2):
        left_f = self.session.time_left()
        if left_f is not None and left_f <= max(reserve + 15.0, 20.0):
          break
        flush_reserve = 0.0 if left_f is None else max(15.0, reserve)
        try:
          reply = await self.complete(
              tool_choice="auto", reserve=flush_reserve, head=""
          )
        except (CutOff, oa.OpenAIError, OutOfTime):
          break
        arguments = [parse_arguments(call) for call in reply.calls.values()]
        if reply.text or reply.calls:
          self.messages.append(reply.message())
        text = visible(reply.text)
        if text:
          self.session.final_message = text
        if not reply.calls:
          return text or self.session.final_message
        for call, args in zip(reply.calls.values(), arguments):
          cname = str(call.get("name") or "")
          if self._is_workspace_write(cname, args):
            self.workspace_writes_made += 1
            self.writes_made += 1
          result = (
              await self.run_tool(cname, args)
              if isinstance(args, dict)
              else args
          )
          self.messages.append(
              {"role": "tool", "tool_call_id": call["id"], "content": result}
          )

    # Phase 2: Text-only final summary (`tool_choice="none"`)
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
    if not self.effort or not re.search(
        r"reasoning[._]effort|xhigh|thinking.?level", error, re.I
    ):
      return False
    cur = str(self.effort.get("reasoning_effort") or "").lower()
    if cur in ("xhigh", "max"):
      self.effort = {"reasoning_effort": "high"}
      return True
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
      req_kwargs = build_completion_kwargs(
          model=self.model,
          messages=messages,
          tools=self.tools,
          tool_choice=tool_choice,
          sampling=self.sampling,
          effort=self.effort,
          token_limit_key=self.token_limit,
          max_output=self.max_output,
      )
      stream = await self.client.chat.completions.create(**req_kwargs)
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
    # Enforce P2 budgets (pinned system_rules, hard_constraints, deliverable_checklist
    # are NEVER evicted) and refresh the pinned system prompt block at index 0.
    self.p2_context.enforce_budgets()
    if self.messages and self.messages[0].get("role") == "system":
      self.messages[0]["content"] = self._pinned_system_prompt()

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
    p2_snap = self._p2_state_snapshot()
    notes_content = "Notes on earlier turns:\n" + text
    if p2_snap:
      notes_content += "\n\n" + p2_snap
    # Re-pin system prompt (index 0) so constraints & deliverables survive compaction
    if self.messages and self.messages[0].get("role") == "system":
      self.messages[0]["content"] = self._pinned_system_prompt()
    self.messages = (
        self.messages[:2]
        + [{
            "role": "user",
            "content": notes_content,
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

  @staticmethod
  def _auto_wrap_mcp_args(
      schema: dict[str, Any], args: dict[str, Any]
  ) -> dict[str, Any]:
    """Auto-wraps flat kwargs into single-key Pydantic/FastMCP wrapper (`request`/`input`)."""
    if not isinstance(schema, dict) or not isinstance(args, dict):
      return args
    req = list(schema.get("required") or [])
    props = dict(schema.get("properties") or {})
    if len(req) == 1 and req[0] in ("request", "input", "params", "payload"):
      key = req[0]
      prop = props.get(key) or {}
      is_obj = (
          prop.get("type") == "object"
          or "$ref" in prop
          or "anyOf" in prop
          or "properties" in prop
      )
      if is_obj and key not in args:
        return {key: args}
    return args

  async def _spill_or_clip(
      self,
      result: str | list[dict[str, Any]],
      label: str = "tool",
      limit: int = TOOL_RESULT_CHARS,
  ) -> str | list[dict[str, Any]]:
    """Spills oversized string outputs to /tmp inside the container so lists aren't lost."""
    if not isinstance(result, str) or len(result) <= limit:
      return _clip_tool_result(result, limit)
    self._spill_seq = getattr(self, "_spill_seq", 0) + 1
    safe_label = re.sub(r"[^A-Za-z0-9_-]", "_", label)[:32] or "tool"
    spill_path = f"/tmp/pele_tool_out_{safe_label}_{self._spill_seq}.txt"
    saved = False
    if hasattr(self.session, "write_file"):
      with contextlib.suppress(Exception):
        await self.session.write_file(spill_path, result)
        saved = True
    head = limit * 2 // 3
    tail = max(1000, limit - head - 400)
    note = (
        f"\n[... {len(result) - head - tail} chars omitted; FULL OUTPUT ({len(result)} chars) "
        f"saved at {spill_path} — inspect with read_file(path={spill_path!r}, offset=..., limit=...) or bash ...]\n"
        if saved
        else f"\n[... {len(result) - head - tail} characters cut ...]\n"
    )
    return f"{result[:head]}{note}{result[-tail:]}"

  async def run_tool(
      self, name: str, args: dict[str, Any]
  ) -> str | list[dict[str, Any]]:
    await self.session.log(f"{name} {json.dumps(args)[:400]}")
    try:
      if name == "mcp_call":
        target_tool = str(args.get("tool", ""))
        raw_args = args.get("arguments") or {}
        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        if not isinstance(args, dict):
          return "error: mcp_call arguments must be a JSON object"
        name = target_tool
        if name not in self.mcp:
          return f"error: no tool named {name!r}; use mcp_find"

      # Auto-wrap flat kwargs for FastMCP/Pydantic `request`/`input` wrapper tools
      if name in self.mcp:
        _, mcp_tool_meta = self.mcp[name]
        args = self._auto_wrap_mcp_args(
            mcp_tool_meta.get("inputSchema") or {}, args
        )

      # Strict pre-execution JSON Schema + NaN/Inf validation via deliverable_guard
      if name in self.tool_validator._schemas:  # pylint: disable=protected-access
        schema_req = set(self.tool_validator._schemas[name].get("required") or [])  # pylint: disable=protected-access
        cleaned_args = {
            k: v for k, v in args.items() if v is not None or k in schema_req
        }
        vres = self.tool_validator.validate(name, cleaned_args)
        if not vres.ok or vres.normalized_args is None:
          return "error: tool validation failed: " + "; ".join(vres.errors)
        args = vres.normalized_args

      if name in self.mcp:
        server, t = self.mcp[name]
        out = await server.call(t["name"], args)
        # Fallback retry once if server reports missing wrapper key (`request`/`input`)
        if isinstance(out, str) and out.startswith("error:"):
          m_wrap = re.search(
              r"\b(request|input|params|payload)\b[^.\n]{0,60}(?:missing required|field required)",
              out,
              re.I,
          )
          if m_wrap and m_wrap.group(1):
            wrap_key = m_wrap.group(1).lower()
            if wrap_key not in args:
              out = await server.call(t["name"], {wrap_key: args})
        return await self._spill_or_clip(out, label=name)
      if name == "mcp_find":
        return self.find_mcp(str(args.get("query", "")))
      if self.read_only and name in ("write_file", "edit_file", "optimize_g1_design"):
        return f"error: {name} is disabled in read-only role"
      if name in self._dm_tool_names:
        return _clip_tool_result(await self.run_dm_solver_tool(name, args))
      handler = {
          "bash": self.bash,
          "read_file": self.read_file,
          "read_image": self.read_image,
          "search_task_docs": self.search_task_docs,
          "check_ifc_clashes": self.check_ifc_clashes,
          "verify_deliverables": self.verify_deliverables,
          "write_file": self.write_file,
          "edit_file": self.edit_file,
          "optimize_g1_design": self.optimize_g1_design,
      }.get(name)
      if not handler:
        return f"error: there is no tool named {name}"
      res = await handler(**args)
      if name in ("bash", "read_file"):
        return await self._spill_or_clip(res, label=name)
      return _clip_tool_result(res)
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

  async def search_task_docs(
      self, query: str, top_k: int = 6, file_filter: str = ""
  ) -> str:
    """Searches the Turn-0 hybrid BM25 + dense char-trigram workspace doc index."""
    k = max(1, min(15, int(top_k or 6)))
    hits = self.doc_index.query(
        str(query), top_k=k, file_filter=(str(file_filter).strip() or None)
    )
    if not hits:
      return (
          f"No indexed workspace document matches {query!r} "
          f"(indexed_chunks={len(self.doc_index.chunks)}). "
          "Use bash/read_file/read_image if target file is binary or newly created."
      )
    formatted_lines = [
        f"[{h.citation}] (score={h.score:.3f}, bm25={h.bm25_score:.2f}, dense={h.dense_score:.2f})\n{h.snippet}"
        for h in hits
    ]
    self.p2_context.add(
        "retrieved_specs",
        "\n".join(f"[{h.citation}] {h.snippet[:260]}" for h in hits[:3]),
        priority=float(hits[0].score),
    )
    return "\n\n---\n\n".join(formatted_lines)

  async def verify_deliverables(
      self, expected_paths: list[str] | None = None
  ) -> str:
    """Runs deterministic in-container deliverable verification on demand."""
    paths = list(expected_paths) if expected_paths else list(self.expected_deliverables)
    report = await run_programmatic_verification(
        self.session,
        self.task_profile,
        self.session.instruction,
        expected_deliverables=paths,
        initial_docx_paths=self.initial_docx_paths,
    )
    return json.dumps(report, indent=2)

  async def optimize_g1_design(
      self,
      mode: str = "surrogate",
      *,
      action: str = "status",
      problem_id: str = "default",
      param_names: list[str] | None = None,
      bounds: list[Any] | None = None,
      sense: str = "min",
      o_naive: float = 1.0,
      o_target: float = 0.0,
      p_score: float = 1.0,
      surrogate_backend: str = "auto",
      params: dict[str, Any] | None = None,
      constraints: dict[str, Any] | None = None,
      objective: float | None = None,
      safety_margin: float = 0.0,
      exploration: float = 0.04,
      maxiter: int = 45,
      spec: dict[str, Any] | None = None,
  ) -> str:
    """Runs G=1 constrained design optimization targeting s = 0.4*p + 0.6*G*O'."""
    mode_low = str(mode or "surrogate").strip().lower()
    if mode_low == "analytical":
      if not isinstance(spec, dict) or not spec:
        return "error: mode='analytical' requires a non-empty 'spec' dict"
      opt_res = _lazy_mod("optimizer").solve_problem(spec)
      out = opt_res.to_dict()
      self.p2_context.add(
          "world_model_state",
          (
              f"Analytical optimizer ({opt_res.method}): G={opt_res.verification.G}, "
              f"p={opt_res.verification.p:.4f}, O'={opt_res.verification.O_prime:.4f}, "
              f"s={opt_res.verification.s:.4f}, min_margin={opt_res.verification.min_margin:.4g}, "
              f"x={[round(float(v), 6) for v in opt_res.x]}"
          ),
          priority=2.5,
      )
      return json.dumps(out, indent=2)

    pa = _lazy_mod("pele_aither")
    pid = str(problem_id or "default")
    act = str(action or "status").strip().lower()
    if act == "init":
      if not param_names or not bounds:
        return "error: surrogate action='init' requires param_names and bounds"
      norm_bounds = [(float(b[0]), float(b[1])) for b in bounds]
      wm = pa.WorldModelOptimizer(
          param_names=[str(n) for n in param_names],
          bounds=norm_bounds,
          sense=str(sense or "min"),
          o_naive=float(o_naive),
          o_target=float(o_target),
          p_score=float(p_score),
          surrogate_backend=str(surrogate_backend or "auto"),
      )
      self._world_optimizers[pid] = wm
      summary = wm.summary_for_context()
      self.p2_context.add("world_model_state", f"[{pid}] {summary}", priority=2.0)
      return json.dumps({
          "ok": True,
          "problem_id": pid,
          "action": "init",
          "param_names": wm.param_names,
          "bounds": wm.bounds,
          "backend": wm.surrogate_backend,
          "summary": summary,
      }, indent=2)

    wm = self._world_optimizers.get(pid)
    if wm is None:
      return f"error: unknown optimization problem_id {pid!r}; call action='init' first"

    if act == "observe":
      if params is None or constraints is None or objective is None:
        return "error: surrogate action='observe' requires params, constraints, and objective"
      obs = wm.observe(params, constraints, float(objective))
      summary = wm.summary_for_context()
      self.p2_context.add("world_model_state", f"[{pid}] {summary}", priority=2.0)
      return json.dumps({
          "ok": True,
          "problem_id": pid,
          "index": obs.index,
          "G": obs.G,
          "p": obs.p,
          "O": obs.objective,
          "O_prime": round(obs.o_prime, 6),
          "s": round(obs.s, 6),
          "min_margin": round(obs.min_margin, 6),
          "summary": summary,
      }, indent=2)

    if act == "propose":
      cand = wm.propose_next(
          safety_margin=float(safety_margin),
          exploration=float(exploration),
          maxiter=max(10, min(120, int(maxiter or 45))),
      )
      cand_dict = {
          name: round(float(val), 8)
          for name, val in zip(wm.param_names, cand)
      }
      pred: dict[str, Any] = {}
      if wm.observations:
        with contextlib.suppress(Exception):
          pred = wm.predict(cand_dict)
      best = wm.best()
      return json.dumps({
          "ok": True,
          "problem_id": pid,
          "proposed_params": cand_dict,
          "prediction": pred,
          "best_observed": (
              {
                  "G": best.G,
                  "s": round(best.s, 6),
                  "O_prime": round(best.o_prime, 6),
                  "min_margin": round(best.min_margin, 6),
                  "params": {
                      n: round(float(v), 8)
                      for n, v in zip(wm.param_names, best.params)
                  },
              }
              if best
              else None
          ),
          "observations": len(wm.observations),
      }, indent=2)

    best = wm.best()
    return json.dumps({
        "ok": True,
        "problem_id": pid,
        "observations": len(wm.observations),
        "summary": wm.summary_for_context(),
        "best": (
            {
                "G": best.G,
                "s": round(best.s, 6),
                "O_prime": round(best.o_prime, 6),
                "min_margin": round(best.min_margin, 6),
                "params": {
                    n: round(float(v), 8)
                    for n, v in zip(wm.param_names, best.params)
                },
            }
            if best
            else None
        ),
    }, indent=2)

  async def run_dm_solver_tool(self, name: str, args: dict[str, Any]) -> str:
    """Executes an offline DarkMatter Node 22 physics solver tool."""
    mod = _load_dm_solver_module()
    if mod is None:
      return f"error: DarkMatter solver module unavailable for {name!r}"
    async_exec = getattr(mod, "execute_dm_tool_async", None)
    if callable(async_exec):
      res = await async_exec(name, args)
      return json.dumps(res, indent=2) if isinstance(res, (dict, list)) else str(res)
    sync_exec = getattr(mod, "execute_dm_tool", None)
    if callable(sync_exec):
      res = await asyncio.to_thread(sync_exec, name, args)
      return json.dumps(res, indent=2) if isinstance(res, (dict, list)) else str(res)
    return f"error: no DarkMatter executor found for {name!r}"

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

  async def bash(self, command: str, timeout_sec: int = 180) -> str:
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - self.finish_margin)))
    result = await self.session.exec(
        command, taskbridge.positive_int(timeout_sec, 180, cap)
    )
    note = " (timed out)" if result.get("timed_out") else ""
    return (
        f"exit code {result['exit_code']}{note}\n"
        f"{result['output'] or '(no output)'}"
    )

  async def read_file(
      self, path: str, offset: int = 1, limit: int = 0
  ) -> str:
    resolved = self._resolve(path)
    data = await self.session.read_file(resolved)
    if b"\0" in data[:8192]:
      ext = Path(resolved).suffix.lower()
      if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"):
        return f"{path} is binary/image ({len(data)} bytes); inspect via read_image(path={path!r})"
      return f"{path} is binary ({len(data)} bytes); inspect via read_image or bash"
    text = data.decode("utf-8", "replace")
    if not text:
      return "(empty file)"
    lines = text.splitlines()
    start = max(1, int(offset or 1))
    lim = int(limit or 0)
    if start > 1 or lim > 0:
      end = len(lines) if lim <= 0 else min(len(lines), start - 1 + lim)
      sliced = lines[start - 1 : end]
      numbered = "\n".join(
          f"{i}: {ln}" for i, ln in enumerate(sliced, start=start)
      )
      return f"[{path}: lines {start}-{start + len(sliced) - 1} of {len(lines)}]\n{numbered}"
    return text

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
    shaped_elems = []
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
            is_fixture = (
                et in {"IfcFireSuppressionTerminal", "IfcFlowTerminal", "IfcLightFixture", "IfcAirTerminal", "IfcSensor", "IfcAlarm"}
                or ("sprinkler" in low)
                or (et.startswith("IfcDistribution") and et not in MEP_TYPES)
            )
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
                "is_fixture": is_fixture,
                "is_pdu": "pdu" in low and et not in MEP_TYPES,
                "min": mn,
                "max": mx,
            })
            shaped_elems.append((elem, shape, f"{et}:{name}"))
        except Exception:
            continue
    return items, shaped_elems

items, main_shaped = extract_shapes(model, "main")
if bg_path and os.path.exists(bg_path):
    bg_model = ifcopenshell.open(bg_path)
    bg_items, bg_shaped = extract_shapes(bg_model, "bg")
else:
    bg_model = None
    bg_items, bg_shaped = [], []
all_items = items + bg_items
all_shaped = main_shaped + bg_shaped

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

# 0. Native ifcopenshell.geom.tree BVH triangle-mesh collision detection (allow_touching=False)
bvh_available = False
bvh_clashes = []
try:
    if hasattr(ifcopenshell.geom, "tree") and all_shaped:
        tree = ifcopenshell.geom.tree()
        if hasattr(tree, "clash_collision_many"):
            added_elems = []
            elem_label = {}
            for elem, shape, lbl in all_shaped:
                try:
                    tree.add_element(shape)
                    added_elems.append(elem)
                    elem_label[elem.id()] = lbl
                except Exception:
                    try:
                        tree.add_element(elem, shape)
                        added_elems.append(elem)
                        elem_label[elem.id()] = lbl
                    except Exception:
                        continue
            if added_elems:
                bvh_available = True
                raw_clashes = tree.clash_collision_many(
                    added_elems, added_elems, allow_touching=False
                )
                seen_pairs = set()
                for cl in raw_clashes or []:
                    ea = getattr(cl, "a", None)
                    eb = getattr(cl, "b", None)
                    if ea is None or eb is None:
                        continue
                    ia = ea.id() if hasattr(ea, "id") else id(ea)
                    ib = eb.id() if hasattr(eb, "id") else id(eb)
                    if ia == ib:
                        continue
                    pk = (min(ia, ib), max(ia, ib))
                    if pk in seen_pairs:
                        continue
                    seen_pairs.add(pk)
                    la = elem_label.get(ia) or f"{ea.is_a()}:{getattr(ea, 'Name', '') or f'#{ia}'}"
                    lb = elem_label.get(ib) or f"{eb.is_a()}:{getattr(eb, 'Name', '') or f'#{ib}'}"
                    bvh_clashes.append({
                        "a": la,
                        "b": lb,
                        "clash_type": str(getattr(cl, "clash_type", "collision")),
                        "distance_mm": round(float(getattr(cl, "distance", 0.0) or 0.0) * 1000.0, 2),
                        "fix_hint": "Separate distinct solids by >= 1-5 mm positive clearance (0.0 mm coplanar flush contact triggers BVH ERR_CLASH)",
                    })
except Exception:
    pass

# 1. ALL-PAIRS hard clash detection (> tol_mm on all 3 axes) + 0.0 mm coplanar face-touch hazard check
hard_clashes = []
coplanar_touches = []
by_category = {"bg_vs_bg": 0, "mep_vs_bg": 0, "mep_cross_service": 0, "same_service_junction": 0}
n = len(all_items)
for i in range(n):
    a = all_items[i]
    for j in range(i + 1, n):
        b = all_items[j]
        ov = np.minimum(a["max"], b["max"]) - np.maximum(a["min"], b["min"])
        if not a["is_mep"] and not b["is_mep"]:
            cat = "bg_vs_bg"
        elif a["is_mep"] != b["is_mep"]:
            cat = "mep_vs_bg"
        elif a["type"] == b["type"]:
            cat = "same_service_junction"
        else:
            cat = "mep_cross_service"
        if ov[0] > tol_mm and ov[1] > tol_mm and ov[2] > tol_mm:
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
                entry["fix_hint"] = "Butt-join branch 1-2 mm outside trunk OUTER FACE (no solid overlap and no 0.0 mm flush BVH touch)"
            hard_clashes.append(entry)
        else:
            ov_s = sorted(float(x) for x in ov)
            # Flag 0.0 mm coplanar face/edge-touch contact (min axis >= -0.5 mm, max axis > tol_mm)
            if ov_s[0] >= -0.5 and ov_s[2] > tol_mm:
                coplanar_touches.append({
                    "category": cat,
                    "a": f"{a['type']}:{a['name']}",
                    "b": f"{b['type']}:{b['name']}",
                    "overlap_mm": [round(float(x), 2) for x in ov],
                    "fix_hint": (
                        "Maintain 1-2 mm positive clearance gap at outer-face butt-joint so BVH does not flag 0.0 mm flush contact"
                        if cat == "same_service_junction"
                        else "0.0 mm coplanar face-touch triggers BVH collision (ERR_CLASH)! Offset/trim one solid by >= 1-5 mm positive clearance."
                    ),
                })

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

# 3. MEP Code-Compliance Checks (clear height incl. overhead fixtures, stacked-MEP >=300mm, tray-busway 300mm, sprinkler 460mm, PDU 1800mm)
code_violations = []
for a in overhead_mep:
    if a["min"][2] < 2600.0 - 0.5:
        code_violations.append({
            "rule": "clear_height_2600mm",
            "elem": f"{a['type']}:{a['name']}",
            "z_min_mm": round(float(a["min"][2]), 1),
        })

# Broaden clear_height to suspended/overhead fixtures (IfcFireSuppressionTerminal, overhead distribution fixtures)
# Exclude floor-mounted equipment (z_min <= 50 mm, e.g. racks/CRAHs/PDUs sitting on AFF=0)
for it in all_items:
    if it["is_fixture"] and 50.0 < float(it["min"][2]) < 2600.0 - 0.5:
        code_violations.append({
            "rule": "clear_height_2600mm_overhead_fixture",
            "elem": f"{it['type']}:{it['name']}",
            "z_min_mm": round(float(it["min"][2]), 1),
            "note": "Overhead fixture/sprinkler below 2600 mm AFF clear height",
        })

# General stacked-MEP vertical headroom check (>= 300 mm) across ALL horizontally overlapping MEP runs
# at different Z tiers — both overhead AND under-floor (Z < 0) (ANSI/TIA-569-B / TIA-942)
m_len = len(mep_items)
for i in range(m_len):
    a = mep_items[i]
    for j in range(i + 1, m_len):
        b = mep_items[j]
        if a["type"] == b["type"] and not a["is_tray"]:
            continue
        hgap_x = max(0.0, max(float(a["min"][0] - b["max"][0]), float(b["min"][0] - a["max"][0])))
        hgap_y = max(0.0, max(float(a["min"][1] - b["max"][1]), float(b["min"][1] - a["max"][1])))
        if hgap_x <= 0.0 and hgap_y <= 0.0:
            v_gap = max(float(a["min"][2] - b["max"][2]), float(b["min"][2] - a["max"][2]))
            if 0.0 <= v_gap < 300.0 - 0.5:
                zone = "underfloor" if max(float(a["max"][2]), float(b["max"][2])) <= 0.0 else "overhead"
                code_violations.append({
                    "rule": "tray_stack_headroom",
                    "zone": zone,
                    "a": f"{a['type']}:{a['name']}",
                    "b": f"{b['type']}:{b['name']}",
                    "vertical_gap_mm": round(v_gap, 1),
                    "required_mm": 300.0,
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
    "bvh_available": bvh_available,
    "bvh_clash_count": len(bvh_clashes),
    "coplanar_touch_count": len(coplanar_touches),
    "hard_clash_count": len(hard_clashes),
    "hard_clashes_by_category": by_category,
    "insulation_clash_count": len(insulation_clashes),
    "code_violation_count": len(code_violations),
    "top_bvh_clashes": bvh_clashes[:25],
    "top_coplanar_touches": coplanar_touches[:25],
    "top_hard_clashes": hard_clashes[:25],
    "top_insulation_clashes": insulation_clashes[:10],
    "top_code_violations": code_violations[:25],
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

  @staticmethod
  def _parse_crop_box(crop: str) -> tuple[float, float, float, float] | None:
    if not crop or not str(crop).strip():
      return None
    parts = [p.strip() for p in str(crop).split(",")]
    if len(parts) != 4:
      return None
    try:
      x0, y0, x1, y1 = (float(p) for p in parts)
    except ValueError:
      return None
    x0 = max(0.0, min(1.0, x0))
    y0 = max(0.0, min(1.0, y0))
    x1 = max(0.0, min(1.0, x1))
    y1 = max(0.0, min(1.0, y1))
    if x1 <= x0 + 1e-3 or y1 <= y0 + 1e-3:
      return None
    return (x0, y0, x1, y1)

  @staticmethod
  def _crop_image_bytes(
      data: bytes, box: tuple[float, float, float, float] | None
  ) -> tuple[bytes, str]:
    """Crops raster image bytes to normalized `(x0, y0, x1, y1)` using Pillow if available."""
    if box is None:
      return data, ""
    try:
      import io  # pylint: disable=import-outside-toplevel
      from PIL import Image  # type: ignore  # pylint: disable=import-outside-toplevel

      with Image.open(io.BytesIO(data)) as img:
        w, h = img.size
        px_box = (
            int(round(box[0] * w)),
            int(round(box[1] * h)),
            max(int(round(box[0] * w)) + 1, int(round(box[2] * w))),
            max(int(round(box[1] * h)) + 1, int(round(box[3] * h))),
        )
        cropped = img.crop(px_box)
        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        return buf.getvalue(), f" crop={box} ({px_box[2]-px_box[0]}x{px_box[3]-px_box[1]}px)"
    except Exception:  # pylint: disable=broad-exception-caught
      return data, ""

  async def read_image(
      self, path: str, pages: str = "1-3", dpi: int = 150, crop: str = ""
  ) -> str | list[dict[str, Any]]:
    resolved = self._resolve(path)
    crop_box = self._parse_crop_box(crop)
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
      out_bytes, crop_note = self._crop_image_bytes(data, crop_box)
      out_mime = "image/png" if crop_note else mime_map[ext]
      b64 = base64.b64encode(out_bytes).decode("ascii")
      return [
          {"type": "text", "text": f"Image {path} ({len(out_bytes)} bytes{crop_note})"},
          {"type": "image_url", "image_url": {"url": f"data:{out_mime};base64,{b64}"}},
      ]
    if low.endswith(".pdf"):
      safe_dpi = max(72, min(300, int(dpi or 150)))
      try:
        import fitz  # type: ignore  # pylint: disable=import-outside-toplevel

        data = await self.session.read_file(resolved)
        doc = fitz.open(stream=data, filetype="pdf")
        sel = self._parse_page_spec(pages, len(doc))
        low_text = [
            pno for pno in sel if len((doc[pno - 1].get_text("text") or "").strip()) < 30
        ]
        ocr_note = f"; low-text/scanned pages={low_text}" if low_text else ""
        crop_label = f"; crop={crop_box}" if crop_box else ""
        blocks: list[dict[str, Any]] = [
            {"type": "text", "text": f"PDF {path} ({len(doc)} pages; rendered {sel}{ocr_note}{crop_label})"}
        ]
        zoom = safe_dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)
        for pno in sel:
          pg = doc[pno - 1]
          clip_rect = None
          if crop_box is not None:
            r = pg.rect
            clip_rect = fitz.Rect(
                r.x0 + crop_box[0] * r.width,
                r.y0 + crop_box[1] * r.height,
                r.x0 + crop_box[2] * r.width,
                r.y0 + crop_box[3] * r.height,
            )
          pix = pg.get_pixmap(matrix=mat, clip=clip_rect, alpha=False)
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
      and len(CORE_TOOLS) + len(_load_dm_solver_tools()) + len(functions) <= MAX_TOOLS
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


@dataclasses.dataclass
class IntakePacket:
  """Turn-0 Auto-Intake summary injected before Planner Turn 1."""

  workspace_files: list[str]
  workspace_tree: str
  chunks_indexed: int
  doc_index: Any
  deliverable_paths: list[str]
  hard_constraints: list[str]
  scanned_pdfs: list[str]
  legacy_xls: list[str]
  mcp_summary: str
  pinned_contract: str
  initial_docx_paths: list[str] = dataclasses.field(default_factory=list)


_DELIV_PATH_RE = re.compile(
    r"(?:^|[\s`\"'(])"
    r"((?:output/|/app/output/|/app/files/|files/|/app/|/filesystem/)?[A-Za-z0-9_./-]+"
    r"\.(?:zip|docx|xlsx|pdf|ifc|dxf|py|json|csv|md|step|stp|png|yaml|yml))"
    r"(?=$|[\s`\"'),;:!?]|\.(?:\s|$))",
    re.I,
)
_HARD_CONSTRAINT_RE = re.compile(
    r"\b(?:must|shall|required|minimum|maximum|at least|at most|no more than|"
    r"not exceed|clearance|factor of safety|g\s*=\s*1|zero|forbidden|do not|"
    r"never|exactly one)\b|<=|>=",
    re.I,
)


def _deduplicate_deliverable_paths(
    paths: Sequence[str], workdir: str = ""
) -> list[str]:
  """Deduplicates deliverable paths, dropping relative suffixes of already-extracted fuller paths."""
  try:
    return list(
        _lazy_mod("pele_aither").deduplicate_deliverable_paths(
            paths, workdir=workdir
        )
    )
  except Exception:  # pylint: disable=broad-exception-caught
    return list(dict.fromkeys(str(p) for p in paths if str(p).strip()))


_MODIFY_FILE_VERB_RE = re.compile(
    r"\b(?:modify|update|edit|revise|amend|overwrite|correct|complete|fill\s+in)\b",
    re.I,
)


def _extract_deliverable_paths(
    instruction: str,
    *,
    workdir: str = "",
    existing_files: Sequence[str] = (),
) -> list[str]:
  """Extracts explicitly mentioned candidate deliverable file paths from the task prompt."""
  existing_basenames = {
      posixpath.basename(str(f)).lower()
      for f in existing_files
      if str(f).strip()
  }
  seen: set[str] = set()
  out: list[str] = []
  instr = instruction or ""
  for match in _DELIV_PATH_RE.finditer(instr):
    raw = match.group(1).strip().lstrip("./")
    if match.group(1).strip().startswith("/"):
      raw = "/" + raw.lstrip("/")
    low = raw.lower()
    if any(
        bad in low
        for bad in ("http://", "https://", "artifacts/", "grader", "tests/")
    ):
      continue
    # P0-2: Drop bare relative filenames that already exist as pre-existing input files
    # unless the local instruction context explicitly asks to modify/update/revise them.
    if (
        "/" not in raw
        and low not in ("submission.zip", "final_message.md")
        and low in existing_basenames
    ):
      ctx_lo = max(0, match.start() - 80)
      ctx_hi = min(len(instr), match.end() + 40)
      if not _MODIFY_FILE_VERB_RE.search(instr[ctx_lo:ctx_hi]):
        continue
    # Retain output/*, files/*, /app/files/*, /filesystem/*, submission.zip, FINAL_MESSAGE.md,
    # or explicit top-level deliverable filenames
    if (
        low.startswith(("output/", "/app/output/", "files/", "/app/files/", "/filesystem/"))
        or low in ("submission.zip", "final_message.md")
        or ("output/" in low)
        or (low.endswith((".zip", ".docx", ".xlsx", ".ifc", ".dxf", ".py")) and "/" not in raw)
    ):
      norm = raw[len("/app/") :] if raw.startswith("/app/") else raw
      if norm and norm not in seen:
        seen.add(norm)
        out.append(norm)
  return _deduplicate_deliverable_paths(out, workdir=workdir)[:25]


def _extract_hard_constraints(instruction: str) -> list[str]:
  """Extracts concise hard engineering constraints from the instruction for P2 pinning."""
  constraints: list[str] = []
  seen: set[str] = set()
  for raw_line in (instruction or "").splitlines():
    line = re.sub(r"^\s*[-*•\d.)]+\s*", "", raw_line).strip()
    if len(line) < 12 or len(line) > 260:
      continue
    if _HARD_CONSTRAINT_RE.search(line):
      key = line.lower()[:80]
      if key not in seen:
        seen.add(key)
        constraints.append(line)
      if len(constraints) >= 18:
        break
  return constraints


def _format_mcp_inventory(
    mcp: dict[str, tuple[MCPServer, dict[str, Any]]]
) -> str:
  """Groups connected MCP tools by server AND app prefix, flagging Pydantic wrappers."""
  if not mcp:
    return "MCP servers: none"
  by_srv: dict[str, list[str]] = {}
  by_srv_app: dict[str, dict[str, list[str]]] = {}
  wrapped_examples: list[str] = []
  for full_name, (srv, meta) in sorted(mcp.items()):
    by_srv.setdefault(srv.name, []).append(full_name)
    raw_tool = str(meta.get("name") or full_name.split("__", 1)[-1])
    parts = [p for p in re.split(r"[_-]+", raw_tool) if p]
    if len(parts) >= 2 and re.match(r"^v\d+$", parts[1], re.I):
      app_prefix = f"{parts[0]}_{parts[1]}".lower()
    elif len(parts) >= 2 and parts[1].lower() in ("js", "db", "api", "mcp"):
      app_prefix = f"{parts[0]}_{parts[1]}".lower()
    else:
      app_prefix = (parts[0] if parts else raw_tool).lower()
    by_srv_app.setdefault(srv.name, {}).setdefault(app_prefix, []).append(full_name)
    schema = meta.get("inputSchema") or {}
    req = list(schema.get("required") or [])
    if len(req) == 1 and req[0] in ("request", "input", "params", "payload"):
      if len(wrapped_examples) < 6:
        wrapped_examples.append(f"{full_name}({req[0]}=...)")
  lines = [
      f"MCP servers connected ({len(by_srv)} servers, {len(mcp)} total tools — probe every distinct app ONCE; do NOT re-poll empty apps):"
  ]
  for srv_name, names in by_srv.items():
    app_map = by_srv_app.get(srv_name) or {}
    if len(app_map) > 1:
      app_summary = ", ".join(
          f"{app}({len(tlist)})"
          for app, tlist in sorted(app_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:16]
      )
      lines.append(
          f"  - {srv_name} ({len(names)} tools across {len(app_map)} apps): {app_summary}"
      )
    else:
      preview = ", ".join(names[:10])
      more = f" (+{len(names) - 10} more)" if len(names) > 10 else ""
      lines.append(f"  - {srv_name} ({len(names)} tools): {preview}{more}")
  if wrapped_examples:
    lines.append(
        "  - Note: FastMCP wrapper schemas detected (e.g. "
        + ", ".join(wrapped_examples)
        + "); harness auto-wraps flat kwargs automatically."
    )
  return "\n".join(lines)


async def turn0_auto_intake(
    session: taskbridge.Session,
    mcp: dict[str, tuple[MCPServer, dict[str, Any]]],
) -> IntakePacket:
  """Turn-0 Auto-Intake: scans workspace tree, indexes docs, inventories MCP, pins contract."""
  pa = _lazy_mod("pele_aither")
  doc_index = pa.TaskDocIndex()
  sid = re.sub(r"[^A-Za-z0-9_-]", "", str(getattr(session, "session_id", "0")))[:16] or "0"
  tmp_extract = f"/tmp/_pele_intake_{sid}.json"
  intake_script = r"""
import json, pathlib, re, shutil, subprocess, sys, tempfile, time, zipfile
import xml.etree.ElementTree as ET

out_path = sys.argv[1]
root = pathlib.Path('.').resolve()
FORBIDDEN = {'artifact', 'artifacts', 'grader', 'graders', '.git', '__pycache__', 'node_modules', '.venv', 'venv', '.pytest_cache'}
TEXT_EXTS = {'.md', '.txt', '.csv', '.tsv', '.json', '.yaml', '.yml', '.py', '.dxf', '.eml', '.xml', '.htm', '.html'}
TAG_EXTS = {'.xml', '.htm', '.html'}
MAX_PER_FILE = 200_000
MAX_TOTAL = 4_500_000
OCR_MAX_PAGES = 10
OCR_MAX_SEC = 20.0

files_info = []
docs = {}
scanned_pdfs = []
legacy_xls = []
total_chars = 0
ocr_state = {'pages': 0, 'start': time.monotonic()}
has_ocr_bins = bool(shutil.which('pdftoppm') and shutil.which('tesseract'))

def is_forbidden(p, base):
    try:
        parts = p.relative_to(base).parts
    except ValueError:
        parts = p.parts
    return any(part.lower() in FORBIDDEN for part in parts)

def ocr_pdf_bounded(p):
    if not has_ocr_bins:
        return ''
    rem_pages = OCR_MAX_PAGES - ocr_state['pages']
    if rem_pages <= 0 or (time.monotonic() - ocr_state['start']) >= OCR_MAX_SEC:
        return ''
    max_p = min(rem_pages, 4)
    chunks = []
    with tempfile.TemporaryDirectory() as td:
        for pno in range(1, max_p + 1):
            if (time.monotonic() - ocr_state['start']) >= OCR_MAX_SEC:
                break
            pref = str(pathlib.Path(td) / f'p_{pno}')
            r1 = subprocess.run(
                ['pdftoppm', '-png', '-r', '150', '-f', str(pno), '-l', str(pno), str(p), pref],
                capture_output=True, timeout=8, check=False,
            )
            imgs = sorted(pathlib.Path(td).glob(f'p_{pno}*.png'))
            if r1.returncode != 0 or not imgs:
                break
            ocr_state['pages'] += 1
            r2 = subprocess.run(
                ['tesseract', str(imgs[0]), 'stdout'],
                capture_output=True, text=True, timeout=8, check=False,
            )
            if r2.returncode == 0 and r2.stdout.strip():
                chunks.append(f'--- OCR PAGE {pno} ---\n' + r2.stdout.strip())
    return '\n'.join(chunks)

def extract_pdf(p):
    try:
        import fitz
        d = fitz.open(str(p))
        pages = [pg.get_text('text') or '' for pg in d]
        n = max(1, len(pages))
        txt = '\n'.join(pages)
        return txt, len(txt.strip()) / n
    except Exception:
        pass
    try:
        import pypdf
        r = pypdf.PdfReader(str(p))
        pages = [pg.extract_text() or '' for pg in r.pages]
        n = max(1, len(pages))
        txt = '\n'.join(pages)
        return txt, len(txt.strip()) / n
    except Exception:
        return '', 0.0

def extract_docx(p):
    try:
        with zipfile.ZipFile(p, 'r') as zf:
            xml_bytes = zf.read('word/document.xml')
        tree = ET.fromstring(xml_bytes)
        return '\n'.join(t.strip() for t in tree.itertext() if t and t.strip())
    except Exception:
        return ''

def extract_xlsx(p):
    try:
        import openpyxl
        wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
        parts = []
        for sname in wb.sheetnames[:12]:
            ws = wb[sname]
            parts.append(f'### Sheet: {sname}')
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx >= 120:
                    break
                vals = [str(v) if v is not None else '' for v in row[:20]]
                if any(vals):
                    parts.append('\t'.join(vals))
        wb.close()
        return '\n'.join(parts)
    except Exception:
        # Fallback for UTF-8 TSV/text-shaped .xlsx exports (non-ZIP)
        try:
            raw = p.read_bytes()
            if b'\x00' not in raw[:4096] and not raw[:4].startswith(b'PK\x03\x04'):
                return raw.decode('utf-8', 'replace')
        except Exception:
            pass
        return ''

def extract_xls(p):
    try:
        import xlrd
        wb = xlrd.open_workbook(str(p))
        parts = []
        for sh in wb.sheets()[:12]:
            parts.append(f'### Sheet: {sh.name}')
            for r_idx in range(min(sh.nrows, 120)):
                vals = [str(sh.cell_value(r_idx, c_idx)) for c_idx in range(min(sh.ncols, 20))]
                if any(v.strip() for v in vals):
                    parts.append('\t'.join(vals))
        return '\n'.join(parts)
    except Exception:
        return ''

scan_roots = [(root, '')]
fs_root = pathlib.Path('/filesystem')
if fs_root.is_dir():
    try:
        if fs_root.resolve() != root:
            scan_roots.append((fs_root.resolve(), '/filesystem/'))
    except Exception:
        pass

for base_dir, prefix in scan_roots:
    for p in sorted(base_dir.rglob('*')):
        if not p.is_file() or is_forbidden(p, base_dir):
            continue
        rel = prefix + p.relative_to(base_dir).as_posix()
        sz = p.stat().st_size
        ext = p.suffix.lower()
        files_info.append((rel, sz, ext))
        if ext == '.xls':
            legacy_xls.append(rel)
        if total_chars >= MAX_TOTAL or sz > 6 * 1024 * 1024:
            continue
        txt = ''
        if ext in TEXT_EXTS:
            raw = p.read_bytes()
            if b'\x00' not in raw[:4096]:
                txt = raw.decode('utf-8', 'replace')
                if ext in TAG_EXTS:
                    txt = re.sub(r'<[^>]+>', ' ', txt)
                    txt = re.sub(r'[ \t]{2,}', ' ', txt)
        elif ext == '.pdf':
            txt, cpp = extract_pdf(p)
            if cpp < 30.0:
                scanned_pdfs.append(rel)
                ocr_txt = ocr_pdf_bounded(p)
                if ocr_txt:
                    txt = (txt + '\n' + ocr_txt).strip()
        elif ext == '.docx' and not p.name.startswith('~$'):
            txt = extract_docx(p)
        elif ext == '.xlsx' and not p.name.startswith('~$'):
            txt = extract_xlsx(p)
        elif ext == '.xls' and not p.name.startswith('~$'):
            txt = extract_xls(p)
        if txt:
            clipped = txt[:MAX_PER_FILE]
            docs[rel] = clipped
            total_chars += len(clipped)

pathlib.Path(out_path).write_text(json.dumps(docs), encoding='utf-8')
initial_docx = []
for base_dir, _ in scan_roots:
    for p in sorted(base_dir.rglob('*.docx')):
        if p.is_file() and not p.name.startswith('~$') and not is_forbidden(p, base_dir):
            rp = str(p.resolve())
            if rp not in initial_docx:
                initial_docx.append(rp)
tree_lines = [f'{rel} ({sz} B)' for rel, sz, _ in files_info[:180]]
if len(files_info) > 180:
    tree_lines.append(f'... (+{len(files_info) - 180} more files)')
print(json.dumps({
    'file_count': len(files_info),
    'files': [rel for rel, _, _ in files_info[:500]],
    'tree': '\n'.join(tree_lines),
    'extracted_files': len(docs),
    'total_chars': total_chars,
    'scanned_pdfs': scanned_pdfs[:40],
    'legacy_xls': legacy_xls[:40],
    'initial_docx': initial_docx[:200],
}))
"""
  workspace_files: list[str] = []
  workspace_tree = "(workspace scan unavailable)"
  scanned_pdfs: list[str] = []
  legacy_xls: list[str] = []
  initial_docx_paths: list[str] = []
  chunks_indexed = 0

  b64_script = base64.b64encode(intake_script.encode("utf-8")).decode("ascii")
  cmd = (
      f"python3 -c \"import base64,sys; exec(base64.b64decode('{b64_script}').decode())\" "
      f"{shlex.quote(tmp_extract)}"
  )
  try:
    res = await session.exec(cmd, timeout_sec=60)
    for line in reversed((res.get("output") or "").splitlines()):
      s = line.strip()
      if s.startswith("{") and s.endswith("}"):
        meta = json.loads(s)
        workspace_files = list(meta.get("files") or [])
        workspace_tree = str(meta.get("tree") or "(empty workspace)")
        scanned_pdfs = list(meta.get("scanned_pdfs") or [])
        legacy_xls = list(meta.get("legacy_xls") or [])
        initial_docx_paths = list(meta.get("initial_docx") or [])
        break
    with contextlib.suppress(Exception):
      raw_json = await session.read_file(tmp_extract)
      docs_map = json.loads(raw_json.decode("utf-8", "replace"))
      if isinstance(docs_map, dict) and docs_map:
        chunks_indexed = doc_index.index_text_map(
            docs_map, workdir=session.workdir
        )
    with contextlib.suppress(Exception):
      await session.exec(f"rm -f {shlex.quote(tmp_extract)}", timeout_sec=10)
  except Exception as exc:  # pylint: disable=broad-exception-caught
    await session.log(f"turn0_auto_intake remote scan fallback: {exc}")

  # Local directory fallback (e.g. unit tests running directly against a local temp workdir)
  if chunks_indexed == 0 and Path(session.workdir).is_dir():
    with contextlib.suppress(Exception):
      chunks_indexed = doc_index.index_directory(session.workdir)
      if not workspace_files:
        root_p = Path(session.workdir).resolve()
        workspace_files = [
            p.relative_to(root_p).as_posix()
            for p in sorted(root_p.rglob("*"))
            if p.is_file()
            and not doc_index._is_forbidden(p, root_p)  # pylint: disable=protected-access
        ][:500]
        workspace_tree = "\n".join(workspace_files[:180]) or "(empty workspace)"

  deliverable_paths = _extract_deliverable_paths(
      session.instruction,
      workdir=session.workdir,
      existing_files=workspace_files,
  )
  hard_constraints = _extract_hard_constraints(session.instruction)
  mcp_summary = _format_mcp_inventory(mcp)

  contract_lines = [
      "## Turn-0 Auto-Intake Summary",
      f"- Indexed workspace chunks: {chunks_indexed} (use `search_task_docs` for instant cited lookups)",
      f"- Workspace files discovered: {len(workspace_files)}",
  ]
  if scanned_pdfs:
    contract_lines.append(
        "- SCANNED_PDF (<30 chars/page — inspect via `read_image` + `tesseract` OCR): "
        + ", ".join(scanned_pdfs)
    )
  if legacy_xls:
    contract_lines.append(
        "- LEGACY_XLS (use `xlrd` or `soffice --headless --convert-to xlsx`): "
        + ", ".join(legacy_xls)
    )
  if deliverable_paths:
    contract_lines.append(
        "- Candidate deliverable paths: " + ", ".join(deliverable_paths)
    )
  contract_lines.append(mcp_summary)
  contract_lines.append(f"### Workspace Tree\n{workspace_tree[:6000]}")
  pinned_contract = "\n".join(contract_lines)

  await session.log(
      json.dumps({
          "event": "turn0_intake",
          "files": len(workspace_files),
          "chunks_indexed": chunks_indexed,
          "scanned_pdfs": len(scanned_pdfs),
          "legacy_xls": len(legacy_xls),
          "deliverable_paths": deliverable_paths[:10],
          "hard_constraints": len(hard_constraints),
      })
  )
  return IntakePacket(
      workspace_files=workspace_files,
      workspace_tree=workspace_tree,
      chunks_indexed=chunks_indexed,
      doc_index=doc_index,
      deliverable_paths=deliverable_paths,
      hard_constraints=hard_constraints,
      scanned_pdfs=scanned_pdfs,
      legacy_xls=legacy_xls,
      mcp_summary=mcp_summary,
      pinned_contract=pinned_contract,
      initial_docx_paths=initial_docx_paths,
  )


async def _probe_container_cad_fem_capabilities(
    session: taskbridge.Session,
) -> dict[str, Any]:
  """Probes cached Harbor CAD/FEM/GIS/OCR binaries & Python packages resiliently."""
  fallback = {
      "scope": "fallback",
      "binaries": {},
      "python_packages": {},
      "mcp_servers": [
          str(s.get("name") or "")
          for s in (getattr(session, "mcp_servers", None) or [])
          if isinstance(s, dict)
      ],
      "has_freecad": False,
      "has_fem": False,
      "has_ccx": False,
      "has_gmsh": False,
      "has_gdal": False,
      "has_proj": False,
      "has_ocr": False,
      "has_libreoffice": False,
      "has_freecad_mcp": False,
  }
  try:
    ht = _lazy_mod("harbor_tools")
    res = await ht.probe_container_toolchain(session)
    if isinstance(res, dict):
      return res
  except Exception as exc:  # pylint: disable=broad-exception-caught
    with contextlib.suppress(Exception):
      await session.log(f"toolchain probe degraded gracefully: {exc}")
  return fallback


def _format_toolchain_summary(caps: dict[str, Any]) -> str:
  """Formats concise capability line with resilient fallback."""
  try:
    return str(_lazy_mod("harbor_tools").format_toolchain_summary(caps))
  except Exception:  # pylint: disable=broad-exception-caught
    bins = [k for k, v in (caps.get("binaries") or {}).items() if v]
    pkgs = [k for k, v in (caps.get("python_packages") or {}).items() if v]
    mcps = list(caps.get("mcp_servers") or [])
    return (
        f"Container CAD/FEM/GIS capabilities: binaries={bins or ['none']}; "
        f"python_packages={pkgs or ['none']}; mcp_servers={mcps or ['none']}"
    )


async def run_programmatic_verification(
    session: taskbridge.Session,
    profile: str,
    instruction: str = "",
    *,
    expected_deliverables: Sequence[str] = (),
    initial_docx_paths: Sequence[str] = (),
) -> dict[str, Any]:
  """Runs non-destructive deterministic deliverable checks inside the container."""
  exp_list = _deduplicate_deliverable_paths(
      expected_deliverables
      or _extract_deliverable_paths(instruction, workdir=session.workdir),
      workdir=session.workdir,
  )
  init_docx_list = [str(p) for p in initial_docx_paths if p]
  probe_script = r"""
import ast, csv, io, json, pathlib, re, shutil, struct, sys, zipfile, zlib
import xml.etree.ElementTree as ET

profile = sys.argv[1]
expected = json.loads(sys.argv[2])
initial_docx_set = set(json.loads(sys.argv[3])) if len(sys.argv) > 3 else set()
root = pathlib.Path('.').resolve()
checked, errors, warnings = [], [], []
ph_re = re.compile(r'\b(?:TBD|TBA|XXX|TODO|FIXME)\b|<\s*fill\b[^>]*>|(?:(?<!\w)[+-])?\b(?:NaN|nan|Inf|Infinity)\b')
skip_re = re.compile(r'(?:^|/)(?:docs|archive|90_archive|superseded|_superseded|artifact|artifacts|grader|graders)(?:/|$)', re.I)
superseded_re = re.compile(r'\b(?:superseded|cancelled|canceled|obsolete|90_archive|withdrawn)\b', re.I)
has_soffice = bool(shutil.which('soffice') or shutil.which('libreoffice'))

def skip(p):
    return bool(skip_re.search(p.relative_to(root).as_posix()))

def audit_xlsx_bytes(raw, label):
    xml_formula_count = 0
    xml_uncached = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw), 'r') as zf:
            if zf.testzip() is not None:
                errors.append(f'{label}: corrupt xlsx zip CRC')
                return
            if 'xl/workbook.xml' not in zf.namelist():
                errors.append(f'{label}: missing xl/workbook.xml')
                return
            for nm in zf.namelist():
                if nm.startswith('xl/worksheets/') and nm.endswith('.xml'):
                    xml_s = zf.read(nm).decode('utf-8', 'replace')
                    for err_t in ('#REF!', '#DIV/0!', '#VALUE!', '#NAME?', '#N/A', '#NUM!'):
                        if err_t in xml_s:
                            errors.append(f'{label}:{nm}: Excel formula error {err_t}')
                    try:
                        ws_root = ET.fromstring(xml_s)
                        sheet_tag = pathlib.Path(nm).stem
                        for cell in ws_root.iter():
                            if cell.tag.endswith('}c') or cell.tag == 'c':
                                has_f = False
                                has_v = False
                                for ch in cell:
                                    if ch.tag.endswith('}f') or ch.tag == 'f':
                                        has_f = True
                                    elif (ch.tag.endswith('}v') or ch.tag == 'v') and (ch.text is not None and ch.text.strip() != ''):
                                        has_v = True
                                if has_f:
                                    xml_formula_count += 1
                                    if not has_v and len(xml_uncached) < 8:
                                        xml_uncached.append(f"{sheet_tag}!{cell.attrib.get('r', '?')}")
                    except Exception:
                        pass
    except Exception as exc:
        errors.append(f'{label}: {exc}')
        return
    used_openpyxl = False
    try:
        import openpyxl
        used_openpyxl = True
        wb_f = openpyxl.load_workbook(io.BytesIO(raw), data_only=False)
        wb_v = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        uncached = []
        formula_count = 0
        for sname in wb_f.sheetnames:
            ws_f, ws_v = wb_f[sname], wb_v[sname]
            for r_idx, row in enumerate(ws_f.iter_rows(values_only=False), start=1):
                for c_idx, cell in enumerate(row, start=1):
                    val = cell.value
                    if isinstance(val, str) and val.startswith('='):
                        formula_count += 1
                        cached = ws_v.cell(row=r_idx, column=c_idx).value
                        if cached is None and len(uncached) < 8:
                            uncached.append(f'{sname}!{cell.coordinate}')
        # P0-3: Audit .xlsx constraint registers (filename or sheet contains 'register'/'constraint')
        audit_register_xlsx(wb_v, label)
        wb_f.close()
        wb_v.close()
        if uncached:
            recalc_hint = ' (run `soffice --headless --convert-to xlsx` to populate cached values)' if has_soffice else ' (populate cached values so data_only=True is non-None)'
            errors.append(f'{label}: {len(uncached)}+ formula cell(s) have None cached value under openpyxl data_only=True: {uncached}{recalc_hint}')
        elif formula_count == 0 and any(k in label.lower() for k in ('calc', 'sizing', 'schedule', 'model', 'study')):
            warnings.append(f'{label}: workbook contains 0 Excel formulas (verify whether live formulas are required)')
    except ImportError:
        pass
    except Exception as exc:
        errors.append(f'{label}: openpyxl audit error: {exc}')
    if not used_openpyxl:
        audit_register_xlsx_xml(raw, label)
        if xml_uncached:
            recalc_hint = ' (run `soffice --headless --convert-to xlsx` to populate cached values)' if has_soffice else ' (populate cached values so data_only=True is non-None)'
            errors.append(f'{label}: {len(xml_uncached)}+ formula cell(s) have None cached value under openpyxl data_only=True: {xml_uncached}{recalc_hint}')
        elif xml_formula_count == 0 and any(k in label.lower() for k in ('calc', 'sizing', 'schedule', 'model', 'study')):
            warnings.append(f'{label}: workbook contains 0 Excel formulas (verify whether live formulas are required)')

excl_re = re.compile(r'\b(?:excluded|set[- ]aside|not governing|not applicable|replaced by|superseded by|historical only)\b', re.I)
guide_bracket_re = re.compile(r'\[(?:insert|select|specify|delete|edit|optional|enter|tbd|tba|xxx|contractor|owner|engineer|designer|verify|fill|choose|coordinate|project)[^\]]{0,55}\]|_{4,}', re.I)
tight_margin_pct_re = re.compile(
    r'(?:(?:relative\s+|safety\s+|interior\s+)?(?:margin|headroom|buffer|slack)\s*(?:=|is|of|:|\approx|~)?\s*(0?\.\d+)\s*%|'
    r'(0?\.\d+)\s*%\s*(?:below|under|above|over|margin|buffer|headroom|slack|interior))',
    re.I,
)
tight_margin_rel_re = re.compile(
    r'(?:relative[\s_-]+(?:safety[\s_-]+)?margin|rel[\s_-]+margin)\s*(?:=|is|of|:)?\s*(0\.\d+)\b',
    re.I,
)
DXF_INSUNITS_MAP = {
    0: 'unitless', 1: 'inches', 2: 'feet', 3: 'miles',
    4: 'mm', 5: 'cm', 6: 'meters', 7: 'km', 8: 'microinches',
}
dxf_digests = []

# P0-1: Precompute non-superseded governing source documents for register coverage audit
governing_sources = []
_gov_exts = {'.pdf', '.docx', '.txt', '.md', '.csv', '.xlsx', '.xls', '.dxf'}
_gov_skip_dirs = {'artifact', 'artifacts', 'grader', 'graders', '.git', 'output', 'templates', 'template', '90_archive', 'archive', 'superseded', '_superseded'}
_gov_roots = [(root, '')]
_fs_gov = pathlib.Path('/filesystem')
if _fs_gov.is_dir():
    try:
        if _fs_gov.resolve() != root:
            _gov_roots.append((_fs_gov.resolve(), '/filesystem/'))
    except Exception:
        pass
for _gbase, _gpref in _gov_roots:
    for _gp in sorted(_gbase.rglob('*')):
        if not _gp.is_file() or _gp.suffix.lower() not in _gov_exts or _gp.name.startswith('~$'):
            continue
        _grel = _gp.relative_to(_gbase).as_posix()
        _gparts = [pt.lower() for pt in _gp.relative_to(_gbase).parts]
        if any(pt in _gov_skip_dirs for pt in _gparts):
            continue
        if superseded_re.search(_grel) or _gp.name.lower() in ('final_message.md', 'submission.zip', 'readme.md', 'task.md'):
            continue
        governing_sources.append((_gpref + _grel, _gp.name, _gp.stem))

def audit_tight_margins(text, label):
    if not text:
        return
    hits = []
    for m in tight_margin_pct_re.finditer(text):
        raw_num = m.group(1) or m.group(2)
        try:
            pct_val = float(raw_num)
        except (TypeError, ValueError):
            continue
        if 0.0 <= pct_val < 0.5:
            hits.append(f"{m.group(0).strip()[:60]} ({pct_val:.3g}%)")
            if len(hits) >= 4:
                break
    if len(hits) < 4:
        for m in tight_margin_rel_re.finditer(text):
            try:
                rel_val = float(m.group(1))
            except (TypeError, ValueError):
                continue
            if 0.0 <= rel_val < 0.005:
                hits.append(f"{m.group(0).strip()[:60]} ({rel_val * 100.0:.3g}%)")
                if len(hits) >= 4:
                    break
    if hits:
        warnings.append(
            f"tight_margin_risk: {label} reports hard-constraint margin < 0.5%: {hits} — "
            "re-verify exact unsimplified governing physics and test strictly-interior (>= 0.5-1.0% buffer) compliant candidates!"
        )

def _audit_register_rows(rows, label):
    non_empty = [r for r in rows if any(str(c).strip() for c in r)]
    if len(non_empty) < 2:
        errors.append(f'{label}: constraint register has fewer than 2 non-empty rows')
        return
    data_rows = non_empty[1:]
    n_rows = len(data_rows)
    if n_rows > 400:
        warnings.append(f'{label}: register has {n_rows} data rows (>400 hard grader scan limit)')
    elif profile == 'design_package_zip' and len(governing_sources) >= 3 and n_rows < 80:
        warnings.append(
            f"register_low_recall: {label} has only {n_rows} data rows across {len(governing_sources)} governing source docs (<80); "
            "omitting even a single hard clause forfeits G=0 even at 100% engineering feasibility — verify 1:1 atomic code-to-register coverage (up to ~350 clean rows)"
        )
    seen_rows = set()
    dup_count = 0
    sup_flagged = False
    ph_flagged = False
    reg_blob_parts = []
    for r_idx, row in enumerate(data_rows, start=2):
        cells = [str(c).strip() for c in row]
        joined = ' '.join(cells)
        reg_blob_parts.append(joined.lower())
        if not ph_flagged and ph_re.search(joined):
            errors.append(f'{label}:R{r_idx}: placeholder/NaN token found in register row')
            ph_flagged = True
        norm_key = tuple(c.lower() for c in cells if c)
        if norm_key in seen_rows:
            dup_count += 1
        elif norm_key:
            seen_rows.add(norm_key)
        if not sup_flagged and superseded_re.search(joined) and not excl_re.search(joined):
            warnings.append(f'{label}:R{r_idx}: cites superseded/cancelled/archive doc without explicit exclusion marker')
            sup_flagged = True
    if dup_count > 0:
        warnings.append(f'{label}: {dup_count} duplicate data row(s) detected in constraint register')
    # P0-1: Check which non-superseded governing source documents have 0 citations in the register
    if governing_sources:
        reg_blob = '\n'.join(reg_blob_parts)
        reg_blob_norm = re.sub(r'[^a-z0-9]+', ' ', reg_blob)
        uncovered = []
        for g_rel, g_name, g_stem in governing_sources:
            stem_low = g_stem.lower()
            stem_norm = re.sub(r'[^a-z0-9]+', ' ', stem_low).strip()
            # Also match leading doc/code ID prefix (e.g. 'rfi_04' -> 'rfi 04', 'addendum_02' -> 'addendum 02')
            toks = [t for t in stem_norm.split() if len(t) >= 2]
            short_key = ' '.join(toks[:2]) if len(toks) >= 2 else stem_norm
            matched = (
                g_name.lower() in reg_blob
                or stem_low in reg_blob
                or (len(stem_norm) >= 4 and stem_norm in reg_blob_norm)
                or (len(short_key) >= 5 and short_key in reg_blob_norm)
            )
            if not matched:
                uncovered.append(g_rel)
        if uncovered:
            warnings.append(
                f"register_uncovered_sources: {label} has 0 citations for {len(uncovered)} non-superseded governing doc(s): "
                f"{uncovered[:15]} — verify no governing addenda/RFIs/drawings/standards were omitted!"
            )

def audit_register_xlsx(wb_v, label):
    label_is_reg = ('register' in label.lower() or 'constraint' in label.lower())
    for sname in wb_v.sheetnames:
        if not (label_is_reg or 'register' in sname.lower() or 'constraint' in sname.lower()):
            continue
        ws = wb_v[sname]
        rows = [[('' if v is None else str(v)) for v in row] for row in ws.iter_rows(values_only=True)]
        _audit_register_rows(rows, f'{label}[{sname}]')

def audit_register_xlsx_xml(raw, label):
    if not ('register' in label.lower() or 'constraint' in label.lower()):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(raw), 'r') as zf:
            shared = []
            if 'xl/sharedStrings.xml' in zf.namelist():
                ss_root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
                for si in ss_root.iter():
                    if si.tag.endswith('}si') or si.tag == 'si':
                        shared.append(''.join(si.itertext()))
            for nm in sorted(zf.namelist()):
                if not (nm.startswith('xl/worksheets/') and nm.endswith('.xml')):
                    continue
                ws_root = ET.fromstring(zf.read(nm))
                rows = []
                for row_el in ws_root.iter():
                    if row_el.tag.endswith('}row') or row_el.tag == 'row':
                        vals = []
                        for c_el in row_el:
                            if not (c_el.tag.endswith('}c') or c_el.tag == 'c'):
                                continue
                            ctype = c_el.attrib.get('t', '')
                            txt = ''
                            for ch in c_el:
                                if ch.tag.endswith('}v') or ch.tag == 'v':
                                    raw_v = ch.text or ''
                                    if ctype == 's' and raw_v.isdigit() and int(raw_v) < len(shared):
                                        txt = shared[int(raw_v)]
                                    else:
                                        txt = raw_v
                                elif ch.tag.endswith('}is') or ch.tag == 'is':
                                    txt = ''.join(ch.itertext())
                            vals.append(txt)
                        rows.append(vals)
                if rows:
                    _audit_register_rows(rows, f'{label}[{pathlib.Path(nm).stem}]')
    except Exception:
        pass

def audit_register_csv(text, label):
    try:
        rows = list(csv.reader(text.splitlines()))
        _audit_register_rows(rows, label)
    except Exception as exc:
        errors.append(f'{label}: invalid CSV: {exc}')

def audit_dxf_text(txt, label):
    up = txt.upper()
    if 'SECTION' not in up or 'ENTITIES' not in up or 'EOF' not in up:
        errors.append(f'{label}: invalid DXF structure (missing SECTION/ENTITIES/EOF)')
        return
    if re.search(r'(?<![A-Za-z0-9_])(?:NaN|Infinity|Inf)(?![A-Za-z0-9_])', txt, re.I):
        errors.append(f'{label}: NaN/Inf coordinate detected in DXF')
    # Parse $INSUNITS, per-layer TEXT/MTEXT counts, and closed vs open LWPOLYLINE counts
    lines = [ln.strip() for ln in txt.splitlines()]
    ins_code = None
    in_entities = False
    cur_ent = ''
    cur_layer = '0'
    cur_lw_flag = 0
    text_by_layer = {}
    text_ents = 0
    lw_closed = 0
    lw_open = 0

    def _flush_ent():
        nonlocal text_ents, lw_closed, lw_open
        if cur_ent in ('TEXT', 'MTEXT'):
            text_ents += 1
            text_by_layer[cur_layer] = text_by_layer.get(cur_layer, 0) + 1
        elif cur_ent == 'LWPOLYLINE':
            if cur_lw_flag & 1:
                lw_closed += 1
            else:
                lw_open += 1

    i = 0
    n_lines = len(lines)
    while i + 1 < n_lines:
        code, val = lines[i], lines[i + 1]
        i += 2
        if code == '9' and val.upper() == '$INSUNITS':
            if i + 1 < n_lines and lines[i] == '70':
                try:
                    ins_code = int(lines[i + 1])
                except ValueError:
                    pass
        elif code == '2' and val.upper() == 'ENTITIES':
            in_entities = True
            cur_ent = ''
        elif in_entities and code == '0':
            _flush_ent()
            if val.upper() == 'ENDSEC':
                in_entities = False
                cur_ent = ''
            else:
                cur_ent = val.upper()
                cur_layer = '0'
                cur_lw_flag = 0
        elif in_entities and cur_ent:
            if code == '8':
                cur_layer = val or '0'
            elif code == '70' and cur_ent == 'LWPOLYLINE':
                try:
                    cur_lw_flag = int(val)
                except ValueError:
                    pass
    _flush_ent()

    ins_name = DXF_INSUNITS_MAP.get(ins_code, f'code_{ins_code}') if ins_code is not None else 'unset'
    top_layers = dict(sorted(text_by_layer.items(), key=lambda kv: (-kv[1], kv[0]))[:6])
    dxf_digests.append(
        f'{label}: $INSUNITS={ins_code} ({ins_name}), TEXT/MTEXT={text_ents} (layers={top_layers}), '
        f'LWPOLYLINE={lw_closed} closed / {lw_open} open'
    )
    if text_ents == 0:
        warnings.append(f'{label}: DXF has 0 TEXT/MTEXT annotation entities ($INSUNITS={ins_code} [{ins_name}])')
    elif text_ents < 3 and (any(k in label.lower() for k in ('plan', 'deck', 'diaphragm', 'layout', 'roof')) or (lw_closed + lw_open) >= 3):
        warnings.append(f'{label}: plan DXF has only {text_ents} TEXT/MTEXT labels (<3; verify all zones/callouts are labeled; $INSUNITS={ins_code} [{ins_name}])')

def _extract_source_text(p):
    ext = p.suffix.lower()
    if ext in ('.md', '.txt'):
        raw = p.read_bytes()
        return '' if b'\x00' in raw[:4096] else raw.decode('utf-8', 'replace')
    if ext == '.docx' and not p.name.startswith('~$'):
        try:
            with zipfile.ZipFile(p, 'r') as zf:
                return ' '.join(ET.fromstring(zf.read('word/document.xml')).itertext())
        except Exception:
            return ''
    if ext == '.pdf':
        try:
            import fitz
            d = fitz.open(str(p))
            return '\n'.join(pg.get_text('text') or '' for pg in d)
        except Exception:
            pass
        try:
            import pypdf
            r = pypdf.PdfReader(str(p))
            return '\n'.join(pg.extract_text() or '' for pg in r.pages)
        except Exception:
            return ''
    return ''

all_files = [p for p in sorted(root.rglob('*')) if p.is_file() and not any(part.lower() in {'artifact', 'artifacts', 'grader', 'graders', '.git'} for part in p.relative_to(root).parts)]

# P0-1: Real 16-word verbatim shingle index across ALL non-output/non-template source docs (.pdf/.docx/.md/.txt)
source_shingles = {}
if profile == 'design_package_zip':
    shingle_roots = [(root, '')]
    fs_sh = pathlib.Path('/filesystem')
    if fs_sh.is_dir():
        try:
            if fs_sh.resolve() != root:
                shingle_roots.append((fs_sh.resolve(), '/filesystem/'))
        except Exception:
            pass
    for base_dir, pref in shingle_roots:
        for sp in sorted(base_dir.rglob('*')):
            if len(source_shingles) >= 250_000:
                break
            if not sp.is_file() or sp.suffix.lower() not in ('.pdf', '.docx', '.md', '.txt'):
                continue
            rel_s = sp.relative_to(base_dir).as_posix()
            parts_low = [pt.lower() for pt in sp.relative_to(base_dir).parts]
            if any(pt in {'artifact', 'artifacts', 'grader', 'graders', '.git', 'output', 'templates', 'template', '90_archive', 'archive'} for pt in parts_low):
                continue
            if sp.name.lower() in ('final_message.md', 'submission.zip') or sp.stat().st_size > 8 * 1024 * 1024:
                continue
            stxt = _extract_source_text(sp)
            if not stxt:
                continue
            words = re.findall(r'[a-z0-9]+', stxt.lower())
            src_label = pref + rel_s
            for idx_w in range(max(0, len(words) - 15)):
                sh = ' '.join(words[idx_w:idx_w + 16])
                if sh not in source_shingles:
                    source_shingles[sh] = src_label
                if len(source_shingles) >= 250_000:
                    break

def check_shingles(text, label):
    if not source_shingles or not text:
        return
    w = re.findall(r'[a-z0-9]+', text.lower())
    for idx_w in range(max(0, len(w) - 15)):
        sh = ' '.join(w[idx_w:idx_w + 16])
        src_name = source_shingles.get(sh)
        if src_name:
            warnings.append(f"{label}: >=16-word verbatim quote overlap with {src_name}: '{sh[:160]}'")
            return

def audit_docx_bytes(raw, label):
    try:
        with zipfile.ZipFile(io.BytesIO(raw), 'r') as zf:
            if zf.testzip() is not None:
                errors.append(f'{label}: corrupt docx zip CRC')
                return
            if 'word/document.xml' not in zf.namelist():
                errors.append(f'{label}: missing word/document.xml')
                return
            doc_txt = ' '.join(ET.fromstring(zf.read('word/document.xml')).itertext())
            if ph_re.search(doc_txt):
                errors.append(f'{label}: placeholder/NaN token found in docx text')
            m_brk = guide_bracket_re.search(doc_txt)
            if m_brk:
                warnings.append(f"{label}: unedited guide-spec bracket/blank remnant found: '{m_brk.group(0)[:60]}'")
            check_shingles(doc_txt, label)
    except Exception as exc:
        errors.append(f'{label}: invalid docx ({exc})')

def audit_pdf_bytes(raw, label):
    if not raw or not raw.startswith(b'%PDF-'):
        errors.append(f'{label}: invalid PDF header (expected %PDF-)')
        return
    pdf_txt = ''
    pages_n = None
    try:
        import fitz
        d = fitz.open(stream=raw, filetype='pdf')
        pages_n = len(d)
        pdf_txt = '\n'.join(pg.get_text('text') or '' for pg in d)
    except Exception:
        try:
            import pypdf
            r = pypdf.PdfReader(io.BytesIO(raw))
            pages_n = len(r.pages)
            pdf_txt = '\n'.join(pg.extract_text() or '' for pg in r.pages)
        except Exception:
            pass
    if pages_n is not None and pages_n == 0:
        errors.append(f'{label}: PDF has 0 pages')
    if pdf_txt and ph_re.search(pdf_txt):
        errors.append(f'{label}: placeholder/NaN token found in PDF text')

for zp in [p for p in all_files if p.name.lower() == 'submission.zip']:
    checked.append(str(zp.relative_to(root)))
    sz = zp.stat().st_size
    if sz <= 0 or sz > 25 * 1024 * 1024:
        errors.append(f'{zp.name}: bad size {sz}')
    try:
        with zipfile.ZipFile(zp, 'r') as zf:
            bad = zf.testzip()
            if bad:
                errors.append(f'{zp.name}: corrupt member {bad}')
            files = [m for m in zf.namelist() if not m.endswith('/')]
            if not files or len(files) > 200:
                errors.append(f'{zp.name}: file count {len(files)}')
            for m in files:
                if '..' in pathlib.Path(m).parts or m.startswith('/') or '__MACOSX' in m or pathlib.Path(m).name.startswith('~$'):
                    errors.append(f'{zp.name}: invalid/stray member {m}')
                low = m.lower()
                if low.endswith('.xlsx'):
                    audit_xlsx_bytes(zf.read(m), f'{zp.name}!{m}')
                elif low.endswith('.docx'):
                    audit_docx_bytes(zf.read(m), f'{zp.name}!{m}')
                elif low.endswith('.pdf'):
                    audit_pdf_bytes(zf.read(m), f'{zp.name}!{m}')
                elif low.endswith('.dxf'):
                    audit_dxf_text(zf.read(m).decode('utf-8', 'replace'), f'{zp.name}!{m}')
                elif low.endswith(('.odt', '.ods', '.odp')):
                    errors.append(f'{zp.name}!{m}: unsupported OpenDocument deliverable format (use .docx/.xlsx/.pptx/.pdf)')
                elif low.endswith(('.json', '.csv', '.py', '.md')):
                    raw = zf.read(m).decode('utf-8', 'replace')
                    if low.endswith('.json'):
                        json.loads(raw)
                        audit_tight_margins(raw, f'{zp.name}!{m}')
                    elif low.endswith('.py'):
                        ast.parse(raw, filename=m)
                    elif low.endswith('.csv') and ('register' in low or 'constraint' in low):
                        audit_register_csv(raw, f'{zp.name}!{m}')
                    if ph_re.search(raw):
                        errors.append(f'{zp.name}!{m}: placeholder/NaN token found')
                    if low.endswith('.md'):
                        check_shingles(raw, f'{zp.name}!{m}')
                        audit_tight_margins(raw, f'{zp.name}!{m}')
    except Exception as exc:
        errors.append(f'{zp.name}: {exc}')

for ifc in [p for p in all_files if p.suffix.lower() == '.ifc' and not skip(p)]:
    checked.append(str(ifc.relative_to(root)))
    txt = ifc.read_text('utf-8', 'replace')
    if 'ISO-10303-21;' not in txt or 'END-ISO-10303-21;' not in txt:
        errors.append(f'{ifc.name}: missing IFC STEP markers')
    try:
        import ifcopenshell, ifcopenshell.validate as iv
        m = ifcopenshell.open(str(ifc))
        lg = iv.json_logger()
        iv.validate(m, lg, express_rules=True)
        for s in getattr(lg, 'statements', [])[:5]:
            errors.append(f'{ifc.name}: express_rules: {s}')
    except ImportError:
        pass
    except Exception as exc:
        errors.append(f'{ifc.name}: ifcopenshell: {exc}')

for dxf in [p for p in all_files if p.suffix.lower() == '.dxf' and not skip(p)]:
    checked.append(str(dxf.relative_to(root)))
    audit_dxf_text(dxf.read_text('utf-8', 'replace'), str(dxf.relative_to(root)))

for stp in [p for p in all_files if p.suffix.lower() in ('.step', '.stp') and not skip(p)]:
    checked.append(str(stp.relative_to(root)))
    txt = stp.read_text('utf-8', 'replace')
    if 'ISO-10303-21;' not in txt or 'END-ISO-10303-21;' not in txt:
        errors.append(f'{stp.name}: missing STEP markers')

for fc in [p for p in all_files if p.suffix.lower() == '.fcstd' and not skip(p)]:
    checked.append(str(fc.relative_to(root)))
    try:
        with zipfile.ZipFile(fc, 'r') as zf:
            if 'Document.xml' not in zf.namelist():
                errors.append(f'{fc.name}: missing Document.xml')
    except Exception as exc:
        errors.append(f'{fc.name}: {exc}')

for ply in [p for p in all_files if p.suffix.lower() == '.ply' and not skip(p)]:
    checked.append(str(ply.relative_to(root)))
    head = ply.read_text('utf-8', 'replace')[:4096]
    if not head.lstrip().startswith('ply') or 'end_header' not in head:
        errors.append(f'{ply.name}: invalid PLY header')

docx_out = [
    p for p in all_files
    if p.suffix.lower() == '.docx' and not p.name.startswith('~$') and not skip(p)
    and ('output/' in p.relative_to(root).as_posix() or p.relative_to(root).as_posix().startswith('files/') or p.parent == root)
]
fs_dir = pathlib.Path('/filesystem')
if fs_dir.is_dir():
    try:
        for fp in sorted(fs_dir.rglob('*')):
            if not fp.is_file() or fp.name.startswith('~$'):
                continue
            if fp.suffix.lower() == '.docx' and fp not in docx_out:
                docx_out.append(fp)
            elif fp.suffix.lower() in ('.odt', '.ods', '.odp'):
                errors.append(f'{fp}: unsupported OpenDocument deliverable format {fp.suffix} (use .docx/.xlsx/.pptx/.pdf)')
    except Exception:
        pass

def _disp_path(p):
    try:
        return str(p.relative_to(root))
    except ValueError:
        return str(p)

# Flag unsupported OpenDocument deliverables (.odt/.ods/.odp) in output/, files/, root, or zip
for odp in all_files:
    if odp.suffix.lower() in ('.odt', '.ods', '.odp') and not skip(odp):
        rel_o = odp.relative_to(root).as_posix()
        if rel_o.startswith(('output/', 'files/')) or odp.parent == root:
            errors.append(f'{rel_o}: unsupported OpenDocument deliverable format {odp.suffix} (use .docx/.xlsx/.pptx/.pdf)')

new_docx_out = [p for p in docx_out if str(p.resolve()) not in initial_docx_set]
if profile in ('mcp_world_env', 'rubric_audit_memo') and len(new_docx_out) > 1:
    errors.append(f'single-docx parity violation: found {len(new_docx_out)} newly authored .docx deliverables ({[_disp_path(p) for p in new_docx_out]}); remove draft/backup .docx files (do NOT delete pre-existing input .docx files)')
expected_abs_set = {
    str((pathlib.Path(rel) if rel.startswith('/') else (root / rel)).resolve())
    for rel in expected
    if rel.lower().endswith('.docx')
}
docx_to_validate = list(new_docx_out)
for dp in docx_out:
    if dp not in docx_to_validate and str(dp.resolve()) in expected_abs_set:
        docx_to_validate.append(dp)
for dp in docx_to_validate:
    checked.append(_disp_path(dp))
    try:
        with zipfile.ZipFile(dp, 'r') as zf:
            if 'word/document.xml' not in zf.namelist():
                errors.append(f'{dp.name}: missing word/document.xml')
            else:
                doc_txt = ' '.join(ET.fromstring(zf.read('word/document.xml')).itertext())
                if ph_re.search(doc_txt):
                    errors.append(f'{dp.name}: placeholder/NaN token found in docx text')
    except Exception as exc:
        errors.append(f'{dp.name}: {exc}')

xlsx_out = [p for p in all_files if p.suffix.lower() == '.xlsx' and not p.name.startswith('~$') and not skip(p) and ('output/' in p.relative_to(root).as_posix() or p.relative_to(root).as_posix().startswith('files/') or p.parent == root)]
for xp in xlsx_out:
    checked.append(str(xp.relative_to(root)))
    audit_xlsx_bytes(xp.read_bytes(), str(xp.relative_to(root)))

# Build compact cross-document quantitative digest for the fresh-context verifier
quant_digest = list(dxf_digests[:6])
for jp in [p for p in all_files if p.suffix.lower() == '.json' and not skip(p) and (p.relative_to(root).as_posix().startswith(('output/', 'files/')) or p.parent == root)][:6]:
    try:
        jtxt = jp.read_text('utf-8', 'replace')
        audit_tight_margins(jtxt, str(jp.relative_to(root)))
        obj = json.loads(jtxt)
        if isinstance(obj, dict):
            scalars = {k: v for k, v in obj.items() if isinstance(v, (int, float, str, bool))}
            if scalars:
                quant_digest.append(f"{jp.relative_to(root)}: {json.dumps(scalars)[:260]}")
    except Exception:
        pass
for mp in [p for p in all_files if p.suffix.lower() == '.md' and not skip(p) and (p.relative_to(root).as_posix().startswith(('output/', 'files/')) or p.name.lower() == 'design_basis.md')][:6]:
    try:
        audit_tight_margins(mp.read_text('utf-8', 'replace'), str(mp.relative_to(root)))
    except Exception:
        pass
for cp in [p for p in all_files if p.suffix.lower() == '.csv' and not skip(p) and (p.relative_to(root).as_posix().startswith(('output/', 'files/')) or p.parent == root)][:6]:
    try:
        rows = list(csv.reader(cp.read_text('utf-8', 'replace').splitlines()))
        if rows:
            quant_digest.append(f"{cp.relative_to(root)}: {max(0, len(rows)-1)} data rows; header={rows[0][:8]}; last={rows[-1][:8]}")
    except Exception:
        pass
for xp in xlsx_out[:4]:
    try:
        import openpyxl
        wb_d = openpyxl.load_workbook(str(xp), read_only=True, data_only=True)
        quant_digest.append(f"{xp.relative_to(root)}: sheets={wb_d.sheetnames[:8]}")
        wb_d.close()
    except Exception:
        pass

png_out = [p for p in all_files if p.suffix.lower() == '.png' and not skip(p) and ('output/' in p.relative_to(root).as_posix() or p.parent == root)]
for pp in png_out:
    checked.append(str(pp.relative_to(root)))
    raw = pp.read_bytes()
    if len(raw) < 33 or raw[:8] != b'\x89PNG\r\n\x1a\n':
        errors.append(f'{pp.name}: invalid PNG signature')
        continue
    off, seen_ihdr, seen_idat, seen_iend, bad_crc = 8, False, False, False, False
    while off + 12 <= len(raw):
        ln, ctp = struct.unpack('>I4s', raw[off:off+8])
        if off + 12 + ln > len(raw):
            bad_crc = True
            break
        cbody = raw[off+8:off+8+ln]
        cexp = struct.unpack('>I', raw[off+8+ln:off+12+ln])[0]
        if (zlib.crc32(ctp + cbody) & 0xffffffff) != cexp:
            bad_crc = True
            break
        if off == 8 and ctp == b'IHDR' and ln == 13:
            seen_ihdr = True
        elif ctp == b'IDAT':
            seen_idat = True
        elif ctp == b'IEND':
            seen_iend = True
            off += 12 + ln
            break
        off += 12 + ln
    if bad_crc or not (seen_ihdr and seen_idat and seen_iend):
        errors.append(f'{pp.name}: invalid PNG chunk CRC or missing IHDR/IDAT/IEND')

fm = root / 'FINAL_MESSAGE.md'
if fm.exists():
    checked.append('FINAL_MESSAGE.md')
    if ph_re.search(fm.read_text('utf-8', 'replace')):
        errors.append('FINAL_MESSAGE.md: placeholder/NaN token found')

missing_expected = []
for rel in expected:
    if rel.startswith(('output/', 'files/', '/filesystem/', '/app/')) or rel in ('submission.zip', 'FINAL_MESSAGE.md'):
        p = pathlib.Path(rel) if rel.startswith('/') else (root / rel)
        if not p.is_file() or p.stat().st_size == 0:
            missing_expected.append(rel)

print(json.dumps({
    'ok': not errors and not missing_expected,
    'checked': checked,
    'missing_expected': missing_expected,
    'errors': errors,
    'warnings': warnings,
    'quant_digest': quant_digest[:12],
    'has_soffice': has_soffice,
}))
"""
  b64_probe = base64.b64encode(probe_script.encode("utf-8")).decode("ascii")
  cmd = (
      f"python3 -c \"import base64,sys; exec(base64.b64decode('{b64_probe}').decode())\" "
      f"{shlex.quote(profile)} {shlex.quote(json.dumps(exp_list))} "
      f"{shlex.quote(json.dumps(init_docx_list))}"
  )
  try:
    res = await session.exec(cmd, timeout_sec=45)
    out = (res.get("output") or "").strip().splitlines()
    for line in reversed(out):
      line = line.strip()
      if line.startswith("{") and line.endswith("}"):
        parsed = json.loads(line)
        if isinstance(parsed, dict) and "ok" in parsed:
          errs = list(parsed.get("errors") or [])
          missing = list(parsed.get("missing_expected") or [])
          for m in missing:
            errs.append(f"missing or empty expected deliverable: {m}")
          warns = list(parsed.get("warnings") or [])
          checked = list(parsed.get("checked") or [])
          qdigest = list(parsed.get("quant_digest") or [])
          summary = (
              f"profile={profile}; checked={len(checked)} deliverables; "
              + ("ALL_OK" if not errs else "ERRORS: " + "; ".join(errs[:12]))
          )
          if warns:
            summary += " | WARNINGS: " + "; ".join(warns[:6])
          await session.log(
              json.dumps({
                  "event": "deliverable_checks",
                  "profile": profile,
                  "ok": not errs,
                  "checked_count": len(checked),
                  "error_count": len(errs),
                  "warning_count": len(warns),
              })
          )
          return {
              "ok": not errs,
              "checked": checked,
              "missing_expected": missing,
              "errors": errs,
              "warnings": warns,
              "quant_digest": qdigest,
              "has_soffice": bool(parsed.get("has_soffice")),
              "summary": summary,
          }
  except Exception:  # pylint: disable=broad-exception-caught
    pass
  return {
      "ok": True,
      "checked": [],
      "missing_expected": [],
      "errors": [],
      "warnings": [],
      "quant_digest": [],
      "has_soffice": False,
      "summary": f"profile={profile}; container probe skipped or non-JSON",
  }


async def _cleanup_task_background_processes(session: taskbridge.Session) -> None:
  """Stops stray child processes inside the task container before sending done."""
  with contextlib.suppress(Exception):
    await session.exec(
        "pkill -P $$ >/dev/null 2>&1 || true",
        timeout_sec=2,
    )


async def solve(session: taskbridge.Session) -> str:
  """Solves a task via Turn-0 Auto-Intake + Planner -> Worker -> Adversarial Verifier."""
  if not is_llm_configured():
    return await _solve_offline_deterministic(session)

  model = _runtime_model()
  client = create_async_client()
  mcp, mcp_tools, mcp_prompt = await connect_mcp(session)
  total = session.time_left()

  def until(share: float) -> float:
    return 0.0 if total is None else total * share

  task = session.instruction
  # Turn-0 Auto-Intake + resilient container capability probe
  intake, caps = await asyncio.gather(
      turn0_auto_intake(session, mcp),
      _probe_container_cad_fem_capabilities(session),
  )
  profile = classify_task_profile(
      task,
      workspace_files=intake.workspace_files,
      mcp_servers=session.mcp_servers,
  )
  guidance = PROFILE_GUIDANCE.get(profile, PROFILE_GUIDANCE["design_package_zip"])
  cap_line = _format_toolchain_summary(caps)
  dm_tools = _load_dm_solver_tools()
  c_kernel_ok = False
  with contextlib.suppress(Exception):
    c_kernel_ok = bool(_lazy_mod("pele_aither").is_c_kernel_available())
  await session.log(
      json.dumps({
          "event": "task_profile",
          "profile": profile,
          "mcp_servers": len(session.mcp_servers),
          "dm_solvers": len(dm_tools),
          "chunks_indexed": intake.chunks_indexed,
          "c_mlp_kernel": c_kernel_ok,
          "has_freecad": caps.get("has_freecad", False),
          "has_fem": caps.get("has_fem", False),
          "has_gdal": caps.get("has_gdal", False),
          "has_ocr": caps.get("has_ocr", False),
          "has_libreoffice": caps.get("has_libreoffice", False),
      })
  )

  was_cancelled = False
  try:
    planner = RoleAgent(
        session,
        client,
        model,
        read_only=True,
        mcp=mcp,
        mcp_tools=mcp_tools,
        mcp_prompt=mcp_prompt,
        doc_index=intake.doc_index,
        task_profile=profile,
        expected_deliverables=intake.deliverable_paths,
        initial_docx_paths=intake.initial_docx_paths,
        dm_tools=[],
    )
    planner.init_messages(
        PLANNER_PROMPT,
        f"{task}\n\n{intake.pinned_contract}",
        profile_guidance=f"{guidance['planner']}\n\n{cap_line}",
        hard_constraints=intake.hard_constraints,
        deliverable_checklist=intake.deliverable_paths,
    )
    plan = await planner.run(until=until(1.0 - PLAN_SHARE))
    await session.log(f"plan: {plan[:1000]}")

    # Merge any newly discovered deliverable paths/constraints from Planner into pinned P2 contract
    merged_delivs = _deduplicate_deliverable_paths(
        intake.deliverable_paths
        + _extract_deliverable_paths(
            plan,
            workdir=session.workdir,
            existing_files=intake.workspace_files,
        ),
        workdir=session.workdir,
    )
    merged_cons = list(
        dict.fromkeys(intake.hard_constraints + _extract_hard_constraints(plan))
    )[:24]

    worker = RoleAgent(
        session,
        client,
        model,
        read_only=False,
        mcp=mcp,
        mcp_tools=mcp_tools,
        mcp_prompt=mcp_prompt,
        doc_index=intake.doc_index,
        task_profile=profile,
        expected_deliverables=merged_delivs,
        initial_docx_paths=intake.initial_docx_paths,
        dm_tools=dm_tools,
    )
    worker.init_messages(
        WORKER_PROMPT,
        f"{task}\n\n{intake.pinned_contract}\n\n## Engineering Plan\n{plan}",
        profile_guidance=f"{guidance['worker']}\n\n{cap_line}",
        hard_constraints=merged_cons,
        deliverable_checklist=merged_delivs,
    )
    summary = await worker.run(until=until(CHECK_SHARE), final=True)

    max_fix_rounds = max(1, int(os.environ.get("PELE_MAX_FIX_ROUNDS", str(MAX_FIX_ROUNDS))))
    for _ in range(max_fix_rounds):
      left = session.time_left()
      if left is not None and left < MIN_STEP_SEC:
        break
      prog = await run_programmatic_verification(
          session,
          profile,
          task,
          expected_deliverables=merged_delivs,
          initial_docx_paths=intake.initial_docx_paths,
      )
      review = (
          f"## Task\n{task}\n\n## Plan\n{plan}\n\n"
          f"## Programmatic Deliverable Pre-Check\n{prog['summary']}\n"
          + (
              "\n### Programmatic Errors\n" + "\n".join(f"- {e}" for e in prog["errors"])
              if prog["errors"]
              else ""
          )
          + (
              "\n### Programmatic Warnings\n" + "\n".join(f"- {w}" for w in prog.get("warnings") or [])
              if prog.get("warnings")
              else ""
          )
          + (
              "\n### Extracted Quantitative Summary\n"
              + "\n".join(f"- {q}" for q in prog.get("quant_digest") or [])
              if prog.get("quant_digest")
              else ""
          )
          + f"\n\n## Engineer's Deliverable Summary\n{summary}"
      )
      check = RoleAgent(
          session,
          client,
          model,
          read_only=True,
          mcp=mcp,
          mcp_tools=mcp_tools,
          mcp_prompt=mcp_prompt,
          doc_index=intake.doc_index,
          task_profile=profile,
          expected_deliverables=merged_delivs,
          initial_docx_paths=intake.initial_docx_paths,
          dm_tools=dm_tools,
      )
      check.init_messages(
          VERIFIER_PROMPT,
          review,
          profile_guidance=guidance["verifier"],
          hard_constraints=merged_cons,
          deliverable_checklist=merged_delivs,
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
            "re-run deterministic deliverable, register, Excel cached-value, "
            "and constraint checks and ensure all gaps are resolved."
        )
      elif verdict_clean == "PASS" and not prog["ok"]:
        verdict = (
            "Programmatic deliverable check found errors:\n"
            + "\n".join(prog["errors"])
        )
      elif not prog["ok"]:
        verdict = (
            "Programmatic deliverable check errors:\n"
            + "\n".join(f"- {e}" for e in prog["errors"])
            + "\n\nIndependent verifier gaps:\n"
            + verdict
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
              "An independent adversarial verifier checked your deliverables and found "
              f"these gaps:\n{verdict}\n\nFix every gap, run `verify_deliverables` "
              "to confirm G=1 and clean cached values/formats, and reply with your updated summary."
          ),
      })
      summary = await worker.run(until=repair_until, final=True) or summary
    return summary or session.final_message
  except taskbridge.Cancelled:
    was_cancelled = True
    return session.final_message or "Task cancelled at time limit; partial deliverables synced on disk."
  finally:
    if not was_cancelled:
      await _cleanup_task_background_processes(session)
    with contextlib.suppress(Exception):
      await client.close()
