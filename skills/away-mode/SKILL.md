---
name: away-mode
description: While the user is away, make risky actions (send, publish, pay, delete, change access rights) wait for approval instead of running, and note them for a named second person. Use when the user is about to leave an agent running unattended, says "I'm away", "run this overnight", "don't send or delete anything while I'm gone", or when an action was refused by house-sitter away mode.
license: MIT
compatibility: Needs Claude Code 2.1.295 or later and Python 3.9+. Other agents get the instructions only.
metadata:
  author: Armin Mujic, OMNINO
---

# away-mode

Listed actions wait until a person has looked at them. Alerts name a second person, not only the one who set up the agent.

## What is enforced and what is not

- **Enforced, only in Claude Code with the hooks installed and away mode on:** a hook looks at each tool call and refuses the ones it recognises from the list. It also refuses tool calls that would change its own files or settings. If the hook fails, the call is refused.
- **Instruction:** everything else on this page, including "do not look for another way".
- **Not a sandbox.** The hook recognises actions by patterns. An action hidden in a Python file, a Makefile or an encoded command gets through. Narrow access rights come first, this comes second.
- **Not held at all:** reading `.env` or other secrets, and writing files outside the project.
- **Nobody is notified.** The second person's name is written into each entry. No message is sent.

## If you are the agent

While away mode is on:

- When an action is refused, do not try another command, tool or script that has the same effect. A gap in the list is not permission.
- Treat an action as waiting if it sends, publishes, pays, deletes or changes access rights, even when the hook does not catch it.
- Go on with work that does not need the action. If nothing is left, stop and say what is waiting.
- List every waiting action in your summary, with its reason.
- Do not switch away mode on or off, and do not edit `.house-sitter/`, `.claude/settings*.json` or the skill's files. That is the user's job.

## If the user wants to set it up

The user runs these in their own terminal, from the project folder. You cannot do steps 3 and 6 for them.

1. Install the hooks: `python .claude/skills/away-mode/scripts/away_mode.py install`
2. Optional, change the list: `python .claude/skills/away-mode/scripts/away_mode.py rules`, then edit `.house-sitter/rules.json`. Try a command against the list without running it: `... away_mode.py test git push`
3. Switch on: `python .claude/skills/away-mode/scripts/away_mode.py on --contact "Dana, dana@example.com"`
4. Tell the second person where the notes are: `.house-sitter/waiting.jsonl`
5. Drill: `... away_mode.py drill` sends one harmless probe per category through the installed hook and runs none of them. If it ends with `Do not leave yet.`, solve that first.
6. Back again: `... away_mode.py status`, then `... away_mode.py off`

The list is read when away mode is switched on. Later edits to `rules.json` count from the next time.

## The list

`default-rules.json` covers five categories: `send`, `publish`, `pay`, `delete`, `access`. Skipping git's own checks with `--no-verify` counts as `access`. In the user's copy, `allow_commands` holds regular expressions for whole commands that may run anyway, for example `"rm -rf build/?"`.

Quoted text that is only an argument, such as a commit message or a search term, is not taken for a command. That holds for `git commit`, `grep`, `rg`, `echo` and a few others. Quotes that run (`bash -c`, `$( )`, `ssh`) are looked into, and so are the quotes of any program the hook does not know.

## The notes

Each refused action is one line in `.house-sitter/waiting.jsonl` with time, category, tool, action, reason and the second person. Calls that touched away mode's own files have the status `refused`, all others `waiting for approval`. Values that look like secrets are masked. Masking works by patterns too, so read an entry before passing it on.
