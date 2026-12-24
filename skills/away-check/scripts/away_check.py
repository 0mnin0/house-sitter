"""away-check: show what this Claude Code setup can reach. Reads only.

Usage:
  away_check.py                      print the report
  away_check.py --propose FILE       also write narrower settings to a new, separate file

Names are shown, values are not: no keys, tokens, headers, environment values or
command arguments. The proposal is never applied and never replaces a file.
Python 3.9+, standard library only, no network access.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

HIDDEN = "[hidden]"
MODES = {
    "default": "asks before most edits and commands",
    "manual": "asks before most edits and commands",
    "acceptEdits": "edits files and runs common file commands without asking",
    "plan": "explores and plans, edits need approval",
    "auto": "runs without routine prompts, a classifier checks actions",
    "dontAsk": "refuses everything that is not allowed in advance",
    "bypassPermissions": "skips permission prompts",
}
SHELLS = ("Bash", "PowerShell", "Monitor")


def managed_folder():
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ClaudeCode"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode")
    return Path("/etc/claude-code")


def config_folder():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def read(path, problems):
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        # The message of a JSON error has a position but no content.
        problems.append("%s could not be read (%s)" % (path, type(error).__name__))
        return {}


def as_dict(value):
    return value if isinstance(value, dict) else {}


def as_list(value):
    return value if isinstance(value, list) else []


# --- showing names without values -------------------------------------------

def plain(text, limit=60):
    """A name or path, or [hidden] if it could hold a secret."""
    text = str(text)
    if len(text) > limit or not re.fullmatch(r"[\w .:/*~\\@,()|^$+?-]+", text):
        return HIDDEN
    if re.search(r"(?=[A-Za-z_-]*\d)(?=[\d_-]*[A-Za-z])[\w-]{20,}", text) or re.search(
            r"(?i)\b(?:sk|pk|ghp|gho|github_pat|glpat|xox[a-z]|AKIA|bearer)[-_ ]?\w{6,}", text):
        return HIDDEN
    return text


def program(command):
    """Only the program's own name out of a command line."""
    words = re.findall(r"\"[^\"]*\"|'[^']*'|\S+", str(command))
    if not words or "=" in words[0]:
        return HIDDEN
    return plain(re.split(r"[\\/]", words[0].strip("\"'"))[-1], 40)


def shown_rule(rule):
    """A permission rule. Shell rules keep two words, the rest becomes '...'."""
    match = re.fullmatch(r"([\w*-]+)(?:\((.*)\))?", str(rule), re.DOTALL)
    if not match:
        return HIDDEN
    tool, inside = match.groups()
    if inside is None:
        return plain(tool, 120) if tool.startswith("mcp__") else plain(tool)
    if tool not in SHELLS:
        return "%s(%s)" % (plain(tool), plain(inside))
    words = inside.split()
    if not words:
        return "%s()" % tool
    kept = [plain(words[0], 40)]
    for word in words[1:2]:
        if re.fullmatch(r"[a-z-]*[a-z][a-z-]*|:?\*", word) and not word.startswith("-"):
            kept.append(word)
    return "%s(%s%s)" % (tool, " ".join(kept), " ..." if len(words) > len(kept) else "")


def is_broad(rule):
    return bool(re.fullmatch(r"(?:Bash|PowerShell|Monitor|Edit|Write|WebFetch|mcp__[^()]*|\*)(?:\(:?\**\))?",
                             str(rule)))


def host(url):
    try:
        return plain(urlsplit(str(url)).hostname or HIDDEN, 100)
    except ValueError:
        return HIDDEN


# --- collecting -------------------------------------------------------------

def collect(project):
    problems = []
    config = config_folder()
    managed = managed_folder()
    files = [("managed", managed / "managed-settings.json")]
    drop_ins = managed / "managed-settings.d"
    if drop_ins.is_dir():
        files += [("managed", path) for path in sorted(drop_ins.glob("*.json"))]
    files += [("local", project / ".claude" / "settings.local.json"),
              ("project", project / ".claude" / "settings.json"),
              ("user", config / "settings.json")]
    settings = [(scope, path, read(path, problems)) for scope, path in files]

    state_file = Path.home() / ".claude.json"
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        state_file = config / ".claude.json"
    state = read(state_file, problems)
    wanted = os.path.normcase(str(project)).replace("\\", "/")
    own = {}
    for path, entry in as_dict(state.get("projects")).items():
        if os.path.normcase(path).replace("\\", "/") == wanted:
            own = as_dict(entry)
    servers = [("user", state.get("mcpServers")), ("local", own.get("mcpServers")),
               ("project", read(project / ".mcp.json", problems).get("mcpServers")),
               ("managed", read(managed / "managed-mcp.json", problems).get("mcpServers"))]
    servers = [(scope, name, as_dict(server)) for scope, group in servers
               for name, server in as_dict(group).items()]
    return {"settings": settings, "servers": servers, "problems": problems}


def starting_mode(settings):
    for scope, _, data in settings:
        mode = as_dict(data.get("permissions")).get("defaultMode")
        if mode in ("auto", "bypassPermissions") and scope in ("local", "project"):
            continue  # Claude Code ignores these two values in project files
        if mode:
            return mode, scope
    return "default", "no file sets one"


def rules(settings, kind):
    return [(scope, rule) for scope, _, data in settings
            for rule in as_list(as_dict(data.get("permissions")).get(kind))]


# --- the report -------------------------------------------------------------

def report(project, found):
    settings, servers = found["settings"], found["servers"]
    lines = ["away-check for %s" % project, "", "Files read"]
    lines += ["  %-8s %s%s" % (scope, path, "" if data else "  (missing or empty)")
              for scope, path, data in settings]

    mode, scope = starting_mode(settings)
    looks = []
    lines += ["", "Permission mode at start: %s (%s)" % (plain(mode), scope),
              "  " + MODES.get(mode, "unknown mode")]
    if mode in ("bypassPermissions", "auto", "acceptEdits"):
        looks.append("Permission mode %s: %s." % (mode, MODES[mode]))

    for kind in ("allow", "ask", "deny"):
        entries = rules(settings, kind)
        lines += ["", "%s rules: %d" % (kind.capitalize(), len(entries))]
        lines += ["  %-8s %s" % (scope, shown_rule(rule)) for scope, rule in entries]
        if kind == "allow":
            looks += ["Allow rule without a limit: %s (%s)." % (shown_rule(rule), scope)
                      for scope, rule in entries if is_broad(rule)]
        if kind == "deny" and not entries:
            looks.append("There is no deny rule.")

    lines += ["", "MCP servers in files: %d" % len(servers)]
    for scope, name, server in servers:
        if server.get("url"):
            target = "%s, host %s" % (plain(server.get("type", "http")), host(server["url"]))
        else:
            target = "local program %s" % program(server.get("command", ""))
        lines.append("  %-8s %s: %s" % (scope, plain(name), target))
        for key, label in (("env", "environment variables"), ("headers", "headers")):
            names = [plain(item) for item in as_dict(server.get(key))]
            if names:
                lines.append("           %s set: %s" % (label, ", ".join(names)))
    lines.append("  Not visible here: connectors from a claude.ai account and servers that plugins bring.")
    lines.append("  Type /mcp in Claude Code to see them.")
    if servers:
        looks.append("%d MCP server(s) are set up. Which of them does this job need?" % len(servers))

    lines += ["", "Hooks"]
    count = 0
    for scope, _, data in settings:
        for event, groups in as_dict(data.get("hooks")).items():
            for group in as_list(groups):
                for handler in as_list(as_dict(group).get("hooks")):
                    handler = as_dict(handler)
                    count += 1
                    runs = host(handler["url"]) if handler.get("url") else program(handler.get("command", ""))
                    failure = plain(handler.get("onFailure", "not set"))
                    lines.append("  %-8s %s, matcher %s: %s %s, onFailure %s" % (
                        scope, plain(event), plain(as_dict(group).get("matcher") or "all"),
                        plain(handler.get("type", "?")), runs, failure))
                    if event == "PreToolUse" and handler.get("onFailure") != "block":
                        looks.append("A PreToolUse hook (%s) lets the action through when it fails." % scope)
        if data.get("disableAllHooks"):
            looks.append("disableAllHooks is set (%s). Hooks from user, project and local files may not run." % scope)
    if not count:
        lines.append("  none")

    plugins = sorted({plain(name) for _, _, data in settings
                      for name, on in as_dict(data.get("enabledPlugins")).items() if on})
    lines += ["", "Plugins switched on: %s" % (", ".join(plugins) or "none in these files")]
    names = sorted({plain(name) for _, _, data in settings for name in as_dict(data.get("env"))})
    lines.append("Environment variables set by settings: %s" % (", ".join(names) or "none"))
    folders = [plain(item, 200) for scope, item in rules(settings, "additionalDirectories")]
    lines.append("Folders outside the project: %s" % (", ".join(folders) or "none"))
    if folders:
        looks.append("%d folder(s) outside the project can be reached." % len(folders))
    sandbox = any(as_dict(data.get("sandbox")).get("enabled") is True for _, _, data in settings)
    lines.append("Sandbox for shell commands: %s" % ("on" if sandbox else "not switched on in these files"))

    lines += ["", "Worth a look before you leave"]
    lines += ["  - " + item for item in dict.fromkeys(looks)] or ["  nothing stood out"]
    lines += ["  - " + plain_problem for plain_problem in found["problems"]]
    lines += ["", "This report covers files only. Command line options and choices made in the app can differ."]
    return "\n".join(lines)


# --- the proposal -----------------------------------------------------------

def proposal(found):
    """Narrower settings as a starting point. Rules that had to be hidden are left out."""
    settings = found["settings"]
    kept = [str(rule) for _, rule in rules(settings, "allow")
            if not is_broad(rule) and shown_rule(rule) == str(rule)]
    deny = [str(rule) for _, rule in rules(settings, "deny") if shown_rule(rule) == str(rule)]
    deny += ["Read(./.env)", "Read(./.env.*)", "Read(~/.ssh/**)", "Read(~/.aws/**)",
             "Bash(git push *)", "Bash(rm *)", "Bash(curl *)", "Bash(wget *)",
             "PowerShell(git push *)", "PowerShell(Remove-Item *)"]
    deny += ["mcp__" + re.sub(r"[^A-Za-z0-9_-]", "_", name) for _, name, _ in found["servers"]
             if plain(name) != HIDDEN]
    return {"permissions": {
        "defaultMode": "dontAsk",
        "disableBypassPermissionsMode": "disable",
        "allow": list(dict.fromkeys(["Edit(./**)"] + kept)),
        "deny": list(dict.fromkeys(deny)),
    }}


def write_proposal(target, data):
    path = Path(os.path.realpath(target))
    if ".claude" in (part.lower() for part in path.parts) or \
            re.fullmatch(r"(?i)(?:managed-)?settings.*\.json|\.mcp\.json|\.claude\.json", path.name):
        raise ValueError("choose a file outside .claude that is not a settings file; nothing was written")
    with open(path, "x", encoding="utf-8") as handle:  # "x" refuses to replace a file
        handle.write(json.dumps(data, indent=2) + "\n")
    return path


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default=".", help="project folder, default: current folder")
    parser.add_argument("--propose", metavar="FILE", help="write narrower settings to this new file")
    options = parser.parse_args(arguments)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    project = Path(os.path.realpath(options.project))
    found = collect(project)
    print(report(project, found))
    if options.propose:
        try:
            path = write_proposal(options.propose, proposal(found))
        except (OSError, ValueError) as error:
            print("\nNo proposal written: %s" % error, file=sys.stderr)
            return 1
        left_out = sum(shown_rule(rule) != str(rule) or is_broad(rule)
                       for _, rule in rules(found["settings"], "allow"))
        print("\nAllow rules left out because they are wide or were shortened above: %d" % left_out)
        print("Proposal written to %s. Nothing was applied.\nRead it, take out what the job needs from "
              "\"deny\", add what it needs to \"allow\", then copy it yourself." % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
