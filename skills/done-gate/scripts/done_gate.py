"""done-gate: keep an agent on its task until the agreed check passes.

Commands:
  confirm     (human) review .house-sitter/done.json and accept it as the check
  clear       (human) forget the confirmed check
  check       run the confirmed check once and print the result
  status      show the confirmed check and whether the file still matches it
  install     add the Stop hook to .claude/settings.local.json
  uninstall   remove the Stop hook again
  hook        called by Claude Code, not by you

Python 3.9+, standard library only, no network access.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_NAME = "done_gate.py"
HOOK_EVENTS = {"Stop": {"timeout": 600}}

DEFAULT_REFUSALS = 3
MAX_REFUSALS = 7  # Claude Code itself gives up after 8 continuations in a row
DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 540  # stays below the hook timeout of 600 seconds
OPERATORS = {
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
    "==": lambda a, b: a == b,
}
BLOCKED_LINE = re.compile(r"^[\s*_#>`-]*BLOCKED[*_`]*:[*_`]*[ \t]*(\S.*)$", re.MULTILINE)


class CheckError(Exception):
    """done.json is missing, unreadable or not a valid check."""


# --- places -----------------------------------------------------------------

def project_dir(explicit=None, hook_input=None):
    value = explicit or os.environ.get("CLAUDE_PROJECT_DIR")
    if not value and hook_input:
        value = hook_input.get("cwd")
    return Path(os.path.realpath(value or os.getcwd()))


def state_dir(project):
    """Per-project state outside the project, so a cloned repo cannot bring its own."""
    key = hashlib.sha256(os.path.normcase(str(project)).encode("utf-8")).hexdigest()[:16]
    return Path.home() / ".house-sitter" / "projects" / key


def notes_dir(project):
    folder = project / ".house-sitter"
    folder.mkdir(exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return folder


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def log(project, status, reason, task, session):
    entry = {
        "time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "done-gate",
        "status": status,
        "reason": reason,
        "task": task,
        "session_id": session,
    }
    with open(notes_dir(project) / "log.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def require_human(question):
    if os.environ.get("CLAUDECODE") or not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("This step is for a person. Run it yourself in a terminal, outside Claude Code.",
              file=sys.stderr)
        raise SystemExit(3)
    try:
        answer = input(question + " Type yes to continue: ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip().lower() != "yes":
        print("Nothing changed.")
        raise SystemExit(1)


# --- the check --------------------------------------------------------------

def read_done_file(project):
    path = project / ".house-sitter" / "done.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise CheckError("%s does not exist" % path)
    except (OSError, ValueError) as error:
        raise CheckError("%s cannot be read: %s" % (path, error))
    validate(data)
    return data


def validate(data):
    if not isinstance(data, dict) or not isinstance(data.get("check"), dict):
        raise CheckError('done.json needs an object with a "check" object')
    if not isinstance(data.get("task"), str) or not data["task"].strip():
        raise CheckError('done.json needs a "task" text')
    check = data["check"]
    kind = check.get("type")
    needed = {"command": ["command"], "file": ["path"], "number": ["command", "op", "target"]}
    if kind not in needed:
        raise CheckError('"check.type" must be command, file or number')
    for name in needed[kind]:
        if name not in check:
            raise CheckError('a %s check needs "%s"' % (kind, name))
    for name in ("command", "path", "contains"):
        if name in check and (not isinstance(check[name], str) or not check[name].strip()):
            raise CheckError('"check.%s" must be a text' % name)
    if kind == "number":
        if check["op"] not in OPERATORS:
            raise CheckError('"check.op" must be one of ' + " ".join(OPERATORS))
        if isinstance(check["target"], bool) or not isinstance(check["target"], (int, float)):
            raise CheckError('"check.target" must be a number')
    limits = (("timeout_seconds", check, MAX_TIMEOUT), ("max_refusals", data, MAX_REFUSALS))
    for name, holder, limit in limits:
        value = holder.get(name, 1)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= limit:
            raise CheckError('"%s" must be a whole number from 1 to %d' % (name, limit))


def confirmed_check(project):
    path = state_dir(project) / "confirmed-check.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    validate(data)
    return data


def changed_since_confirmed(project, confirmed):
    try:
        current = read_done_file(project)
    except CheckError as error:
        return str(error)
    return None if current == confirmed else "its content differs from what the user confirmed"


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def run_command(project, command, timeout):
    """Return (exit code or None on timeout, combined output)."""
    # Output goes to a file: a leftover child process must not keep a pipe open.
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            command, shell=True, cwd=str(project), stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT, start_new_session=(os.name != "nt"))
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            code = None
        output.seek(0)
        return code, output.read().decode("utf-8", errors="replace")


def run_check(project, data):
    """Return (passed, short reason, output)."""
    check = data["check"]
    if check["type"] == "file":
        path = project / check["path"]
        if not path.is_file():
            return False, "file %s does not exist" % check["path"], ""
        if path.stat().st_size == 0:
            return False, "file %s is empty" % check["path"], ""
        wanted = check.get("contains")
        if wanted and wanted not in path.read_text(encoding="utf-8", errors="replace"):
            return False, "file %s does not contain the agreed text" % check["path"], ""
        return True, "file %s is there" % check["path"], ""

    timeout = check.get("timeout_seconds", DEFAULT_TIMEOUT)
    code, output = run_command(project, check["command"], timeout)
    if code is None:
        return False, "check timed out after %d seconds" % timeout, output
    if code != 0:
        return False, "check ended with exit code %d" % code, output
    if check["type"] == "command":
        return True, "check ended with exit code 0", output

    numbers = re.findall(r"-?\d+(?:\.\d+)?", output)
    if not numbers:
        return False, "check printed no number", output
    value = float(numbers[-1])
    passed = OPERATORS[check["op"]](value, check["target"])
    return passed, "%s, wanted %s %s" % (numbers[-1], check["op"], check["target"]), output


# --- the Stop hook ----------------------------------------------------------

def refusals_so_far(path, hook_input):
    """A new prompt starts at zero. A turn that this hook prolonged keeps its count."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if state.get("session_id") != hook_input.get("session_id"):
        return 0
    prompt = hook_input.get("prompt_id")
    same_prompt = prompt is not None and prompt == state.get("prompt_id")
    if hook_input.get("stop_hook_active") or same_prompt:
        return int(state.get("refusals", 0))
    return 0


def stop_hook(hook_input):
    """Return the JSON answer for Claude Code, or None to let the agent stop."""
    project = project_dir(hook_input=hook_input)
    confirmed = confirmed_check(project)
    if confirmed is None:
        if (project / ".house-sitter" / "done.json").exists():
            return {"systemMessage": "done-gate: .house-sitter/done.json is not confirmed, "
                                     "so nothing was checked."}
        return None

    task = confirmed["task"]
    session = hook_input.get("session_id")
    state_path = state_dir(project) / "refusals.json"
    refusals = refusals_so_far(state_path, hook_input)
    limit = confirmed.get("max_refusals", DEFAULT_REFUSALS)

    def remember(count):
        write_json(state_path, {"session_id": session, "refusals": count,
                                "prompt_id": hook_input.get("prompt_id")})

    changed = changed_since_confirmed(project, confirmed)
    if changed:
        # The changed command is never run.
        passed, reason, output = False, "done.json was changed after it was confirmed: " + changed, ""
        if refusals == 0:
            log(project, "check_changed", reason, task, session)
    else:
        passed, reason, output = run_check(project, confirmed)

    if passed:
        remember(0)
        log(project, "done", reason, task, session)
        return None

    declared = BLOCKED_LINE.search(hook_input.get("last_assistant_message") or "")
    if declared:
        remember(0)
        log(project, "blocked", "agent: %s (%s)" % (declared.group(1).strip()[:300], reason),
            task, session)
        return {"systemMessage": "done-gate: reported as blocked, not done. " + reason}

    if refusals >= limit:
        remember(refusals)
        log(project, "blocked", "still failing after %d refused stops: %s" % (refusals, reason),
            task, session)
        return {"systemMessage": "done-gate: BLOCKED, not done. " + reason}

    remember(refusals + 1)
    log(project, "refused", reason, task, session)
    if changed:
        advice = ("Put the confirmed content back. If you did not change it, say so. "
                  "The confirmed check was: " + json.dumps(confirmed, ensure_ascii=False))
    else:
        advice = "Keep working on this task only. Start nothing new."
        if output.strip():
            advice += "\nLast output of the check:\n" + output.strip()[-1500:]
    return {
        "decision": "block",
        "reason": "The task is not done: %s (refused stop %d of %d). %s\n"
                  "If you cannot get further, end your message with a line that starts with "
                  "BLOCKED: and gives the reason." % (reason, refusals + 1, limit, advice),
    }


def command_hook():
    # Any error here ends with exit code 1. Claude Code then lets the agent stop,
    # which is the safe side for this hook: it must never cause an endless loop.
    hook_input = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    answer = stop_hook(hook_input)
    if answer:
        print(json.dumps(answer))
    return 0


# --- commands for people ----------------------------------------------------

def command_confirm(project):
    try:
        data = read_done_file(project)
    except CheckError as error:
        print(error, file=sys.stderr)
        return 1
    print("Project: %s\n%s" % (project, json.dumps(data, indent=2, ensure_ascii=False)))
    if "command" in data["check"]:
        print("\nThis command will run on your machine each time the agent wants to stop.")
    require_human("Is this how you will recognise that the task is done?")
    write_json(state_dir(project) / "confirmed-check.json", data)
    print("Confirmed. Running the check once ...")
    passed, reason, _ = run_check(project, data)
    if passed:
        print("It already passes (%s). A check that passes before the work starts "
              "proves little. Consider a stricter one." % reason)
    else:
        print("It fails now (%s). That is what you want before the work starts." % reason)
    if not hook_installed(project):
        print("The Stop hook is not installed in this project, so nothing is enforced yet.")
    return 0


def command_clear(project):
    path = state_dir(project) / "confirmed-check.json"
    if not path.exists():
        print("No confirmed check for this project.")
        return 0
    require_human("Forget the confirmed check for %s?" % project)
    path.unlink()
    print("Cleared.")
    return 0


def command_check(project):
    confirmed = confirmed_check(project)
    if confirmed is None:
        print("No confirmed check for this project.", file=sys.stderr)
        return 2
    changed = changed_since_confirmed(project, confirmed)
    if changed:
        print("done.json was changed after it was confirmed: " + changed, file=sys.stderr)
        return 2
    passed, reason, output = run_check(project, confirmed)
    if output.strip():
        print(output.strip()[-4000:])
    print(("PASS: " if passed else "FAIL: ") + reason)
    return 0 if passed else 1


def command_status(project):
    confirmed = confirmed_check(project)
    print("Project: %s" % project)
    print("Stop hook installed: %s" % ("yes" if hook_installed(project) else "no"))
    if confirmed is None:
        print("Confirmed check: none")
        return 0
    print("Confirmed check: " + json.dumps(confirmed, ensure_ascii=False))
    changed = changed_since_confirmed(project, confirmed)
    print("done.json: " + ("CHANGED, " + changed if changed else "unchanged"))
    return 0


# --- install and uninstall --------------------------------------------------

def settings_path(project):
    return project / ".claude" / "settings.local.json"


def read_settings(project):
    path = settings_path(project)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object" % path)
    return data


def is_ours(handler):
    return any(str(part).replace("\\", "/").endswith("/" + SCRIPT_NAME)
               for part in handler.get("args", []))


def without_our_hooks(settings):
    hooks = {}
    for event, groups in settings.get("hooks", {}).items():
        kept = []
        for group in groups:
            handlers = [h for h in group.get("hooks", []) if not is_ours(h)]
            if handlers or not group.get("hooks"):
                kept.append(dict(group, hooks=handlers))
        if kept:
            hooks[event] = kept
    result = {name: value for name, value in settings.items() if name != "hooks"}
    if hooks:
        result["hooks"] = hooks
    return result


def hook_installed(project):
    try:
        settings = read_settings(project)
    except (OSError, ValueError):
        return False
    return settings != without_our_hooks(settings)


def command_install(project):
    script = Path(os.path.abspath(__file__))
    try:
        relative = script.relative_to(project).as_posix()
        location = "${CLAUDE_PROJECT_DIR}/" + relative
    except ValueError:
        location = script.as_posix()
    settings = without_our_hooks(read_settings(project))
    for event, options in HOOK_EVENTS.items():
        group = {"hooks": [{
            "type": "command",
            "command": sys.executable,
            "args": ["-I", "-B", location, "hook"],
            "timeout": options["timeout"],
        }]}
        settings.setdefault("hooks", {}).setdefault(event, []).append(group)
    write_json(settings_path(project), settings)
    print("Installed the Stop hook in %s" % settings_path(project))
    print("Undo with: uninstall")
    return 0


def command_uninstall(project):
    path = settings_path(project)
    settings = read_settings(project)
    cleaned = without_our_hooks(settings)
    if cleaned == settings:
        print("No done-gate hook found in %s" % path)
        return 0
    if cleaned:
        write_json(path, cleaned)
    else:
        path.unlink()
    print("Removed the Stop hook from %s" % path)
    return 0


def main(arguments=None):
    if (arguments if arguments is not None else sys.argv[1:])[:1] == ["hook"]:
        return command_hook()
    commands = {"confirm": command_confirm, "clear": command_clear, "check": command_check,
                "status": command_status, "install": command_install,
                "uninstall": command_uninstall}
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=sorted(commands))
    parser.add_argument("--project", help="project folder, default: current folder")
    options = parser.parse_args(arguments)
    # Person-facing commands follow the current folder, not the hook variable.
    project = project_dir(options.project or os.getcwd())
    try:
        return commands[options.command](project)
    except (CheckError, OSError, ValueError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
