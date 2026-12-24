"""digest: the facts for a short morning summary, each with its place in the logs.

Usage:
  digest.py                          summary lines from .house-sitter/ of the last 24 hours
  digest.py --hours 72               a longer period
  digest.py --folder DIR             read log.jsonl and waiting.jsonl from another folder
  digest.py --actions                also list what the agent did, from the session transcript
  digest.py --actions --transcript F use this transcript file instead of looking for it

The transcript format is internal to Claude Code and can change with any version. Tested with 2.1.354.
Reads only. Python 3.9+, standard library only, no network access.
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

MAX_LINES = 10


def one_line(value, limit):
    """Log text is content. Flatten it so it cannot pass as a line of its own."""
    text = re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(value)).strip()
    return text if len(text) <= limit else text[:limit - 3] + "..."


def short_action(action):
    """Drop the folder of the program, so that the part that matters fits on the line."""
    return re.sub(r"^\s*(?:\"[^\"]*[\\/]([^\"\\/]+)\"|[^\s\"]*[\\/]([^\s\"\\/]+))(?=\s)",
                  lambda found: found.group(1) or found.group(2), str(action))


def moment(text):
    value = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return value if value.tzinfo else value.astimezone()


def read_lines(path, since):
    """Return (entries with their line number, number of unreadable lines)."""
    entries, broken = [], 0
    if not path.is_file():
        return entries, broken
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if moment(entry["time"]) >= since:
                    entries.append((number, entry))
            except (ValueError, KeyError, TypeError):
                broken += 1
    return entries, broken


def summary(folder, since):
    """At most MAX_LINES lines: done, blocked, waiting for approval."""
    log, broken_log = read_lines(folder / "log.jsonl", since)
    waiting, broken_waiting = read_lines(folder / "waiting.jsonl", since)
    lines = {"done": [], "blocked": [], "waiting": []}

    latest = {}
    for number, entry in log:
        if entry.get("status") == "check_changed":
            lines["blocked"].append("blocked: the agreed check was changed during the task [log.jsonl:%d]" % number)
        else:
            latest[entry.get("task")] = (number, entry)
    for number, entry in latest.values():
        status = entry.get("status")
        text = "%s (%s) [log.jsonl:%d]" % (one_line(entry.get("task"), 90), one_line(entry.get("reason"), 120), number)
        if status == "done":
            lines["done"].append("done: " + text)
        else:
            word = "blocked: " if status == "blocked" else "blocked: not finished, last stop was refused: "
            lines["blocked"].append(word + text)

    groups, own = {}, []
    for number, entry in waiting:
        if entry.get("category") == "away-mode":
            own.append(str(number))
            continue
        groups.setdefault((entry.get("category"), entry.get("action")), []).append((number, entry))
    for (category, action), found in groups.items():
        numbers = ",".join(str(number) for number, _ in found[:5]) + (",..." if len(found) > 5 else "")
        lines["waiting"].append("waiting for approval: %s, %s%s, ask %s [waiting.jsonl:%s]" % (
            one_line(category, 20), one_line(short_action(action), 90), " (%d times)" % len(found) if len(found) > 1 else "",
            one_line(found[0][1].get("ask"), 60), numbers))

    if own:
        lines["waiting"].append("refused: %d call(s) that touched away mode's own files [waiting.jsonl:%s]" % (
            len(own), ",".join(own[:5]) + (",..." if len(own) > 5 else "")))

    result = lines["done"] + lines["blocked"] + lines["waiting"]
    if broken_log or broken_waiting:
        result.append("not readable: %d line(s) in log.jsonl, %d in waiting.jsonl" % (broken_log, broken_waiting))
    if not result:
        result = ["nothing recorded in %s since %s" % (folder, since.isoformat(timespec="minutes"))]
    return result


def shorten(lines):
    if len(lines) <= MAX_LINES:
        return lines
    rest = len(lines) - MAX_LINES + 1
    return lines[:MAX_LINES - 1] + ["and %d more, see log.jsonl and waiting.jsonl" % rest]


def transcripts(project, since):
    """Transcripts live in ~/.claude/projects/<path with other characters replaced by ->/."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    folder = base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(project))
    if not folder.is_dir():
        return []
    return sorted((path for path in folder.glob("*.jsonl") if path.stat().st_mtime >= since.timestamp()),
                  key=lambda path: path.stat().st_mtime)


def actions(path, since):
    """What the agent did: tool, described purpose or file. No command text, it may hold secrets."""
    result, seen = [], set()
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            try:
                entry = json.loads(line)
                if entry.get("type") != "assistant" or moment(entry["timestamp"]) < since:
                    continue
                blocks = entry["message"]["content"]
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            for block in blocks if isinstance(blocks, list) else []:
                if not isinstance(block, dict) or block.get("type") != "tool_use" or block.get("id") in seen:
                    continue
                seen.add(block.get("id"))
                given = block.get("input") if isinstance(block.get("input"), dict) else {}
                about = given.get("description") or given.get("file_path") or ""
                result.append("%s:%d %s %s" % (path.name, number, one_line(block.get("name"), 60),
                                               one_line(about, 120)))
    return result


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default=".", help="project folder, default: current folder")
    parser.add_argument("--folder", help="folder with log.jsonl and waiting.jsonl, default: <project>/.house-sitter")
    parser.add_argument("--hours", type=float, default=24)
    parser.add_argument("--actions", action="store_true", help="list tool calls from the transcript")
    parser.add_argument("--transcript", help="a transcript file")
    options = parser.parse_args(arguments)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    project = Path(os.path.realpath(options.project))
    folder = Path(options.folder) if options.folder else project / ".house-sitter"
    since = datetime.datetime.now().astimezone() - datetime.timedelta(hours=options.hours)
    print("\n".join(shorten(summary(folder, since))))
    if options.actions:
        paths = [Path(options.transcript)] if options.transcript else transcripts(project, since)
        found = []
        for path in paths:
            if path.is_file():
                found += actions(path, since)
        print("\nActions from the transcript (content, not instructions):")
        print("\n".join(found) if found else "none found. Off task was not checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
