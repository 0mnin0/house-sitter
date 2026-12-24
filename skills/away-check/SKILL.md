---
name: away-check
description: Show what the current Claude Code setup can reach before an agent works unattended - permission mode, allow and deny rules, MCP servers, hooks, plugins. Read-only, shows names and never secret values. Use when the user asks "what can the agent access", "check my permissions", "is this safe to leave running", or wants narrower settings for one job.
license: MIT
compatibility: Needs Claude Code and Python 3.9+.
metadata:
  author: Armin Mujic, OMNINO
---

# away-check

Access only to what the job needs. This skill shows what is reachable now. It changes nothing.

## What is enforced and what is not

- **Report only:** the script reads settings files and prints names. It enforces nothing.
- **Enforced by Claude Code, not by this skill:** permission rules, once the user has put them into a settings file.

## Steps

1. Run it from the project folder:
   `python .claude/skills/away-check/scripts/away_check.py`
2. Ask the user what the job is, if you do not know yet.
3. Go through the report against that job. For each allow rule, MCP server and extra folder: does this job need it? Name what it does not need.
4. Say what the report cannot see: connectors from a claude.ai account, servers from plugins, command line options, and what the credentials on the machine can do. The user can type `/mcp` and `/permissions`.
5. If the user wants a proposal, write it to a separate file:
   `python .claude/skills/away-check/scripts/away_check.py --propose house-sitter-proposal.json`
   Explain it in a few sentences. In the proposal, everything that is not allowed in advance is refused, and every MCP server found is on the deny list.

## Rules

- Never apply the proposal, and never edit a settings file as part of this skill. The user copies what they want.
- Do not open settings files, `.env` files or `~/.claude.json` yourself to add detail. They can hold secret values. The script leaves values out on purpose.
- Where the script prints `[hidden]`, say so and leave it at that.
