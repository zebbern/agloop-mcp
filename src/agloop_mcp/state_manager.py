"""
AgLoop MCP — State Manager.

Reads/writes .agloop/ state files: state.json, log.json, plan.yaml,
checkpoints, and agent definitions. Direct port of the TypeScript StateManager.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from agloop_mcp.types import (
    AgLoopState,
    AgLoopTask,
    Checkpoint,
    CompactionContext,
    LogEntry,
    NextTaskResult,
)

AGLOOP_DIR = ".agloop"
STATE_FILE = "state.json"
LOG_FILE = "log.json"
PLAN_FILE = "plan.yaml"
CHECKPOINTS_DIR = "checkpoints"
AGENTS_DIR = os.path.join(".github", "agents")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + "..."


# ── JSON ↔ Dataclass Conversion ────────────────────────────────────────────────


def _dict_to_task(data: dict) -> AgLoopTask:
    return AgLoopTask(
        id=data.get("id", ""),
        title=data.get("title", ""),
        status=data.get("status", "pending"),
        depends_on=data.get("depends_on", []),
        files_to_modify=data.get("files_to_modify", []),
        acceptance_criteria=data.get("acceptance_criteria", []),
        result_log=data.get("result_log"),
        started_at=data.get("started_at"),
        completed_at=data.get("completed_at"),
    )


def _dict_to_compaction(data: dict | None) -> CompactionContext:
    if not data:
        return CompactionContext()
    return CompactionContext(
        compaction_count=data.get("compaction_count", 0),
        last_compaction_at=data.get("last_compaction_at"),
        pending_decision=data.get("pending_decision"),
        last_delegation=data.get("last_delegation"),
        recovery_hint=data.get("recovery_hint"),
    )


def _dict_to_state(data: dict) -> AgLoopState:
    return AgLoopState(
        feature_name=data.get("feature_name", ""),
        feature_description=data.get("feature_description", ""),
        current_phase=data.get("current_phase", "init"),
        current_task_id=data.get("current_task_id"),
        iteration=data.get("iteration", 0),
        stop_hook_active=data.get("stop_hook_active", False),
        tasks=[_dict_to_task(t) for t in data.get("tasks", [])],
        compaction_context=_dict_to_compaction(data.get("compaction_context")),
        created_at=data.get("created_at", ""),
        updated_at=data.get("updated_at", ""),
    )


def _dict_to_log_entry(data: dict) -> LogEntry:
    return LogEntry(
        timestamp=data.get("timestamp", ""),
        agent=data.get("agent", ""),
        action=data.get("action", ""),
        task_id=data.get("task_id"),
        phase=data.get("phase", ""),
        input_summary=data.get("input_summary", ""),
        output_summary=data.get("output_summary", ""),
        status=data.get("status", "success"),
    )


# ── State Manager ───────────────────────────────────────────────────────────────


class StateManager:
    """File-system state I/O for the .agloop/ directory."""

    def __init__(self, workspace_root: str) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.agloop_path = self.workspace_root / AGLOOP_DIR

    # ── Read Operations ─────────────────────────────────────────────────────

    def get_state(self) -> AgLoopState | None:
        state = self._safe_read_json(self.agloop_path / STATE_FILE)
        if state and self._is_valid_state(state):
            return _dict_to_state(state)
        return self._recover_from_checkpoint()

    def get_task(self, task_id: str) -> AgLoopTask | None:
        state = self.get_state()
        if not state:
            return None
        for task in state.tasks:
            if task.id == task_id:
                return task
        return None

    def list_tasks(
        self,
        status: str | None = None,
        depends_on: str | None = None,
    ) -> list[AgLoopTask]:
        state = self.get_state()
        if not state:
            return []
        tasks = state.tasks
        if status:
            tasks = [t for t in tasks if t.status == status]
        if depends_on:
            tasks = [t for t in tasks if depends_on in t.depends_on]
        return tasks

    def get_logs(
        self,
        limit: int | None = None,
        agent: str | None = None,
        task_id: str | None = None,
    ) -> list[LogEntry]:
        raw = self._safe_read_file(self.agloop_path / LOG_FILE)
        if not raw:
            return []

        entries: list[LogEntry] = []
        for line in raw.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(_dict_to_log_entry(json.loads(line)))
            except (json.JSONDecodeError, KeyError):
                continue

        if agent:
            entries = [e for e in entries if e.agent == agent]
        if task_id:
            entries = [e for e in entries if e.task_id == task_id]
        if limit and limit > 0:
            entries = entries[-limit:]
        return entries

    def get_plan(self) -> str | None:
        plan = self._safe_read_file(self.agloop_path / PLAN_FILE)
        if plan:
            return plan
        return self._safe_read_file(self.agloop_path / "plan.md")

    def get_compaction_context(self) -> CompactionContext | None:
        state = self.get_state()
        return state.compaction_context if state else None

    def search_logs(self, query: str) -> list[LogEntry]:
        all_logs = self.get_logs()
        q = query.lower()
        results: list[LogEntry] = []
        for entry in all_logs:
            searchable = " ".join(
                filter(
                    None,
                    [
                        entry.agent,
                        entry.action,
                        entry.task_id,
                        entry.phase,
                        entry.input_summary,
                        entry.output_summary,
                        entry.status,
                    ],
                )
            ).lower()
            if q in searchable:
                results.append(entry)
        return results

    def get_agent_info(self, agent_name: str) -> str | None:
        # Sanitize to prevent path traversal
        sanitized = "".join(
            c for c in agent_name if c.isalnum() or c in ("_", "-")
        )
        path = self.workspace_root / AGENTS_DIR / f"{sanitized}.agent.md"
        return self._safe_read_file(path)

    def get_next_task(self) -> NextTaskResult:
        state = self.get_state()
        if not state:
            return NextTaskResult(task=None, reason="No state found")
        if state.current_phase == "complete":
            return NextTaskResult(task=None, reason="Feature is complete")

        done_ids = {t.id for t in state.tasks if t.status == "done"}

        candidates = [
            t
            for t in state.tasks
            if t.status == "pending" and all(d in done_ids for d in t.depends_on)
        ]

        if not candidates:
            in_progress = next(
                (t for t in state.tasks if t.status == "in_progress"), None
            )
            if in_progress:
                return NextTaskResult(
                    task=in_progress,
                    reason=f"Task {in_progress.id} is in progress",
                )
            blocked = [
                t
                for t in state.tasks
                if t.status in ("blocked", "failed")
            ]
            if blocked:
                ids = ", ".join(t.id for t in blocked)
                return NextTaskResult(
                    task=None, reason=f"Blocked/failed: {ids}"
                )
            return NextTaskResult(task=None, reason="No tasks ready")

        candidates.sort(key=lambda t: (len(t.depends_on), t.id))
        best = candidates[0]
        return NextTaskResult(
            task=best, reason=f"Next: {best.id} — {best.title}"
        )

    def list_agents(self) -> list[str]:
        agents_dir = self.workspace_root / AGENTS_DIR
        try:
            return sorted(
                f.removesuffix(".agent.md")
                for f in os.listdir(agents_dir)
                if f.endswith(".agent.md")
            )
        except OSError:
            return []

    # ── Write Operations ────────────────────────────────────────────────────

    def update_task(
        self,
        task_id: str,
        status: str | None = None,
        result_log: str | None = None,
    ) -> AgLoopTask | None:
        state = self.get_state()
        if not state:
            return None

        task = next((t for t in state.tasks if t.id == task_id), None)
        if not task:
            return None

        if status is not None:
            task.status = status  # type: ignore[assignment]
        if result_log is not None:
            task.result_log = result_log

        now = _now_iso()
        if status == "in_progress" and not task.started_at:
            task.started_at = now
        if status == "done" and not task.completed_at:
            task.completed_at = now
        if status == "in_progress":
            state.current_task_id = task_id

        state.updated_at = now
        self._write_state(state)
        return task

    def append_log(
        self,
        agent: str,
        action: str,
        phase: str,
        status: str,
        task_id: str | None = None,
        input_summary: str = "",
        output_summary: str = "",
    ) -> None:
        self._ensure_dir(self.agloop_path)
        entry = {
            "timestamp": _now_iso(),
            "agent": agent,
            "action": action,
            "task_id": task_id,
            "phase": phase,
            "input_summary": _truncate(input_summary, 500),
            "output_summary": _truncate(output_summary, 500),
            "status": status,
        }
        log_path = self.agloop_path / LOG_FILE
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def create_checkpoint(
        self,
        label: str | None = None,
        trigger: str = "manual",
    ) -> dict | None:
        state = self.get_state()
        if not state:
            return None

        checkpoint_dir = self.agloop_path / CHECKPOINTS_DIR
        self._ensure_dir(checkpoint_dir)

        ts = _now_iso()
        checkpoint_id = ts.replace(":", "-").replace(".", "-")
        checkpoint = {
            "id": checkpoint_id,
            "label": label or f"checkpoint-{checkpoint_id}",
            "timestamp": ts,
            "state": asdict(state),
            "trigger": trigger,
        }

        path = checkpoint_dir / f"{checkpoint_id}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(checkpoint, f, indent=2)
        return checkpoint

    def set_phase(self, phase: str) -> dict | None:
        state = self.get_state()
        if not state:
            return None
        state.current_phase = phase  # type: ignore[assignment]
        state.updated_at = _now_iso()
        self._write_state(state)
        return asdict(state)

    # ── Internal Helpers ────────────────────────────────────────────────────

    def _write_state(self, state: AgLoopState) -> None:
        self._ensure_dir(self.agloop_path)
        path = self.agloop_path / STATE_FILE
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(state), f, indent=2)

    def _recover_from_checkpoint(self) -> AgLoopState | None:
        checkpoint_dir = self.agloop_path / CHECKPOINTS_DIR
        try:
            files = sorted(
                (f for f in os.listdir(checkpoint_dir) if f.endswith(".json")),
                reverse=True,
            )
            for filename in files:
                data = self._safe_read_json(checkpoint_dir / filename)
                if data and isinstance(data.get("state"), dict):
                    state_data = data["state"]
                    if self._is_valid_state(state_data):
                        return _dict_to_state(state_data)
        except OSError:
            pass
        return None

    @staticmethod
    def _is_valid_state(data: dict) -> bool:
        return (
            isinstance(data, dict)
            and isinstance(data.get("current_phase"), str)
            and isinstance(data.get("tasks"), list)
        )

    @staticmethod
    def _safe_read_json(path: Path) -> dict | None:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    @staticmethod
    def _safe_read_file(path: Path) -> str | None:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    @staticmethod
    def _ensure_dir(dir_path: Path) -> None:
        dir_path.mkdir(parents=True, exist_ok=True)
