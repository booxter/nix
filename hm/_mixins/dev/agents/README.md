# Coding agents

Codex and Claude Code share instructions, skills, and MCP servers. Each client
needs its own OAuth client ID because their callback URLs differ.

Codex prefers the realm's default model over workspace defaults when available.
Explicit command-line choices take precedence.

Home Manager preserves settings you change in Claude Code, including your model
choice, unless the repository explicitly manages them.
