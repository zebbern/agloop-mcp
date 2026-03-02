"""
AgLoop MCP Server — Agent introspection tools for VS Code Copilot custom agents.

Usage:
    uvx agloop-mcp
    uvx agloop-mcp --workspace /path/to/project
"""

from agloop_mcp.server import create_server, main

__all__ = ["create_server", "main"]
