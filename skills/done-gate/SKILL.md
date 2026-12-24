---
name: done-gate
description: Agree on one visible sign that a task is done (a command, a file or a number) before work starts, and stay on that task until the sign is there. Use when the user hands over a longer or unattended task, says "keep working until it passes", "don't stop until it's done", or asks how to tell that a task is really finished.
license: MIT
compatibility: The Stop hook needs Claude Code and Python 3.9+. Without the hook the skill is instructions only.
metadata:
  author: Armin Mujic, OMNINO
---

# done-gate

The failing test comes first. Nothing new starts while the task's own check fails.

## What is enforced and what is not

- **Instruction:** everything on this page. An agent can skip an instruction.
- **Enforced, only in Claude Code with the hook installed:** when you try to end your turn, a Stop hook runs the confirmed check. If it fails, the stop is refused, up to 3 times by default. After that you may stop, and the log says `blocked`.
- **Not enforced:** what you work on in between, and whether you weaken the test itself. If the hook crashes, Claude Code lets the turn end.

## Before the work starts

1. Ask the user how they will recognise that the task is done. Settle on one check:
   - a command that ends with exit code 0
   - a file that exists, optionally containing a given text
   - a number that a command prints, compared with a target
2. Write it to `.house-sitter/done.json`. Examples are below.
3. Ask the user to confirm it in their own terminal, from the project folder:
   `python .claude/skills/done-gate/scripts/done_gate.py confirm`
   You cannot do this step for them. Until they do it, the hook checks nothing.
4. The check should fail now. If it already passes, tell the user and suggest a stricter one.

## While you work

- Work only on this task while the check fails. Write other ideas down for the user instead of starting them.
- Do not edit `.house-sitter/done.json`. A change is detected, logged and never run.
- Do not make the check pass by weakening, skipping or deleting the test. If the test is wrong, say so and stop as blocked.
- Run the check yourself whenever it helps:
  `python .claude/skills/done-gate/scripts/done_gate.py check`

## When you stop

- Check passes: say it is done and show the check's result.
- You cannot get further: do not say it is done. End your message with one line:
  `BLOCKED: <the reason, and what you would need>`
  The hook accepts this line at once and logs the task as blocked.

## Examples for done.json

A command:

```json
{
  "task": "Fix the rounding error in the invoice total",
  "check": { "type": "command", "command": "python -m unittest", "timeout_seconds": 120 }
}
```

A file:

```json
{
  "task": "Write the summary",
  "check": { "type": "file", "path": "out/summary.md", "contains": "## Open questions" }
}
```

A number, taken from the last number the command prints:

```json
{
  "task": "Raise test coverage to 80 percent",
  "check": { "type": "number", "command": "python tools/coverage_percent.py", "op": ">=", "target": 80 }
}
```

`"max_refusals": 1` to `7` next to `"task"` changes how often a stop is refused. The command runs in the project folder, through `cmd.exe` on Windows and `/bin/sh` elsewhere.
