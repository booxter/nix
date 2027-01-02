# Workstation MCP

Discover available tools with `tools/list`. Currently available tools are
`context`, `exec`, `read_file`, `write_file` and `apply_patch`. Job operations
are planned.

Read `structuredContent`. Tool failures set `isError` and return a stable
`code` and a human-readable `message`. Invalid tool names and malformed
arguments can fail at the protocol layer. Never assume a dropped connection
or client timeout means a write or command did not run.

- `context()` reads up to 64 KiB of generated configuration and returns
  revision, instructions, source and scratch directories, and tool names.
- `exec(argv, cwd, timeout_seconds=30)` runs an argument vector with no
  implicit shell. The local maximum is 600 seconds. The tunnel can impose
  an earlier response deadline. Return exit status, timeout,
  stdout and stderr with independent truncation flags at 64 KiB per stream.
  A nonzero exit is a command result. Never automatically retry.
- `submit(argv, cwd, request_id)` queues work and returns a stable job ID.
  Reuse the same request ID to recover a lost response. Reject reuse for
  different work. Disconnection leaves jobs running.
- `jobs(cursor, limit=25)` returns up to 100 jobs per page with ID, cwd,
  state and final exit status. Pass the opaque next cursor until absent.
- `output(id, offset=0, limit=65536)` returns a log page and next byte
  offset. Poll while running. Report expired logs explicitly.
- `cancel(id)` requests termination. Repeating it for a finished job
  returns its final state.
- `read_file(path, cwd, offset=0, limit=65536)` returns UTF-8 text,
  the next byte offset, EOF and a whole-file revision. Like log pages,
  reads stop at a character boundary within the 64 KiB limit.
- `write_file(path, cwd, text, revision)` atomically replaces a matching
  file. A null revision requires creation. Return the new revision.
- `apply_patch(cwd, patch)` checks a Git unified diff for one existing file.
  Reject stale context without partial changes. After an ambiguous write
  or patch result, read the affected files before deciding to retry.

Use an absolute existing directory for `cwd`. Resolve relative paths there.
The workstation account's Unix permissions apply. Report missing paths,
denied access, binary data, excessive size and stale revisions distinctly.
Text files and patches are limited to 8 MiB. Replacements preserve Unix
permission bits and reject symlinks. MCP writers coordinate with an advisory
lock. External editors can still race the final revision check and rename.
