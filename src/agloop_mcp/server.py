"""
AgLoop MCP Server — 14 agent introspection tools.

Uses the FastMCP high-level API from the ``mcp`` package.
Runs as a stdio MCP server, designed for ``uvx agloop-mcp`` in mcp.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict

from mcp.server.fastmcp import FastMCP

from agloop_mcp.state_manager import StateManager

# ── Server Instance ─────────────────────────────────────────────────────────────

mcp = FastMCP(
    "agloop-mcp",
    instructions="AgLoop agent introspection tools — read/write .agloop/ state",
)

# Resolve workspace root at startup
_workspace_root: str = ""


def _sm() -> StateManager:
    """Get the StateManager for the resolved workspace root."""
    return StateManager(_workspace_root)


# ── Read Tools ──────────────────────────────────────────────────────────────────


@mcp.tool()
def agloop_get_state() -> str:
    """Read the full AgLoop state including phase, tasks, iteration, and compaction context. Returns null if no active loop."""
    state = _sm().get_state()
    if not state:
        return json.dumps({"error": "No active AgLoop state found"})
    return json.dumps(asdict(state), indent=2)


@mcp.tool()
def agloop_get_task(task_id: str) -> str:
    """Get details for a single task by ID. Returns task status, dependencies, acceptance criteria, and result log."""
    task = _sm().get_task(task_id)
    if not task:
        return json.dumps({"error": f"Task '{task_id}' not found"})
    return json.dumps(asdict(task), indent=2)


@mcp.tool()
def agloop_list_tasks(status: str = "", depends_on: str = "") -> str:
    """List all tasks with optional status filter. Returns array of task objects."""
    tasks = _sm().list_tasks(
        status=status or None,
        depends_on=depends_on or None,
    )
    return json.dumps([asdict(t) for t in tasks], indent=2)


@mcp.tool()
def agloop_get_logs(
    limit: int = 0,
    agent: str = "",
    task_id: str = "",
) -> str:
    """Read execution log entries. Supports filtering by agent, task, and limiting results."""
    entries = _sm().get_logs(
        limit=limit or None,
        agent=agent or None,
        task_id=task_id or None,
    )
    return json.dumps([asdict(e) for e in entries], indent=2)


@mcp.tool()
def agloop_get_plan() -> str:
    """Read the current plan (plan.yaml or plan.md). Returns raw file contents."""
    plan = _sm().get_plan()
    if not plan:
        return json.dumps({"error": "No plan found"})
    return plan


@mcp.tool()
def agloop_get_compaction_context() -> str:
    """Get compaction recovery context: compaction count, pending decision, last delegation, recovery hint. Critical after VS Code context compaction."""
    ctx = _sm().get_compaction_context()
    if not ctx:
        return json.dumps({"error": "No compaction context"})
    return json.dumps(asdict(ctx), indent=2)


@mcp.tool()
def agloop_search_logs(query: str) -> str:
    """Full-text search through execution logs. Case-insensitive search across agent, action, task_id, phase, input/output summaries."""
    results = _sm().search_logs(query)
    return json.dumps([asdict(e) for e in results], indent=2)


@mcp.tool()
def agloop_get_agent_info(agent_name: str) -> str:
    """Read the definition file (.agent.md) for a specific agent. Returns the full agent prompt including frontmatter."""
    info = _sm().get_agent_info(agent_name)
    if not info:
        return json.dumps({"error": f"Agent '{agent_name}' not found"})
    return info


@mcp.tool()
def agloop_get_next_task() -> str:
    """Compute the next task using topological sort. Returns the recommended next task and reasoning."""
    result = _sm().get_next_task()
    data = {
        "task": asdict(result.task) if result.task else None,
        "reason": result.reason,
    }
    return json.dumps(data, indent=2)


@mcp.tool()
def agloop_list_agents() -> str:
    """List all available agent names in .github/agents/."""
    agents = _sm().list_agents()
    return json.dumps(agents, indent=2)


# ── Write Tools ─────────────────────────────────────────────────────────────────


@mcp.tool()
def agloop_update_task(
    task_id: str,
    status: str = "",
    result_log: str = "",
) -> str:
    """Update a task's status and/or result log. Auto-sets timestamps. COORDINATOR ONLY."""
    task = _sm().update_task(
        task_id,
        status=status or None,
        result_log=result_log or None,
    )
    if not task:
        return json.dumps({"error": f"Failed to update task '{task_id}'"})
    return json.dumps(asdict(task), indent=2)


@mcp.tool()
def agloop_append_log(
    agent: str,
    action: str,
    phase: str,
    status: str,
    task_id: str = "",
    input_summary: str = "",
    output_summary: str = "",
) -> str:
    """Append a structured entry to the execution log. COORDINATOR ONLY."""
    _sm().append_log(
        agent=agent,
        action=action,
        phase=phase,
        status=status,
        task_id=task_id or None,
        input_summary=input_summary,
        output_summary=output_summary,
    )
    return json.dumps({"success": True})


@mcp.tool()
def agloop_create_checkpoint(
    label: str = "",
    trigger: str = "manual",
) -> str:
    """Create a checkpoint of the current state for recovery. COORDINATOR ONLY."""
    result = _sm().create_checkpoint(
        label=label or None,
        trigger=trigger,
    )
    if not result:
        return json.dumps({"error": "Failed to create checkpoint"})
    return json.dumps(
        {"id": result["id"], "label": result["label"], "timestamp": result["timestamp"]},
        indent=2,
    )


@mcp.tool()
def agloop_set_phase(phase: str) -> str:
    """Transition to a new phase. COORDINATOR ONLY."""
    result = _sm().set_phase(phase)
    if not result:
        return json.dumps({"error": "Failed to set phase"})
    return json.dumps(result, indent=2)


# ── Entry Point ─────────────────────────────────────────────────────────────────


def create_server(workspace_root: str | None = None) -> FastMCP:
    """Create and configure the MCP server with a specific workspace root."""
    global _workspace_root  # noqa: PLW0603
    _workspace_root = workspace_root or os.getcwd()
    return mcp


def main() -> None:
    """CLI entry point: parse args and run the MCP server via stdio."""
    parser = argparse.ArgumentParser(
        prog="agloop-mcp",
        description="AgLoop MCP Server — agent introspection tools",
    )
    parser.add_argument(
        "--workspace",
        default=os.getcwd(),
        help="Workspace root directory (defaults to cwd)",
    )
    args = parser.parse_args()

    global _workspace_root  # noqa: PLW0603
    _workspace_root = args.workspace

    # Redirect stderr so debug messages don't pollute MCP stdio
    if not sys.stderr.isatty():
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115

    mcp.run(transport="stdio")
