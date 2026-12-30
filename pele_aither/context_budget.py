"""P2 Revolving-Door Context Pipeline for 6-hour PLE engineering tasks.

Maintains hard per-stream token budgets across six logical streams:
  1. system_rules          (pinned, never evicted)
  2. hard_constraints      (pinned, NEVER evicted)
  3. deliverable_checklist (pinned, NEVER evicted)
  4. retrieved_specs       (surgically evicted by lowest priority / oldest)
  5. world_model_state     (surgically evicted keeping newest snapshot)
  6. tool_history          (surgically compacted & evicted oldest-first)

Also applies Claude prompt-cache breakpoints (`cache_control: {"type": "ephemeral"}`)
automatically when `"claude"` appears in `MODEL_NAME`.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import os
import time
from collections.abc import Callable, Sequence
from typing import Any

PINNED_STREAMS: frozenset[str] = frozenset(
    {"system_rules", "hard_constraints", "deliverable_checklist"}
)
EVICTABLE_STREAMS: tuple[str, ...] = (
    "tool_history",
    "retrieved_specs",
    "world_model_state",
)
ALL_STREAMS: tuple[str, ...] = (
    "system_rules",
    "hard_constraints",
    "deliverable_checklist",
    "retrieved_specs",
    "world_model_state",
    "tool_history",
)
_STANDARD_CHAT_ROLES: frozenset[str] = frozenset(
    {"system", "developer", "user", "assistant", "tool"}
)
_LEGACY_TOOL_ROLES: frozenset[str] = frozenset(
    {"function", "functions", "tool_result"}
)


def estimate_tokens(content: Any) -> int:
    """Fast deterministic token estimator (~4 chars/token, JSON-aware)."""
    if content is None:
        return 0
    if isinstance(content, str):
        return max(1, math.ceil(len(content) / 4)) if content else 0
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict) and part.get("type") == "image_url":
                total += 300
            elif isinstance(part, dict) and "text" in part:
                total += estimate_tokens(str(part.get("text", "")))
            else:
                total += estimate_tokens(json.dumps(part, ensure_ascii=False))
        return total
    if isinstance(content, dict):
        return max(1, math.ceil(len(json.dumps(content, ensure_ascii=False)) / 4))
    return max(1, math.ceil(len(str(content)) / 4))


def is_claude_model(model_name: str | None = None) -> bool:
    """Returns True if the active or provided model name is a Claude model."""
    resolved = (model_name if model_name is not None else os.environ.get("MODEL_NAME", "")).strip()
    return "claude" in resolved.lower()


def normalize_messages_for_model(
    messages: Sequence[dict[str, Any]],
    model_name: str | None = None,
) -> list[dict[str, Any]]:
    """Normalizes OpenAI/Harmony chat message roles for strict vLLM & Harmony templates.

    Prevents `"Unknown role: functions."` 500 errors on `openai/gpt-oss-120b` (Harmony)
    and other strict chat templates by mapping legacy/non-standard tool roles
    (`"functions"`, `"function"`, `"tool_result"`) to `"tool"`, preserving `tool_call_id`
    and `name` cleanly, and clamping any other unrecognized role to `"user"`.
    """
    _ = (model_name if model_name is not None else os.environ.get("MODEL_NAME", "")).strip()
    normalized: list[dict[str, Any]] = []
    for idx, raw_msg in enumerate(messages):
        msg = copy.deepcopy(dict(raw_msg))
        raw_role = str(msg.get("role") or "user").strip().lower()

        if raw_role in _LEGACY_TOOL_ROLES or raw_role == "tool":
            msg["role"] = "tool"
            existing_name = msg.get("name")
            if isinstance(existing_name, str):
                existing_name = existing_name.strip()
                if existing_name:
                    msg["name"] = existing_name
                else:
                    msg.pop("name", None)
                    existing_name = None

            existing_id = msg.get("tool_call_id")
            if isinstance(existing_id, str) and existing_id.strip():
                msg["tool_call_id"] = existing_id.strip()
            else:
                msg["tool_call_id"] = str(existing_name) if existing_name else f"call_{idx}"

            content = msg.get("content")
            if content is None:
                msg["content"] = ""
            elif isinstance(content, dict):
                msg["content"] = json.dumps(content, ensure_ascii=False)
        elif raw_role in _STANDARD_CHAT_ROLES:
            msg["role"] = raw_role
        else:
            msg["role"] = "user"

        normalized.append(msg)
    return normalized


def apply_claude_cache_breakpoints(
    messages: list[dict[str, Any]],
    model_name: str | None = None,
) -> list[dict[str, Any]]:
    """Marks system/pinned prefix and newest message with Claude ephemeral cache_control.

    Non-Claude models receive a shallow copy unmodified.
    """
    if not messages or not is_claude_model(model_name):
        return [dict(m) for m in messages]

    out = [copy.deepcopy(m) for m in messages]
    # Mark index 0 (system prompt + pinned constraints/checklist) and the newest message.
    target_indices = {0, len(out) - 1}
    for idx in sorted(target_indices):
        msg = out[idx]
        content = msg.get("content")
        if isinstance(content, str) and content:
            msg["content"] = [
                {
                    "type": "text",
                    "text": content,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        elif isinstance(content, list) and content:
            last_block = content[-1]
            if isinstance(last_block, dict):
                last_block["cache_control"] = {"type": "ephemeral"}
            else:
                msg["cache_control"] = {"type": "ephemeral"}
        else:
            msg["cache_control"] = {"type": "ephemeral"}
    return out


@dataclasses.dataclass
class ContextBudgetConfig:
    """Hard per-stream and total token budgets for the P2 Revolving-Door Pipeline."""

    total_budget: int = 120_000
    stream_budgets: dict[str, int] = dataclasses.field(
        default_factory=lambda: {
            "system_rules": 6_000,
            "hard_constraints": 12_000,
            "deliverable_checklist": 8_000,
            "retrieved_specs": 18_000,
            "world_model_state": 10_000,
            "tool_history": 66_000,
        }
    )
    keep_recent_tool_entries: int = 4
    compact_tool_char_limit: int = 480

    def budget_for(self, stream: str) -> int:
        if stream not in self.stream_budgets:
            raise KeyError(f"unknown context stream: {stream!r}")
        return int(self.stream_budgets[stream])


@dataclasses.dataclass
class ContextEntry:
    """One tracked unit inside a P2 context stream."""

    entry_id: str
    stream: str
    content: Any
    role: str = "user"
    tokens: int = 0
    pinned: bool = False
    priority: float = 1.0
    timestamp: float = dataclasses.field(default_factory=time.monotonic)
    metadata: dict[str, Any] = dataclasses.field(default_factory=dict)
    compacted: bool = False


@dataclasses.dataclass
class EvictionReport:
    """Summary of one surgical eviction pass."""

    evicted_ids: list[str] = dataclasses.field(default_factory=list)
    compacted_ids: list[str] = dataclasses.field(default_factory=list)
    tokens_freed: int = 0
    total_tokens_after: int = 0
    pinned_tokens: int = 0
    pinned_over_budget: bool = False


class RevolvingDoorContextPipeline:
    """P2 Revolving-Door Context Pipeline with pinned-stream protection."""

    def __init__(
        self,
        config: ContextBudgetConfig | None = None,
        *,
        token_counter: Callable[[Any], int] = estimate_tokens,
    ) -> None:
        self.config = config or ContextBudgetConfig()
        self._token_counter = token_counter
        self._streams: dict[str, list[ContextEntry]] = {s: [] for s in ALL_STREAMS}
        self._seq = 0
        self._total_evictions = 0
        self._total_compactions = 0

    def _next_id(self, stream: str) -> str:
        self._seq += 1
        return f"{stream}:{self._seq}"

    def add(
        self,
        stream: str,
        content: Any,
        *,
        role: str = "user",
        priority: float = 1.0,
        pinned: bool | None = None,
        metadata: dict[str, Any] | None = None,
        auto_enforce: bool = True,
    ) -> ContextEntry:
        """Appends an entry to a named stream and enforces budgets."""
        if stream not in self._streams:
            raise ValueError(f"invalid stream {stream!r}; expected one of {ALL_STREAMS}")
        is_pinned = True if stream in PINNED_STREAMS else bool(pinned)
        toks = self._token_counter(content)
        entry = ContextEntry(
            entry_id=self._next_id(stream),
            stream=stream,
            content=content,
            role=role,
            tokens=toks,
            pinned=is_pinned,
            priority=float(priority),
            metadata=dict(metadata or {}),
        )
        self._streams[stream].append(entry)
        if auto_enforce:
            self.enforce_budgets()
        return entry

    def set_pinned(self, stream: str, content: str, *, metadata: dict[str, Any] | None = None) -> ContextEntry:
        """Replaces the content of a pinned stream (`system_rules`, `hard_constraints`, `deliverable_checklist`)."""
        if stream not in PINNED_STREAMS:
            raise ValueError(f"stream {stream!r} is not a pinned stream")
        self._streams[stream].clear()
        return self.add(stream, content, role="system", pinned=True, metadata=metadata)

    def add_message(
        self,
        message: dict[str, Any],
        *,
        stream: str = "tool_history",
        priority: float = 1.0,
        auto_enforce: bool = True,
    ) -> ContextEntry:
        """Adds an OpenAI-style chat message dict to `tool_history` (or another stream)."""
        msg_copy = normalize_messages_for_model([message])[0]
        toks = self._token_counter(msg_copy)
        entry = ContextEntry(
            entry_id=self._next_id(stream),
            stream=stream,
            content=msg_copy,
            role=str(msg_copy.get("role", "user")),
            tokens=toks,
            pinned=stream in PINNED_STREAMS,
            priority=float(priority),
            metadata={"is_raw_message": True},
        )
        self._streams[stream].append(entry)
        if auto_enforce:
            self.enforce_budgets()
        return entry

    def stream_tokens(self, stream: str) -> int:
        return sum(e.tokens for e in self._streams[stream])

    def total_tokens(self) -> int:
        return sum(self.stream_tokens(s) for s in ALL_STREAMS)

    def pinned_tokens(self) -> int:
        return sum(self.stream_tokens(s) for s in PINNED_STREAMS)

    def entries(self, stream: str) -> list[ContextEntry]:
        return list(self._streams[stream])

    def _compact_tool_entry(self, entry: ContextEntry) -> int:
        """Surgically compacts a verbose tool result while keeping head/tail cues."""
        if entry.compacted or entry.pinned:
            return 0
        limit = self.config.compact_tool_char_limit
        before = entry.tokens
        content = entry.content
        if isinstance(content, dict) and content.get("role") == "tool":
            raw = content.get("content", "")
            if isinstance(raw, str) and len(raw) > limit:
                head = limit * 2 // 3
                tail = limit - head
                content["content"] = (
                    f"{raw[:head]}\n[... compacted by AitherOS P2 pipeline ...]\n{raw[-tail:]}"
                )
                entry.compacted = True
                entry.tokens = self._token_counter(content)
        elif isinstance(content, str) and len(content) > limit:
            head = limit * 2 // 3
            tail = limit - head
            entry.content = f"{content[:head]}\n[... compacted by AitherOS P2 pipeline ...]\n{content[-tail:]}"
            entry.compacted = True
            entry.tokens = self._token_counter(entry.content)
        freed = max(0, before - entry.tokens)
        if freed > 0:
            self._total_compactions += 1
        return freed

    def _evict_from_stream(
        self,
        stream: str,
        target_tokens: int,
        report: EvictionReport,
        *,
        allow_drop_recent: bool = False,
    ) -> None:
        """Surgically trims an evictable stream down to `target_tokens`."""
        if stream in PINNED_STREAMS:
            return  # Hard invariant: pinned streams are NEVER evicted.

        items = self._streams[stream]
        if not items:
            return

        # Step 1: For tool_history, compact older verbose tool results before dropping.
        if stream == "tool_history":
            keep_n = 0 if allow_drop_recent else self.config.keep_recent_tool_entries
            compact_end = max(0, len(items) - keep_n)
            for entry in items[:compact_end]:
                if self.stream_tokens(stream) <= target_tokens:
                    return
                freed = self._compact_tool_entry(entry)
                if freed > 0:
                    report.compacted_ids.append(entry.entry_id)
                    report.tokens_freed += freed

        # Step 2: Evict lowest-priority / oldest non-pinned entries.
        while self.stream_tokens(stream) > target_tokens and items:
            if stream == "world_model_state" and len(items) <= 1 and not allow_drop_recent:
                break
            if stream == "tool_history":
                keep_n = 0 if allow_drop_recent else self.config.keep_recent_tool_entries
                candidates = [e for e in items[: max(0, len(items) - keep_n)] if not e.pinned]
                if not candidates and allow_drop_recent:
                    candidates = [e for e in items if not e.pinned]
                if not candidates:
                    break
                victim = candidates[0]
            elif stream == "retrieved_specs":
                candidates = [e for e in items if not e.pinned]
                if not candidates:
                    break
                # Evict lowest priority first, breaking ties by oldest timestamp.
                victim = min(candidates, key=lambda e: (e.priority, e.timestamp))
            else:
                candidates = [e for e in items[:-1] if not e.pinned] if not allow_drop_recent else [
                    e for e in items if not e.pinned
                ]
                if not candidates:
                    break
                victim = candidates[0]

            items.remove(victim)
            report.evicted_ids.append(victim.entry_id)
            report.tokens_freed += victim.tokens
            self._total_evictions += 1

    def enforce_budgets(self) -> EvictionReport:
        """Enforces per-stream caps first, then total budget without ever evicting pinned streams."""
        report = EvictionReport()

        # Pass 1: Per-stream hard caps on evictable streams.
        for stream in EVICTABLE_STREAMS:
            cap = self.config.budget_for(stream)
            if self.stream_tokens(stream) > cap:
                self._evict_from_stream(stream, cap, report, allow_drop_recent=False)
            if self.stream_tokens(stream) > cap:
                self._evict_from_stream(stream, cap, report, allow_drop_recent=True)

        # Pass 2: Global total budget enforcement across evictable streams.
        for allow_recent in (False, True):
            if self.total_tokens() <= self.config.total_budget:
                break
            for stream in EVICTABLE_STREAMS:
                excess = self.total_tokens() - self.config.total_budget
                if excess <= 0:
                    break
                current = self.stream_tokens(stream)
                target = max(0, current - excess)
                self._evict_from_stream(stream, target, report, allow_drop_recent=allow_recent)

        report.total_tokens_after = self.total_tokens()
        report.pinned_tokens = self.pinned_tokens()
        report.pinned_over_budget = report.pinned_tokens > self.config.total_budget
        return report

    def build_messages(self, model_name: str | None = None) -> list[dict[str, Any]]:
        """Compiles all streams into OpenAI Chat Completions messages with optional Claude caching."""
        self.enforce_budgets()
        messages: list[dict[str, Any]] = []

        # 1. Unified pinned system block (system_rules + hard_constraints + deliverable_checklist)
        system_sections: list[str] = []
        rules_text = "\n\n".join(str(e.content) for e in self._streams["system_rules"] if e.content)
        if rules_text:
            system_sections.append(rules_text)

        constraints_text = "\n".join(
            str(e.content) for e in self._streams["hard_constraints"] if e.content
        )
        if constraints_text:
            system_sections.append(f"## Hard Constraints (G=1 Pinned)\n{constraints_text}")

        checklist_text = "\n".join(
            str(e.content) for e in self._streams["deliverable_checklist"] if e.content
        )
        if checklist_text:
            system_sections.append(f"## Deliverable Checklist (Pinned)\n{checklist_text}")

        if system_sections:
            messages.append({"role": "system", "content": "\n\n".join(system_sections)})

        # 2. Retrieved specifications & world-model state as structured context message
        context_sections: list[str] = []
        specs_text = "\n\n".join(
            str(e.content) for e in self._streams["retrieved_specs"] if e.content
        )
        if specs_text:
            context_sections.append(f"## Retrieved Task Specifications\n{specs_text}")

        wm_text = "\n\n".join(
            str(e.content) for e in self._streams["world_model_state"] if e.content
        )
        if wm_text:
            context_sections.append(f"## World-Model Optimization State\n{wm_text}")

        if context_sections:
            messages.append({"role": "user", "content": "\n\n".join(context_sections)})

        # 3. Tool / conversation history
        for entry in self._streams["tool_history"]:
            if entry.metadata.get("is_raw_message") and isinstance(entry.content, dict):
                messages.append(copy.deepcopy(entry.content))
            else:
                messages.append({"role": entry.role, "content": copy.deepcopy(entry.content)})

        normalized = normalize_messages_for_model(messages, model_name=model_name)
        return apply_claude_cache_breakpoints(normalized, model_name=model_name)

    def telemetry(self) -> dict[str, Any]:
        """Returns live token accounting and eviction metrics."""
        per_stream = {
            s: {
                "tokens": self.stream_tokens(s),
                "budget": self.config.budget_for(s),
                "entries": len(self._streams[s]),
                "pinned": s in PINNED_STREAMS,
            }
            for s in ALL_STREAMS
        }
        return {
            "total_tokens": self.total_tokens(),
            "total_budget": self.config.total_budget,
            "pinned_tokens": self.pinned_tokens(),
            "total_evictions": self._total_evictions,
            "total_compactions": self._total_compactions,
            "streams": per_stream,
        }
