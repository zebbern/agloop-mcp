"""
AgLoop MCP — Type definitions.

Pydantic-free dataclasses mirroring the TypeScript types from the gateway.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


# ── Phases & Statuses ───────────────────────────────────────────────────────────

AgLoopPhase = Literal[
    "init", "research", "plan", "critique", "execute", "verify", "complete"
]

TaskStatus = Literal[
    "pending", "in_progress", "done", "failed", "blocked", "skipped"
]

LogStatus = Literal["success", "failure", "skipped"]

CheckpointTrigger = Literal["manual", "pre_compact", "phase_transition"]


# ── Data Models ─────────────────────────────────────────────────────────────────


@dataclass
class CompactionContext:
    compaction_count: int = 0
    last_compaction_at: str | None = None
    pending_decision: str | None = None
    last_delegation: str | None = None
    recovery_hint: str | None = None


@dataclass
class AgLoopTask:
    id: str
    title: str
    status: TaskStatus = "pending"
    depends_on: list[str] = field(default_factory=list)
    files_to_modify: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    result_log: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


@dataclass
class AgLoopState:
    feature_name: str
    feature_description: str
    current_phase: AgLoopPhase
    current_task_id: str | None = None
    iteration: int = 0
    stop_hook_active: bool = False
    tasks: list[AgLoopTask] = field(default_factory=list)
    compaction_context: CompactionContext = field(default_factory=CompactionContext)
    created_at: str = ""
    updated_at: str = ""


@dataclass
class LogEntry:
    timestamp: str
    agent: str
    action: str
    task_id: str | None
    phase: str
    input_summary: str
    output_summary: str
    status: LogStatus


@dataclass
class Checkpoint:
    id: str
    label: str
    timestamp: str
    state: AgLoopState
    trigger: CheckpointTrigger


@dataclass
class NextTaskResult:
    task: AgLoopTask | None
    reason: str
