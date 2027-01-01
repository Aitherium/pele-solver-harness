"""Comprehensive unit & integration tests for PELE Harness v3.

Runs 100% offline with zero external network calls, verifying:
  - Isolated imports of all vendored engineering modules, pele_aither, and solvers
  - Model-family compliance (Gemini 4 Neon/Hydrogen/Helium xhigh, Argon/Carbon high,
    Claude Opus 5.5 cache_control + zero forbidden params, local AitherZeal/DeepSeek)
  - P2 Revolving-Door Context pinned streams surviving compaction
  - Turn-0 Auto-Intake, forbidden-dir exclusion, SCANNED_PDF/LEGACY_XLS flags,
    and sub-5ms hybrid search_task_docs citations
  - optimize_g1_design (surrogate WorldModelOptimizer & analytical HiGHS solver)
  - deliverable_guard (ToolCallValidator, A-B-A-B LoopStallBreaker)
  - MCP FastMCP/Pydantic request/input auto-wrap + spill-to-/tmp + read_file paging
  - DarkMatter dm_* physics solver execution through RoleAgent
  - Enhanced programmatic verification (ZIP, Excel data_only=True cached values,
    DXF, single-.docx parity, placeholders, expected paths)
  - Incremental deliverable checkpointing + Turn-0 -> Planner -> Worker -> Verifier loop
  - submission.yaml schema & fair-play compliance
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import zipfile

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


class LocalExecSession:
  """Minimal async Session executing real subprocesses in a local temp workdir."""

  def __init__(
      self,
      workdir: Path,
      instruction: str = "",
      *,
      time_left_sec: float | None = 3600.0,
      mcp_servers: list[dict] | None = None,
  ) -> None:
    self.session_id = "test_sess_v3"
    self.workdir = str(workdir)
    self.instruction = instruction
    self.limits = {"exec_timeout_sec": 600, "agent_timeout_sec": 21600}
    self.mcp_servers = list(mcp_servers or [])
    self.final_message = ""
    self.logs: list[str] = []
    self.usage_records: list[tuple[str, int, int, int]] = []
    self._time_left = time_left_sec

  def time_left(self) -> float | None:
    return self._time_left

  async def log(self, text: str) -> None:
    self.logs.append(text)

  async def usage(self, model: str, inp: int, out: int, cached: int = 0) -> None:
    self.usage_records.append((model, inp, out, cached))

  async def exec(self, command: str, timeout_sec: int = 120) -> dict:
    proc = subprocess.run(
        ["bash", "-c", command],
        cwd=self.workdir,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    return {
        "exit_code": proc.returncode,
        "output": f"{proc.stdout}{proc.stderr}",
        "timed_out": False,
        "truncated": False,
    }

  async def read_file(self, path: str) -> bytes:
    p = Path(path) if os.path.isabs(path) else Path(self.workdir) / path
    return p.read_bytes()

  async def write_file(
      self, path: str, content: str | bytes, append: bool = False
  ) -> int:
    p = Path(path) if os.path.isabs(path) else Path(self.workdir) / path
    p.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    mode = "ab" if append else "wb"
    with open(p, mode) as fh:
      fh.write(data)
    return p.stat().st_size


# ---------------------------------------------------------------------------
# 1. Isolated Imports & Resilient Capability Probe
# ---------------------------------------------------------------------------


def test_all_vendored_modules_import_cleanly():
  import cad_adapters
  import harbor_tools
  import harness
  import optimizer
  import pele_aither
  import physics_verifiers
  import serve
  import solvers
  import taskbridge
  import verifier

  assert callable(harness.solve)
  assert callable(serve.main)
  assert callable(harbor_tools.probe_container_toolchain)
  assert callable(optimizer.solve_problem)
  assert callable(verifier.verify_problem)
  assert callable(cad_adapters.parse_dxf_artifact)
  assert callable(physics_verifiers.check_structural_aisc_aci)
  assert hasattr(pele_aither, "RevolvingDoorContextPipeline")
  assert hasattr(pele_aither, "TaskDocIndex")
  assert hasattr(pele_aither, "WorldModelOptimizer")
  assert hasattr(pele_aither, "ToolCallValidator")
  assert hasattr(pele_aither, "LoopStallBreaker")
  assert len(solvers.get_dm_tool_schemas()) == 5
  assert hasattr(taskbridge, "Session")


def test_probe_container_capabilities_resilient_fallback(monkeypatch, tmp_path):
  import harbor_tools
  import harness

  async def _boom(_session):
    raise RuntimeError("simulated probe crash")

  monkeypatch.setattr(harbor_tools, "probe_container_toolchain", _boom)
  sess = LocalExecSession(tmp_path)
  caps = asyncio.run(harness._probe_container_cad_fem_capabilities(sess))
  assert caps["scope"] == "fallback"
  assert caps["has_freecad"] is False
  assert any("degraded gracefully" in line for line in sess.logs)
  summary = harness._format_toolchain_summary(caps)
  assert "Container CAD/FEM/GIS capabilities:" in summary


# ---------------------------------------------------------------------------
# 2. Reasoning Effort & Model-Family Compliance (`docs/models.md`)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "model_name,expected_effort,expected_out_cap",
    [
        ("gemini-4-neon", "xhigh", 65536),
        ("gemini-4-hydrogen", "xhigh", 65536),
        ("gemini-helium", "xhigh", 65536),
        ("gemini-4-argon", "high", 65536),
        ("gemini-4-carbon", "high", 65536),
        ("claude-opus-5-5", "max", 32000),
        ("glm-5.2", "max", 32000),
        ("gpt-oss-120b", "high", 32000),
        ("aitherzeal-35b", "", 8192),
        ("qwen3.5-coder", "", 6144),
        ("deepseek-v4-flash", "", 8192),
    ],
)
def test_model_family_effort_and_token_profiles(
    monkeypatch, model_name, expected_effort, expected_out_cap
):
  import harness

  monkeypatch.delenv("REASONING_EFFORT", raising=False)
  monkeypatch.setenv("MAX_OUTPUT_TOKENS", "65536")
  monkeypatch.setenv("COMPACT_AT_TOKENS", "300000")

  assert harness._runtime_effort(model_name) == expected_effort
  ctx, compact, out_cap = harness._model_token_profile(model_name)
  assert out_cap == expected_out_cap
  if model_name.startswith(("gemini-4-", "gemini-helium")):
    assert ctx == 1_048_576
    assert compact == 300_000


def test_claude_opus_5_5_strict_compliance_and_cache_control():
  import harness

  msgs = [
      {"role": "system", "content": "System rules"},
      {"role": "user", "content": "Turn 1"},
      {
          "role": "user",
          "content": [{"type": "text", "text": "Multimodal newest"}],
      },
  ]
  kwargs = harness.build_completion_kwargs(
      model="claude-opus-5-5",
      messages=msgs,
      tools=harness.READ_ONLY_TOOLS,
      tool_choice="required",  # Forbidden for Claude Opus 5.5 -> must clamp!
      sampling={
          "temperature": 0.5,
          "top_p": 0.9,
          "top_k": 40,
          "presence_penalty": 0.2,
      },
      effort={"reasoning_effort": "max", "budget_tokens": 10000},
      token_limit_key="max_completion_tokens",
      max_output=32000,
  )
  for forbidden in (
      "temperature",
      "top_p",
      "top_k",
      "budget_tokens",
      "presence_penalty",
      "frequency_penalty",
  ):
    assert forbidden not in kwargs
  assert kwargs["tool_choice"] == "auto"
  assert kwargs["max_completion_tokens"] == 32000
  # System message and newest multimodal message both marked ephemeral
  sys_c = kwargs["messages"][0]["content"]
  assert isinstance(sys_c, list) and sys_c[0]["cache_control"] == {"type": "ephemeral"}
  last_c = kwargs["messages"][-1]["content"]
  assert isinstance(last_c, list) and last_c[-1]["cache_control"] == {"type": "ephemeral"}
  # Original message list was not mutated
  assert isinstance(msgs[0]["content"], str)
  assert "cache_control" not in msgs[-1]["content"][-1]


def test_local_sampling_preserved():
  import harness

  assert harness._model_sampling_kwargs("aitherzeal-35b") == {
      "temperature": 0.2,
      "presence_penalty": 1.0,
  }
  assert harness._model_sampling_kwargs("deepseek-v4") == {
      "temperature": 0.7,
      "presence_penalty": 0.0,
  }
  assert harness._model_sampling_kwargs("gemini-4-neon") == {}
  assert harness._model_sampling_kwargs("claude-opus-5-5") == {}


def test_drop_effort_steps_down_xhigh_to_high_first(tmp_path):
  import harness

  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  assert agent.effort == {"reasoning_effort": "xhigh"}
  assert agent.drop_effort("invalid reasoning_effort: xhigh not supported") is True
  assert agent.effort == {"reasoning_effort": "high"}
  assert agent.drop_effort("unknown field reasoning_effort") is True
  assert agent.effort == {}
  assert agent.drop_effort("unknown field reasoning_effort") is False


# ---------------------------------------------------------------------------
# 3. P2 Revolving-Door Context Budget (Pinned Streams Never Lost)
# ---------------------------------------------------------------------------


def test_p2_pinned_constraints_and_deliverables_survive_compaction(tmp_path):
  import harness

  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  agent.init_messages(
      harness.WORKER_PROMPT,
      "Design a beam.",
      hard_constraints=["Factor of safety >= 2.0", "Deflection <= L/360"],
      deliverable_checklist=["output/submission.zip", "output/calc_book.xlsx"],
  )
  agent.p2_context.add(
      "world_model_state", "Best: G=1, s=0.942, params=(b=0.25, h=0.45)", priority=2.0
  )
  # Flood tool history so compaction triggers
  for i in range(18):
    agent.messages.append({"role": "assistant", "content": f"Step {i}"})
    agent.messages.append({
        "role": "tool",
        "tool_call_id": f"c_{i}",
        "content": ("X" * 1500) + f" result_{i}",
    })

  async def _fake_stream(_msgs, _tc, _res, _head=None):
    r = harness.Reply()
    r.text = "Compacted summary of steps 0..12."
    r.finish = "stop"
    return r

  agent.stream = _fake_stream  # type: ignore[method-assign]
  compacted = asyncio.run(agent.compact(force=True))
  assert compacted is True
  sys_prompt = agent.messages[0]["content"]
  assert "Factor of safety >= 2.0" in sys_prompt
  assert "Deflection <= L/360" in sys_prompt
  assert "output/submission.zip" in sys_prompt
  assert "output/calc_book.xlsx" in sys_prompt


# ---------------------------------------------------------------------------
# 4. Turn-0 Auto-Intake + Hybrid search_task_docs (Forbidden Dirs Excluded)
# ---------------------------------------------------------------------------


def test_turn0_auto_intake_and_search_task_docs(tmp_path):
  import harness

  (tmp_path / "docs").mkdir()
  (tmp_path / "docs" / "design_spec.md").write_text(
      "# Structural Spec\nAllowable bending stress Fb = 240 MPa.\n"
      "Minimum concrete cover shall be 50 mm per ACI 318.\n",
      encoding="utf-8",
  )
  (tmp_path / "docs" / "legacy_table.xls").write_bytes(b"fake xls")
  # Low-text PDF -> flagged as SCANNED_PDF
  (tmp_path / "docs" / "scanned_plan.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
  # Forbidden directories that MUST NEVER be indexed
  (tmp_path / "artifacts").mkdir()
  (tmp_path / "artifacts" / "leak.md").write_text("SECRET_ARTIFACT_TOKEN_999")
  (tmp_path / "grader").mkdir()
  (tmp_path / "grader" / "test_eval.py").write_text("SECRET_GRADER_TOKEN_888 = 1")

  instruction = (
      "Deliver output/submission.zip and output/calc_book.xlsx.\n"
      "- Concrete cover must be >= 50 mm.\n"
      "- Zero placeholders allowed.\n"
  )
  sess = LocalExecSession(tmp_path, instruction=instruction)
  intake = asyncio.run(harness.turn0_auto_intake(sess, {}))

  assert intake.chunks_indexed >= 1
  assert "docs/design_spec.md" in intake.workspace_files
  assert not any("artifacts/" in f or "grader/" in f for f in intake.workspace_files)
  assert "docs/scanned_plan.pdf" in intake.scanned_pdfs
  assert "docs/legacy_table.xls" in intake.legacy_xls
  assert "output/submission.zip" in intake.deliverable_paths
  assert "output/calc_book.xlsx" in intake.deliverable_paths
  assert "SCANNED_PDF" in intake.pinned_contract
  assert "LEGACY_XLS" in intake.pinned_contract

  # Query via RoleAgent.search_task_docs
  agent = harness.RoleAgent(sess, None, "gemini-4-neon", doc_index=intake.doc_index)  # type: ignore[arg-type]
  hit_text = asyncio.run(agent.search_task_docs("concrete cover ACI 318"))
  assert "docs/design_spec.md:L1-" in hit_text
  assert "50 mm" in hit_text
  # Confirm forbidden secrets are completely absent from the index
  leak_hit = asyncio.run(agent.search_task_docs("SECRET_ARTIFACT_TOKEN_999 SECRET_GRADER_TOKEN_888"))
  assert "SECRET_ARTIFACT_TOKEN_999" not in leak_hit
  assert "SECRET_GRADER_TOKEN_888" not in leak_hit


# ---------------------------------------------------------------------------
# 5. optimize_g1_design (Surrogate & Analytical) + DarkMatter dm_* Solvers
# ---------------------------------------------------------------------------


def test_optimize_g1_design_surrogate_and_analytical(tmp_path):
  import harness

  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]

  # 5a. Analytical mode (LP via HiGHS)
  ana_raw = asyncio.run(
      agent.run_tool(
          "optimize_g1_design",
          {
              "mode": "analytical",
              "spec": {
                  "var_names": ["x1", "x2"],
                  "sense": "min",
                  "c": [1.0, 2.0],
                  "A_ub": [[-1.0, -1.0]],
                  "b_ub": [-4.0],
                  "bounds": [[1.0, 10.0], [1.0, 10.0]],
                  "certified_bound": 5.0,
                  "O_naive": 0.5,
              },
          },
      )
  )
  ana = json.loads(ana_raw)
  assert ana["G"] == 1
  assert ana["s"] >= 0.99

  # 5b. Surrogate mode (WorldModelOptimizer targeting s = 0.4*p + 0.6*G*O')
  init_raw = asyncio.run(
      agent.run_tool(
          "optimize_g1_design",
          {
              "mode": "surrogate",
              "action": "init",
              "problem_id": "beam",
              "param_names": ["b", "h"],
              "bounds": [[0.1, 1.0], [0.2, 1.0]],
              "sense": "min",
              "o_naive": 1.0,
              "o_target": 0.1,
              "surrogate_backend": "rbf",
          },
      )
  )
  assert json.loads(init_raw)["ok"] is True

  for b, h in [(0.3, 0.4), (0.4, 0.5), (0.2, 0.6), (0.5, 0.5), (0.35, 0.55)]:
    obs_raw = asyncio.run(
        agent.run_tool(
            "optimize_g1_design",
            {
                "mode": "surrogate",
                "action": "observe",
                "problem_id": "beam",
                "params": {"b": b, "h": h},
                "constraints": {"section_modulus": b * h * h - 0.06},
                "objective": b * h,
            },
        )
    )
    assert json.loads(obs_raw)["ok"] is True

  prop_raw = asyncio.run(
      agent.run_tool(
          "optimize_g1_design",
          {
              "mode": "surrogate",
              "action": "propose",
              "problem_id": "beam",
              "maxiter": 15,
          },
      )
  )
  prop = json.loads(prop_raw)
  assert prop["ok"] is True
  assert set(prop["proposed_params"].keys()) == {"b", "h"}
  assert prop["best_observed"]["G"] == 1
  assert len(agent.p2_context.entries("world_model_state")) >= 1


def test_darkmatter_solvers_wired_into_role_agent(tmp_path):
  import harness

  sess = LocalExecSession(tmp_path)
  worker = harness.RoleAgent(sess, None, "gemini-4-neon", read_only=False)  # type: ignore[arg-type]
  tool_names = {t["function"]["name"] for t in worker.tools}
  assert {
      "dm_solve_truss",
      "dm_solve_frame3d",
      "dm_solve_circuit",
      "dm_solve_thermal",
      "dm_check_voxel_clearance",
  }.issubset(tool_names)

  # Execute real MNA DC voltage divider via RoleAgent.run_tool
  circ_raw = asyncio.run(
      worker.run_tool(
          "dm_solve_circuit",
          {
              "analysis": "dc",
              "elements": [
                  {"id": "V1", "type": "V", "nPos": "in", "nNeg": "0", "value": 10.0},
                  {"id": "R1", "type": "R", "nPos": "in", "nNeg": "out", "value": 1000.0},
                  {"id": "R2", "type": "R", "nPos": "out", "nNeg": "0", "value": 1000.0},
              ],
          },
      )
  )
  circ = json.loads(circ_raw)
  assert circ["ok"] is True
  assert abs(circ["voltages"]["out"] - 5.0) < 1e-6


# ---------------------------------------------------------------------------
# 6. deliverable_guard (ToolCallValidator + LoopStallBreaker) + MCP Wrapper
# ---------------------------------------------------------------------------


def test_tool_validator_rejects_invalid_args_and_nan(tmp_path):
  import harness

  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  # Missing required 'command'
  err1 = asyncio.run(agent.run_tool("bash", {}))
  assert "tool validation failed" in err1
  # Wrong type for timeout_sec
  err2 = asyncio.run(agent.run_tool("bash", {"command": "echo hi", "timeout_sec": "bad"}))
  assert "tool validation failed" in err2
  # Non-finite float
  err3 = asyncio.run(
      agent.run_tool("check_ifc_clashes", {"ifc_path": "a.ifc", "tolerance_mm": float("nan")})
  )
  assert "tool validation failed" in err3


def test_mcp_pydantic_wrapper_auto_wrap_and_retry(tmp_path):
  import harness

  class FakeMCPServer:
    name = "wiki"
    def __init__(self):
      self.seen_calls = []

    async def call(self, tool_name, arguments):
      self.seen_calls.append((tool_name, arguments))
      if "request" not in arguments:
        return "error: Validation error: request: Missing required argument"
      return json.dumps({"ok": True, "echo": arguments["request"]})

  srv = FakeMCPServer()
  schema = {
      "name": "search_pages",
      "inputSchema": {
          "type": "object",
          "required": ["request"],
          "properties": {"request": {"type": "object", "properties": {"query": {"type": "string"}}}},
      },
  }
  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(
      sess,
      None,  # type: ignore[arg-type]
      "gemini-4-neon",
      mcp={"wiki__search_pages": (srv, schema)},  # type: ignore[dict-item]
  )
  out = asyncio.run(agent.run_tool("wiki__search_pages", {"query": "spillway"}))
  parsed = json.loads(out)
  assert parsed["ok"] is True
  assert parsed["echo"] == {"query": "spillway"}
  assert srv.seen_calls == [("search_pages", {"request": {"query": "spillway"}})]


def test_read_file_paging_and_oversized_spill(tmp_path):
  import harness

  (tmp_path / "sample.txt").write_text(
      "\n".join(f"line_{i}" for i in range(1, 21)), encoding="utf-8"
  )
  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  paged = asyncio.run(agent.run_tool("read_file", {"path": "sample.txt", "offset": 5, "limit": 3}))
  assert "5: line_5" in paged
  assert "7: line_7" in paged
  assert "8: line_8" not in paged

  # Test spill-to-/tmp on oversized bash output
  big_out = asyncio.run(
      agent.run_tool("bash", {"command": "python3 -c \"print('A' * 35000)\""})
  )
  assert "FULL OUTPUT" in big_out
  assert "/tmp/pele_tool_out_bash_" in big_out


def test_read_image_crop_png(tmp_path):
  from PIL import Image
  import harness

  img_path = tmp_path / "plan.png"
  Image.new("RGB", (200, 100), color=(10, 20, 30)).save(img_path)
  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  res = asyncio.run(agent.read_image("plan.png", crop="0,0,0.5,0.5"))
  assert isinstance(res, list)
  assert "100x50px" in res[0]["text"]
  assert res[1]["type"] == "image_url"


# ---------------------------------------------------------------------------
# 7. Programmatic Verification (Excel data_only=True, ZIP, DXF, Single-DOCX)
# ---------------------------------------------------------------------------


def test_programmatic_verification_catches_excel_uncached_and_dup_docx(tmp_path):
  import openpyxl
  import harness

  out_dir = tmp_path / "output"
  out_dir.mkdir()

  # 1) Create an .xlsx with an uncached formula cell (openpyxl leaves cached value=None)
  wb = openpyxl.Workbook()
  ws = wb.active
  ws["A1"] = 10
  ws["A2"] = "=A1*2"
  wb.save(out_dir / "calc_book.xlsx")

  # 2) Create duplicate .docx files (violates single-docx parity)
  docx_xml = (
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
      "<w:body><w:p><w:r><w:t>Pending TBD value</w:t></w:r></w:p></w:body></w:document>"
  )
  for name in ("report_final.docx", "report_draft.docx"):
    with zipfile.ZipFile(out_dir / name, "w") as zf:
      zf.writestr("word/document.xml", docx_xml)

  sess = LocalExecSession(tmp_path)
  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "rubric_audit_memo",
          "Produce output/report_final.docx and output/calc_book.xlsx",
          expected_deliverables=["output/report_final.docx", "output/calc_book.xlsx", "output/missing.pdf"],
      )
  )
  assert rep["ok"] is False
  joined = "\n".join(rep["errors"])
  assert "None cached value under openpyxl data_only=True" in joined
  assert "single-docx parity violation" in joined
  assert "placeholder/NaN token found in docx text" in joined
  assert "missing or empty expected deliverable: output/missing.pdf" in joined


def test_programmatic_verification_passes_clean_zip_and_dxf(tmp_path):
  import harness

  out_dir = tmp_path / "output"
  out_dir.mkdir()
  dxf_body = "0\nSECTION\n2\nENTITIES\n0\nTEXT\n1\nZONE A\n0\nENDSEC\n0\nEOF\n"
  with zipfile.ZipFile(out_dir / "submission.zip", "w") as zf:
    zf.writestr("design_basis.md", "# Design Basis\nAll hard constraints satisfied with G=1.\n")
    zf.writestr("plan.dxf", dxf_body)
    zf.writestr("summary.json", json.dumps({"G": 1, "safety_factor": 2.4}))

  sess = LocalExecSession(tmp_path)
  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "design_package_zip",
          "Deliver output/submission.zip",
          expected_deliverables=["output/submission.zip"],
      )
  )
  assert rep["ok"] is True, rep["errors"]


# ---------------------------------------------------------------------------
# 8. End-to-End Multi-Stage Loop + Offline Deterministic Mode + Compliance
# ---------------------------------------------------------------------------


def test_offline_deterministic_mode(monkeypatch, tmp_path):
  import harness

  monkeypatch.delenv("MODEL_NAME", raising=False)
  monkeypatch.delenv("MODEL_BASE_URL", raising=False)
  monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
  sess = LocalExecSession(tmp_path, instruction="Minimize linear cost.")
  res = asyncio.run(harness.solve(sess))
  data = json.loads(res)
  assert data["mode"] == "offline_deterministic"
  assert data["G"] == 1
  assert data["s"] > 0.8


def test_end_to_end_turn0_planner_worker_verifier_loop(monkeypatch, tmp_path):
  import harness

  (tmp_path / "spec.md").write_text("Target path: output/result.json. Minimum margin >= 1.5.\n")
  sess = LocalExecSession(
      tmp_path,
      instruction="Write output/result.json with verified margin >= 1.5.",
  )
  monkeypatch.setenv("MODEL_NAME", "gemini-4-neon")
  monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1/v1")
  monkeypatch.setenv("OPENAI_API_KEY", "test-key")

  # Scripted mock streaming client covering Planner -> Worker (search + write + verify) -> Verifier (PASS)
  turn_scripts = [
      # Planner turn 1: search_task_docs
      (
          "",
          [{"index": 0, "id": "p1", "name": "search_task_docs", "arguments": json.dumps({"query": "margin"})}],
      ),
      # Planner turn 2: plan text
      ("Plan: write output/result.json with margin >= 1.5.", []),
      # Worker turn 1: write_file to output/result.json
      (
          "",
          [{
              "index": 0,
              "id": "w1",
              "name": "write_file",
              "arguments": json.dumps({
                  "path": "output/result.json",
                  "content": json.dumps({"margin": 2.0, "G": 1}),
              }),
          }],
      ),
      # Worker turn 2: verify_deliverables
      (
          "",
          [{"index": 0, "id": "w2", "name": "verify_deliverables", "arguments": "{}"}],
      ),
      # Worker turn 3: summary
      ("Wrote output/result.json with margin=2.0 and G=1.", []),
      # Verifier turn 1: read_file
      (
          "",
          [{"index": 0, "id": "v1", "name": "read_file", "arguments": json.dumps({"path": "output/result.json"})}],
      ),
      # Verifier turn 2: PASS
      ("PASS", []),
  ]
  call_idx = {"n": 0}

  async def _fake_stream(self, _messages, _tool_choice, _reserve, _head=None):
    i = call_idx["n"]
    call_idx["n"] += 1
    text, calls = turn_scripts[i]
    r = harness.Reply()
    r.text = text
    r.finish = "tool_calls" if calls else "stop"
    for idx, c in enumerate(calls):
      r.calls[idx] = {
          "id": c["id"],
          "name": c["name"],
          "arguments": c["arguments"],
          "extra": {},
          "function_extra": {},
      }
    return r

  class _DummyClient:
    async def close(self):
      return None

  monkeypatch.setattr(harness, "create_async_client", lambda: _DummyClient())
  monkeypatch.setattr(harness.RoleAgent, "stream", _fake_stream)

  final = asyncio.run(harness.solve(sess))
  assert "output/result.json" in final
  assert (tmp_path / "output" / "result.json").is_file()
  assert any('"event": "turn0_intake"' in line for line in sess.logs)
  assert call_idx["n"] == len(turn_scripts)


def test_submission_yaml_and_fair_play_compliance():
  raw = (REPO_ROOT / "submission.yaml").read_bytes()
  assert len(raw) < 16 * 1024
  cfg = yaml.safe_load(raw.decode("utf-8"))
  assert set(cfg.keys()).issubset({"name", "model_api", "install", "serve", "env"})
  assert cfg["model_api"].startswith("google-cloud/")
  assert "/opt/harness/venv" in cfg["install"]
  assert "{src}/serve.py" in cfg["serve"]
  forbidden_env = {
      "PORT", "HOME", "USER", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
      "NO_PROXY", "MODEL_API", "MODEL_NAME", "MODEL_BASE_URL", "MODEL_API_KEY",
      "OPENAI_BASE_URL", "OPENAI_API_KEY",
  }
  assert not (set((cfg.get("env") or {}).keys()) & forbidden_env)

  # Fair-play static check: zero hardcoded task IDs or grader script names in harness.py
  harness_src = (REPO_ROOT / "harness.py").read_text("utf-8")
  for banned in (
      "paper_score",
      "diaphragm_plan.dxf",
      "roof_deck_plan.dxf",
      "ct_schedule",
      "emergency-spillway-check",
      "permission-to-operate-memo",
      "mv-conveyance-study",
      "data-hall-device-takeoff",
      "backfeed-energization-reply",
      "division-26-specifications",
      "wind-diaphragm-shear",
      "seismic-diaphragm-shear",
      "cooling-water-flush-plan",
      "lv-cable-sizing",
      "roof-deck-design",
      "solar-supplemental-review",
  ):
    assert banned not in harness_src


def test_all_tool_schemas_vertex_gemini_claude_safe():
  """Every array schema must declare 'items' and avoid anyOf/oneOf/allOf/$ref."""
  import harness

  forbidden_keys = {"anyOf", "oneOf", "allOf", "$ref"}

  def _walk(node, path):
    if isinstance(node, dict):
      bad = forbidden_keys & set(node.keys())
      assert not bad, f"{path}: forbidden schema keys {bad}"
      if node.get("type") == "array":
        assert "items" in node and isinstance(node["items"], dict), (
            f"{path}: array schema missing 'items' (Vertex/Gemini 400 error)"
        )
      for k, v in node.items():
        _walk(v, f"{path}.{k}")
    elif isinstance(node, list):
      for idx, item in enumerate(node):
        _walk(item, f"{path}[{idx}]")

  all_tools = (
      list(harness.CORE_TOOLS)
      + list(harness.MCP_DISCOVERY_TOOLS)
      + list(harness._load_dm_solver_tools())
  )
  assert len(all_tools) >= 15
  for tool in all_tools:
    fn = tool["function"]
    _walk(fn["parameters"], fn["name"])


def test_mcp_retry_regex_handles_ungrouped_field_required_safely(tmp_path):
  import harness

  class ErrMCPServer:
    name = "app"
    async def call(self, _tool_name, _arguments):
      return "error: field required (some_other_field)"

  srv = ErrMCPServer()
  schema = {"name": "do_thing", "inputSchema": {"type": "object", "properties": {}}}
  sess = LocalExecSession(tmp_path)
  agent = harness.RoleAgent(
      sess,
      None,  # type: ignore[arg-type]
      "gemini-4-neon",
      mcp={"app__do_thing": (srv, schema)},  # type: ignore[dict-item]
  )
  out = asyncio.run(agent.run_tool("app__do_thing", {}))
  assert "error: field required" in out


# ---------------------------------------------------------------------------
# 9. R3 Spec Upgrades: /filesystem/ & /app/files/ paths, Pre-Finish Flush,
#    .odt/.ods guard, quantitative digest, cancel safety, optimizer safety_eps
# ---------------------------------------------------------------------------


def test_filesystem_and_app_files_deliverable_path_tracking(tmp_path):
  import harness

  instruction = (
      "Deliver the technical memorandum at /filesystem/engineering_memo.docx "
      "and the spatial model at /app/files/output/model.ifc plus /app/files/calc.xlsx.\n"
  )
  paths = harness._extract_deliverable_paths(instruction)
  assert "/filesystem/engineering_memo.docx" in paths
  assert "files/output/model.ifc" in paths
  assert "files/calc.xlsx" in paths

  sess = LocalExecSession(tmp_path, instruction=instruction)
  agent = harness.RoleAgent(
      sess,
      None,  # type: ignore[arg-type]
      "gemini-4-neon",
      expected_deliverables=paths,
  )
  hint = agent._target_path_hint()
  assert "/filesystem/engineering_memo.docx" in hint
  assert "files/output/model.ifc" in hint
  assert agent._is_workspace_write("bash", {"command": "cp /tmp/a.docx /filesystem/engineering_memo.docx"}) is True
  assert agent._is_workspace_write("bash", {"command": "cp /tmp/a.py /tmp/b.py"}) is False

  # Confirm missing_expected checks /filesystem/ and files/ targets (not just output/)
  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "rubric_audit_memo",
          instruction,
          expected_deliverables=paths,
      )
  )
  assert rep["ok"] is False
  assert "/filesystem/engineering_memo.docx" in rep["missing_expected"]
  assert "files/output/model.ifc" in rep["missing_expected"]
  assert "files/calc.xlsx" in rep["missing_expected"]


def test_finish_two_phase_flush_keeps_full_tools_and_rescues_tmp_file(tmp_path):
  import harness

  tmp_src = tmp_path / "staged.json"
  tmp_src.write_text(json.dumps({"G": 1, "margin": 2.5}), encoding="utf-8")
  sess = LocalExecSession(
      tmp_path,
      instruction="Write output/final_design.json",
      time_left_sec=120.0,
  )
  agent = harness.RoleAgent(
      sess,
      None,  # type: ignore[arg-type]
      "gemini-4-neon",
      read_only=False,
      expected_deliverables=["output/final_design.json"],
  )
  agent.init_messages(harness.WORKER_PROMPT, "Write output/final_design.json")
  initial_tool_count = len(agent.tools)
  seen_tool_choices: list[str] = []
  seen_tool_counts: list[int] = []

  script = [
      # Flush turn 1: writes output/final_design.json using full self.tools + tool_choice="auto"
      (
          "",
          [{
              "id": "flush_1",
              "name": "write_file",
              "arguments": json.dumps({
                  "path": "output/final_design.json",
                  "content": json.dumps({"G": 1, "margin": 2.5}),
              }),
          }],
      ),
      # Flush turn 2: replies with summary and stops
      ("Flushed output/final_design.json with G=1 and margin=2.5.", []),
  ]
  idx = {"n": 0}

  async def _fake_stream(self, _messages, tool_choice, _reserve, _head=None):
    seen_tool_choices.append(tool_choice)
    seen_tool_counts.append(len(self.tools))
    i = idx["n"]
    idx["n"] += 1
    text, calls = script[i]
    r = harness.Reply()
    r.text = text
    r.finish = "tool_calls" if calls else "stop"
    for k, c in enumerate(calls):
      r.calls[k] = {
          "id": c["id"],
          "name": c["name"],
          "arguments": c["arguments"],
          "extra": {},
          "function_extra": {},
      }
    return r

  agent.stream = _fake_stream.__get__(agent, harness.RoleAgent)  # type: ignore[method-assign]
  summary = asyncio.run(agent.finish("Time is up for this step.", final=True))
  assert "output/final_design.json" in summary
  assert (tmp_path / "output" / "final_design.json").is_file()
  assert seen_tool_choices == ["auto", "auto"]
  # Full self.tools preserved across flush (never strips schemas referenced in history!)
  assert seen_tool_counts == [initial_tool_count, initial_tool_count]


def test_programmatic_verification_rejects_odt_ods_and_extracts_quant_digest(tmp_path):
  import harness

  out_dir = tmp_path / "output"
  out_dir.mkdir()
  (out_dir / "bad_report.odt").write_bytes(b"PK\x03\x04fake")
  (out_dir / "metrics.json").write_text(json.dumps({"total_cost": 12500.0, "G": 1}), encoding="utf-8")
  (out_dir / "schedule.csv").write_text("item,qty,cost\nA,2,5000\nTOTAL,2,12500\n", encoding="utf-8")

  sess = LocalExecSession(tmp_path)
  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess, "design_package_zip", "Deliver output/metrics.json"
      )
  )
  assert rep["ok"] is False
  assert any("unsupported OpenDocument deliverable format .odt" in e for e in rep["errors"])
  digest_blob = "\n".join(rep["quant_digest"])
  assert "12500.0" in digest_blob
  assert "schedule.csv" in digest_blob


def test_optimizer_safety_eps_margin_buffer():
  import optimizer

  spec = {
      "var_names": ["A1", "A2"],
      "sense": "min",
      "c": [1.0, 1.2],
      "A_ub": [[-1.0, 0.0], [0.0, -1.0], [-1.0, -1.0]],
      "b_ub": [-2.0, -1.5, -4.0],
      "bounds": [(1.0, 10.0), (1.0, 10.0)],
      "certified_bound": 4.30,
      "O_naive": 0.50,
  }
  res_buf = optimizer.solve_problem(spec, safety_eps=1e-3)
  assert res_buf.verification.G == 1
  assert res_buf.verification.min_margin >= 1e-3 - 1e-6
  assert "_buffered" in res_buf.method


def test_check_ifc_clashes_bvh_coplanar_stacked_mep_and_overhead_fixture(tmp_path):
  """Verifies check_ifc_clashes catches BVH/coplanar 0.0mm touches, under-floor stacked MEP <300mm, and overhead fixtures <2600mm."""
  import harness

  # Build a lightweight mock ifcopenshell package inside tmp_path so the REAL embedded
  # check_ifc_clashes script runs end-to-end with exact geometry boxes in meters.
  import sys as _sys

  pkg = tmp_path / "ifcopenshell"
  pkg.mkdir()
  (pkg / "__init__.py").write_text(
      """
class _Elem:
    def __init__(self, eid, etype, name, box_m):
        self._id = eid
        self._type = etype
        self.Name = name
        self.ObjectType = name
        self.Representation = True
        self._box_m = box_m
    def id(self): return self._id
    def is_a(self): return self._type

class _Model:
    def __init__(self, elems):
        self._elems = elems
    def by_type(self, _t):
        return list(self._elems)

def open(_path):
    return _Model([
        # Two flush touching background solids at y = 0.0 (0.0 mm coplanar face-touch -> BVH clash!)
        _Elem(1, "IfcWall", "SouthWall", (0.0, -0.2, -0.5, 10.0, 0.0, 4.0)),
        _Elem(2, "IfcSlab", "AccessFloor", (0.0, 0.0, -0.05, 10.0, 21.0, 0.0)),
        # Floor-mounted equipment sitting on floor z=[0, 2.2] (must NOT trigger overhead fixture violation!)
        _Elem(3, "IfcUnitaryEquipment", "CRAH-01", (2.0, 1.0, 0.0, 3.0, 2.0, 2.2)),
        # Under-floor CHW pipe z=[-0.607, -0.493] and cable tray z=[-0.334, -0.080] -> 159 mm vertical gap (< 300 mm!)
        _Elem(4, "IfcPipeSegment", "CHW-Underfloor", (4.0, 4.0, -0.607, 8.0, 4.2, -0.493)),
        _Elem(5, "IfcCableCarrierSegment", "Tray-Underfloor", (4.0, 3.9, -0.334, 8.0, 4.3, -0.080)),
        # Overhead sprinkler head suspended below 2600 mm AFF: z=[1.890, 2.000]
        _Elem(6, "IfcFireSuppressionTerminal", "Sprinkler-Low", (6.0, 6.0, 1.890, 6.1, 6.1, 2.000)),
    ])
""",
      encoding="utf-8",
  )
  (pkg / "validate.py").write_text(
      """
def json_logger():
    class _L:
        statements = []
    return _L()

def validate(_m, _lg, express_rules=True):
    return None
""",
      encoding="utf-8",
  )
  (pkg / "geom.py").write_text(
      """
class _Geom:
    def __init__(self, verts):
        self.verts = verts

class _Shape:
    def __init__(self, elem, verts):
        self.elem = elem
        self.geometry = _Geom(verts)

class _Clash:
    def __init__(self, a, b):
        self.a = a
        self.b = b
        self.clash_type = "collision"
        self.distance = 0.0

class settings:
    USE_WORLD_COORDS = "USE_WORLD_COORDS"
    def set(self, _k, _v): pass

def create_shape(_settings, elem):
    x0, y0, z0, x1, y1, z1 = elem._box_m
    return _Shape(elem, [x0, y0, z0, x1, y1, z1])

class tree:
    def __init__(self):
        self._shapes = {}
    def add_element(self, shape):
        self._shapes[shape.elem.id()] = shape.elem
    def clash_collision_many(self, elems_a, elems_b, allow_touching=False):
        out = []
        for i, a in enumerate(elems_a):
            for b in elems_b[i + 1:]:
                ax0, ay0, az0, ax1, ay1, az1 = a._box_m
                bx0, by0, bz0, bx1, by1, bz1 = b._box_m
                ox = min(ax1, bx1) - max(ax0, bx0)
                oy = min(ay1, by1) - max(ay0, by0)
                oz = min(az1, bz1) - max(az0, bz0)
                if not allow_touching and ox >= -1e-6 and oy >= -1e-6 and oz >= -1e-6:
                    out.append(_Clash(a, b))
        return out
""",
      encoding="utf-8",
  )
  ifc_file = tmp_path / "model.ifc"
  ifc_file.write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

  venv_bin = str(Path(_sys.executable).parent)

  class _MockIfcSession(LocalExecSession):
    async def exec(self, command: str, timeout_sec: int = 120) -> dict:
      env = dict(os.environ)
      env["PATH"] = f"{venv_bin}:{env.get('PATH', '')}"
      env["PYTHONPATH"] = str(tmp_path)
      proc = subprocess.run(
          ["bash", "-c", command],
          cwd=self.workdir,
          env=env,
          capture_output=True,
          text=True,
          timeout=timeout_sec,
          check=False,
      )
      return {
          "exit_code": proc.returncode,
          "output": f"{proc.stdout}{proc.stderr}",
          "timed_out": False,
          "truncated": False,
      }

  sess = _MockIfcSession(tmp_path)
  agent = harness.RoleAgent(sess, None, "gemini-4-neon")  # type: ignore[arg-type]
  raw = asyncio.run(agent.check_ifc_clashes("model.ifc"))
  # Strip leading "exit code 0\n" from bash() wrapper
  payload = json.loads(raw.split("\n", 1)[1])

  assert payload["bvh_available"] is True
  assert payload["bvh_clash_count"] >= 1
  assert payload["coplanar_touch_count"] >= 1
  assert any(
      "SouthWall" in c["a"] and "AccessFloor" in c["b"]
      for c in payload["top_coplanar_touches"]
  )
  rules = {v["rule"] for v in payload["top_code_violations"]}
  assert "tray_stack_headroom" in rules
  assert "clear_height_2600mm_overhead_fixture" in rules
  # Floor-mounted CRAH-01 at z=0 must NOT be flagged as an overhead fixture violation
  assert not any(
      v["rule"] == "clear_height_2600mm_overhead_fixture" and "CRAH-01" in v.get("elem", "")
      for v in payload["top_code_violations"]
  )


def test_deliverable_path_suffix_deduplication_and_verifier_prompts():
  """Verifies #56 P0/P1 fixes: suffix deduplication + interior-margin & independent-recompute prompts."""
  import harness
  import pele_aither

  # 1) Absolute path + redundant relative suffixes -> ONLY canonical absolute path retained
  prompt = (
      "Package everything into /filesystem/project_alpha/output/submission.zip. "
      "Ensure output/submission.zip contains design_basis.md; submission.zip must be <= 25 MB."
  )
  extracted = harness._extract_deliverable_paths(prompt, workdir="/filesystem")
  assert extracted == ["/filesystem/project_alpha/output/submission.zip"]

  # 2) Direct deduplication with mixed absolute/relative + distinct sibling files
  deduped = pele_aither.deduplicate_deliverable_paths(
      [
          "/filesystem/project_alpha/output/submission.zip",
          "output/submission.zip",
          "submission.zip",
          "/filesystem/project_alpha/output/calc_book.xlsx",
          "calc_book.xlsx",
          "FINAL_MESSAGE.md",
      ],
      workdir="/filesystem",
  )
  assert deduped == [
      "/filesystem/project_alpha/output/submission.zip",
      "/filesystem/project_alpha/output/calc_book.xlsx",
      "FINAL_MESSAGE.md",
  ]

  # 3) Prompt guardrails present for interior feasibility, independent recomputation,
  #    primary-source spot-check, and self-contained design_basis.md section
  assert "HIGH-RISK BOUNDARY" in harness.WORKER_PROMPT
  assert "HIGH-RISK BOUNDARY" in harness.VERIFIER_PROMPT
  assert "NO WORKER SCRIPT REUSE" in harness.VERIFIER_PROMPT
  assert "PRIMARY-SOURCE CLAUSE" in harness.VERIFIER_PROMPT
  assert "Governing Criteria, Discrepancy Resolutions & Key Design Decisions" in (
      harness.PROFILE_GUIDANCE["design_package_zip"]["worker"]
  )


def test_v32_preexisting_input_docx_excluded_and_mcp_app_grouping(tmp_path):
  """Verifies #62 fixes: pre-existing input .docx excluded from single-docx parity + app-prefix MCP inventory."""
  import harness

  docx_xml = (
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
      "<w:body><w:p><w:r><w:t>Clean memo body with zero placeholders.</w:t></w:r></w:p></w:body></w:document>"
  )
  # 1) Create 2 pre-existing input .docx files BEFORE Turn-0 intake (e.g. Meeting Notes)
  for in_name in ("input_meeting_1.docx", "input_meeting_2.docx"):
    with zipfile.ZipFile(tmp_path / in_name, "w") as zf:
      zf.writestr("word/document.xml", docx_xml)

  sess = LocalExecSession(tmp_path, instruction="Deliver output/Final_Memo.docx")
  intake = asyncio.run(harness.turn0_auto_intake(sess, {}))
  assert len(intake.initial_docx_paths) == 2

  # 2) Worker writes EXACTLY ONE new deliverable .docx
  out_dir = tmp_path / "output"
  out_dir.mkdir()
  with zipfile.ZipFile(out_dir / "Final_Memo.docx", "w") as zf:
    zf.writestr("word/document.xml", docx_xml)

  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "mcp_world_env",
          sess.instruction,
          expected_deliverables=["output/Final_Memo.docx"],
          initial_docx_paths=intake.initial_docx_paths,
      )
  )
  # Must PASS (pre-existing input .docx files must NOT trigger single-docx parity violation!)
  assert rep["ok"] is True, rep["errors"]

  # 3) Adding a second newly created draft .docx MUST still trigger single-docx parity violation
  with zipfile.ZipFile(out_dir / "Final_Memo_draft.docx", "w") as zf:
    zf.writestr("word/document.xml", docx_xml)
  rep_dup = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "mcp_world_env",
          sess.instruction,
          expected_deliverables=["output/Final_Memo.docx"],
          initial_docx_paths=intake.initial_docx_paths,
      )
  )
  assert rep_dup["ok"] is False
  assert any("single-docx parity violation" in e for e in rep_dup["errors"])

  # 4) Verify app-prefix grouping for single-server multi-app MCP catalog
  class _FakeSrv:
    name = "apps"

  srv = _FakeSrv()
  fake_mcp = {
      "apps__mail_list_emails": (srv, {"name": "mail_list_emails", "inputSchema": {}}),
      "apps__calendar_v2_list_events": (srv, {"name": "calendar_v2_list_events", "inputSchema": {}}),
      "apps__wiki_js_search_pages": (srv, {"name": "wiki_js_search_pages", "inputSchema": {}}),
      "apps__nextcloud_list_files": (srv, {"name": "nextcloud_list_files", "inputSchema": {}}),
      "apps__openproject_list_work_packages": (srv, {"name": "openproject_list_work_packages", "inputSchema": {}}),
  }
  inv = harness._format_mcp_inventory(fake_mcp)  # type: ignore[arg-type]
  for app_tag in ("mail(1)", "calendar_v2(1)", "wiki_js(1)", "nextcloud(1)", "openproject(1)"):
    assert app_tag in inv

  # 5) Verify negative-record & control-bypass guidance in both memo profiles
  for prof in ("mcp_world_env", "rubric_audit_memo"):
    assert "NEGATIVE-RECORD & LEGAL-AUTHORIZATION FINDINGS" in harness.PROFILE_GUIDANCE[prof]["worker"]
    assert "CONTROL-BYPASS CONSEQUENCES" in harness.PROFILE_GUIDANCE[prof]["worker"]


def test_v321_zip_member_bare_filename_filtering_and_verifier_contract_audit():
  """Verifies #72 v3.2.1 polish: bare zip-member filenames filtered when .zip present + verifier audit rule."""
  import harness
  import pele_aither

  prompt = (
      "Deliver /filesystem/pkg/output/submission.zip containing constraint_register.xlsx, "
      "design_basis.md, and plan.dxf. Also write FINAL_MESSAGE.md."
  )
  extracted = harness._extract_deliverable_paths(prompt, workdir="/filesystem")
  assert extracted == ["/filesystem/pkg/output/submission.zip", "FINAL_MESSAGE.md"]

  # Without a .zip deliverable, bare filenames are still retained
  no_zip = pele_aither.deduplicate_deliverable_paths(
      ["report.docx", "calc.xlsx", "FINAL_MESSAGE.md"], workdir="/filesystem"
  )
  assert no_zip == ["report.docx", "calc.xlsx", "FINAL_MESSAGE.md"]

  assert "PRIMARY-SOURCE CLAUSE" in harness.VERIFIER_PROMPT
  assert "pre-issuance vs post-issuance" in harness.VERIFIER_PROMPT
  # v3.2.2 exhaustive discrete Top-5 & knife-edge interior feasibility audit rules
  dp_worker = harness.PROFILE_GUIDANCE["design_package_zip"]["worker"]
  dp_ver = harness.PROFILE_GUIDANCE["design_package_zip"]["verifier"]
  assert "TOP-5 AUDIT" in dp_worker
  assert "KNIFE-EDGE MARGIN RULE" in dp_worker
  assert "top-5 candidate" in dp_ver
  assert "knife-edge interior feasibility" in dp_ver


def test_v33_shingles_zip_docx_pdf_xlsx_register_dxf_insunits_and_intake(tmp_path):
  """Verifies all #87/#88 PELE Harness v3.3 upgrades (P0-1 through P2-7)."""
  import io as _io
  import sys as _sys
  import openpyxl
  import harness

  # Ensure subprocess python3 resolves our venv Python (has openpyxl/pypdf/fitz/xlrd)
  venv_bin = str(Path(_sys.executable).parent)

  class _VenvExecSession(LocalExecSession):
    async def exec(self, command: str, timeout_sec: int = 120) -> dict:
      env = dict(os.environ)
      env["PATH"] = f"{venv_bin}:{env.get('PATH', '')}"
      proc = subprocess.run(
          ["bash", "-c", command],
          cwd=self.workdir,
          env=env,
          capture_output=True,
          text=True,
          timeout=timeout_sec,
          check=False,
      )
      return {
          "exit_code": proc.returncode,
          "output": f"{proc.stdout}{proc.stderr}",
          "timed_out": False,
          "truncated": False,
      }

  # --- P0-4: Turn-0 intake across .eml, .xml, and UTF-8 text-shaped non-ZIP .xlsx ---
  (tmp_path / "mail").mkdir()
  (tmp_path / "mail" / "cover.eml").write_text(
      "From: owner@example.com\nSubject: Backfeed Hold\n\nNo utility permit has been issued yet.\n",
      encoding="utf-8",
  )
  (tmp_path / "regs").mkdir()
  (tmp_path / "regs" / "ecfr_rule.xml").write_text(
      "<section><title>40 CFR Part 122</title><text>Zero unauthorized discharge permitted.</text></section>",
      encoding="utf-8",
  )
  (tmp_path / "exports").mkdir()
  (tmp_path / "exports" / "tsv_export.xlsx").write_text(
      "Tag\tRating_kVA\nTX-MAIN-01\t2500\n",
      encoding="utf-8",
  )

  # --- P0-1: Non-docs/ criteria .docx source for real 16-word shingle audit ---
  (tmp_path / "criteria").mkdir()
  verbatim_clause = (
      "All structural roof diaphragm connections shall resist factored wind uplift "
      "and seismic shear forces without exceeding allowable fastener capacities under ASCE"
  )
  src_docx_xml = (
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
      f"<w:body><w:p><w:r><w:t>{verbatim_clause}</w:t></w:r></w:p></w:body></w:document>"
  )
  with zipfile.ZipFile(tmp_path / "criteria" / "governing_criteria.docx", "w") as zf:
    zf.writestr("word/document.xml", src_docx_xml)

  sess = _VenvExecSession(tmp_path, instruction="Deliver output/submission.zip")
  intake = asyncio.run(harness.turn0_auto_intake(sess, {}))
  agent = harness.RoleAgent(sess, None, "gemini-4-neon", doc_index=intake.doc_index)  # type: ignore[arg-type]

  assert "mail/cover.eml" in asyncio.run(agent.search_task_docs("utility permit Backfeed Hold"))
  assert "regs/ecfr_rule.xml" in asyncio.run(agent.search_task_docs("40 CFR Part 122 unauthorized discharge"))
  assert "exports/tsv_export.xlsx" in asyncio.run(agent.search_task_docs("TX-MAIN-01 2500"))

  # --- P0-1 + P0-2 + P0-3 + P1-5: Build output/submission.zip exercising every audit ---
  out_dir = tmp_path / "output"
  out_dir.mkdir()

  # P0-2: .docx inside zip with guide-spec bracket remnant + 16-word verbatim overlap
  spec_docx_buf = _io.BytesIO()
  spec_docx_xml = (
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
      f"<w:body><w:p><w:r><w:t>[Insert Manufacturer Name] {verbatim_clause}</w:t></w:r></w:p></w:body></w:document>"
  )
  with zipfile.ZipFile(spec_docx_buf, "w") as dz:
    dz.writestr("word/document.xml", spec_docx_xml)

  # P0-3: .xlsx constraint register with duplicate row, superseded doc, and TBD placeholder
  reg_wb = openpyxl.Workbook()
  reg_ws = reg_wb.active
  reg_ws.title = "Constraint_Register"
  reg_ws.append(["Req_ID", "Authority", "Requirement"])
  reg_ws.append(["R-01", "Superseded Rev 0 Spec", "Max deflection L/240"])
  reg_ws.append(["R-01", "Superseded Rev 0 Spec", "Max deflection L/240"])
  reg_ws.append(["R-02", "ASCE 7-22", "Wind uplift factor TBD"])
  reg_buf = _io.BytesIO()
  reg_wb.save(reg_buf)

  # P1-5: plan DXF with $INSUNITS=6 (meters), 1 TEXT entity, and 3 closed LWPOLYLINEs
  dxf_plan = (
      "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n6\n0\nENDSEC\n"
      "0\nSECTION\n2\nENTITIES\n"
      "0\nTEXT\n8\nANNO\n1\nZONE 1\n"
      "0\nLWPOLYLINE\n8\nZONES\n70\n1\n"
      "0\nLWPOLYLINE\n8\nZONES\n70\n1\n"
      "0\nLWPOLYLINE\n8\nZONES\n70\n1\n"
      "0\nENDSEC\n0\nEOF\n"
  )

  with zipfile.ZipFile(out_dir / "submission.zip", "w") as zf:
    zf.writestr("design_basis.md", f"# Basis\n{verbatim_clause}\n")
    zf.writestr("specs/div_spec.docx", spec_docx_buf.getvalue())
    zf.writestr("calculations.pdf", b"NOT_A_VALID_PDF")
    zf.writestr("constraint_register.xlsx", reg_buf.getvalue())
    zf.writestr("roof_plan.dxf", dxf_plan)

  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "design_package_zip",
          sess.instruction,
          expected_deliverables=["output/submission.zip"],
          initial_docx_paths=intake.initial_docx_paths,
      )
  )
  assert rep["ok"] is False
  errs_blob = "\n".join(rep["errors"])
  warns_blob = "\n".join(rep["warnings"])
  digest_blob = "\n".join(rep["quant_digest"])

  # P0-1: Both .md and .docx shingle overlaps caught with source filename
  assert "submission.zip!design_basis.md: >=16-word verbatim quote overlap with criteria/governing_criteria.docx" in warns_blob
  assert "submission.zip!specs/div_spec.docx: >=16-word verbatim quote overlap with criteria/governing_criteria.docx" in warns_blob
  # P0-2: Guide-spec bracket remnant & bad PDF inside zip caught
  assert "unedited guide-spec bracket/blank remnant" in warns_blob
  assert "submission.zip!calculations.pdf: invalid PDF header" in errs_blob
  # P0-3: .xlsx constraint register placeholder, duplicate, and superseded citation caught
  assert "placeholder/NaN token found in register row" in errs_blob
  assert "duplicate data row(s) detected in constraint register" in warns_blob
  assert "cites superseded/cancelled/archive doc" in warns_blob
  # P1-5: DXF $INSUNITS=6 (meters) + low label warning + closed LWPOLYLINE count
  assert "$INSUNITS=6 (meters)" in digest_blob
  assert "LWPOLYLINE=3 closed / 0 open" in digest_blob
  assert "plan DXF has only 1 TEXT/MTEXT labels" in warns_blob

  # P1-6 & P2-7: Prompt gates verified
  dp_w = harness.PROFILE_GUIDANCE["design_package_zip"]["worker"]
  mcp_w = harness.PROFILE_GUIDANCE["mcp_world_env"]["worker"]
  assert "RASTER DRAWING TAKEOFF GATE" in dp_w
  assert "EQUILIBRIUM & MONOTONICITY GATE" in dp_w
  assert "MCP PAGINATION COMPLETENESS RULE" in mcp_w


def test_v34_register_recall_uncovered_sources_profile_precedence_and_tight_margin(tmp_path):
  """Verifies all #148/#149 PELE Harness v3.4 upgrades (P0-1 through P1-5)."""
  import io as _io
  import sys as _sys
  import openpyxl
  import harness

  # --- P0-2a: classify_task_profile precedence (MCP server + .dxf -> mcp_world_env, NOT design_package_zip!) ---
  prof_mcp_dxf = harness.classify_task_profile(
      "Review the vendor submittal drawing plan.dxf and respond via memo.",
      workspace_files=["drawings/site_plan.dxf", "submittal.pdf"],
      mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}],
  )
  assert prof_mcp_dxf == "mcp_world_env"

  # Explicit submission.zip still classifies as design_package_zip even if MCP present
  prof_explicit_zip = harness.classify_task_profile(
      "Package deliverables into output/submission.zip.",
      workspace_files=["drawings/plan.dxf"],
      mcp_servers=[{"name": "apps", "url": "http://127.0.0.1:8000/mcp/"}],
  )
  assert prof_explicit_zip == "design_package_zip"

  # --- P0-2b: Exclude pre-existing input files from deliverable_paths unless modify-verb present ---
  delivs_read = harness._extract_deliverable_paths(
      "Inspect 2025-07-14_Active_Queue_Report.xlsx and write /filesystem/Response_Memo.docx.",
      workdir="/filesystem",
      existing_files=["inputs/2025-07-14_Active_Queue_Report.xlsx"],
  )
  assert delivs_read == ["/filesystem/Response_Memo.docx"]

  delivs_edit = harness._extract_deliverable_paths(
      "Update and revise 2025-07-14_Active_Queue_Report.xlsx directly.",
      workdir="/filesystem",
      existing_files=["2025-07-14_Active_Queue_Report.xlsx"],
  )
  assert "2025-07-14_Active_Queue_Report.xlsx" in delivs_edit

  # --- P0-1 & P0-3: Programmatic register_low_recall (<80), register_uncovered_sources, tight_margin_risk (<0.5%) ---
  (tmp_path / "criteria").mkdir()
  (tmp_path / "criteria" / "ASCE_7_Criteria.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
  (tmp_path / "criteria" / "Addendum_02_Seismic.md").write_text("Seismic load factor >= 1.4.\n", encoding="utf-8")
  (tmp_path / "criteria" / "RFI_07_Deck_Spacing.txt").write_text("Max weld spacing 12 in.\n", encoding="utf-8")
  (tmp_path / "90_archive").mkdir()
  (tmp_path / "90_archive" / "Old_Superseded_Spec.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")

  out_dir = tmp_path / "output"
  out_dir.mkdir()

  # Register with only 2 rows citing ONLY ASCE_7_Criteria (omits Addendum_02_Seismic & RFI_07_Deck_Spacing!)
  wb = openpyxl.Workbook()
  ws = wb.active
  ws.title = "Constraint_Register"
  ws.append(["ID", "Source", "Requirement"])
  ws.append(["C-01", "ASCE_7_Criteria.pdf", "Wind uplift pressure <= 45 psf"])
  ws.append(["C-02", "ASCE_7_Criteria.pdf", "Deflection <= L/240"])
  reg_buf = _io.BytesIO()
  wb.save(reg_buf)

  # design_basis.md reporting a 0.12% knife-edge safety margin (< 0.5%!)
  basis_md = (
      "# Design Basis\n"
      "Selected option yields 12,584 kgal/yr vs 12,600 kgal/yr cap "
      "(relative margin 0.0012, i.e., 0.12% below limit).\n"
  )
  with zipfile.ZipFile(out_dir / "submission.zip", "w") as zf:
    zf.writestr("constraint_register.xlsx", reg_buf.getvalue())
    zf.writestr("design_basis.md", basis_md)

  venv_bin = str(Path(_sys.executable).parent)

  class _VenvExecSession(LocalExecSession):
    async def exec(self, command: str, timeout_sec: int = 120) -> dict:
      env = dict(os.environ)
      env["PATH"] = f"{venv_bin}:{env.get('PATH', '')}"
      proc = subprocess.run(
          ["bash", "-c", command],
          cwd=self.workdir,
          env=env,
          capture_output=True,
          text=True,
          timeout=timeout_sec,
          check=False,
      )
      return {
          "exit_code": proc.returncode,
          "output": f"{proc.stdout}{proc.stderr}",
          "timed_out": False,
          "truncated": False,
      }

  sess = _VenvExecSession(tmp_path, instruction="Deliver output/submission.zip")
  rep = asyncio.run(
      harness.run_programmatic_verification(
          sess,
          "design_package_zip",
          sess.instruction,
          expected_deliverables=["output/submission.zip"],
      )
  )
  warns_blob = "\n".join(rep["warnings"])
  assert "register_low_recall:" in warns_blob
  assert "register_uncovered_sources:" in warns_blob
  assert "criteria/Addendum_02_Seismic.md" in warns_blob
  assert "criteria/RFI_07_Deck_Spacing.txt" in warns_blob
  # Archived/superseded doc must NOT be flagged as an uncovered governing source
  assert "Old_Superseded_Spec.pdf" not in warns_blob
  assert "tight_margin_risk:" in warns_blob
  assert "0.12%" in warns_blob

  # --- P0-3, P1-4, P1-5: Prompt guardrails verified ---
  assert "MULTI-STAGE & EQUIPMENT/METALLURGY PROTECTION GATE" in harness.PROFILE_GUIDANCE["design_package_zip"]["worker"]
  assert "1:1 CODE-TO-REGISTER ATOMIC TRACEABILITY" in harness.PROFILE_GUIDANCE["design_package_zip"]["worker"]
  for prof in ("mcp_world_env", "rubric_audit_memo"):
    assert "AS-BUILT PHYSICAL REALITY CHECK" in harness.PROFILE_GUIDANCE[prof]["worker"]
    assert "EVIDENTIARY DISCIPLINE (WITHHOLD UNVERIFIED COMMITMENTS)" in harness.PROFILE_GUIDANCE[prof]["worker"]
  assert "SCHEMA EMPTY-STATE & CONDITIONAL-BRANCH SPOT-CHECK" in harness.VERIFIER_PROMPT
  assert "INDEPENDENTLY for EVERY sub-package/item" in harness.VERIFIER_PROMPT








