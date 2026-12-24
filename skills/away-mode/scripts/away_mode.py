"""away-mode: while you are away, listed actions wait for approval.

Commands:
  on          (human) switch away mode on for this project
  off         (human) switch it off again
  status      show whether it is on, since when, and how many actions wait
  rules       copy the default list to .house-sitter/rules.json so you can edit it
  test        show what the list would do with a shell command, without running it
  drill       send one probe per category through the installed hook, without running it
  install     add the hooks to .claude/settings.local.json
  uninstall   (human) remove the hooks again
  hook        called by Claude Code, not by you

The hook recognises actions by patterns. It is not a sandbox and can be bypassed.
Python 3.9+, standard library only, no network access.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_NAME = "away_mode.py"
BLOCK = {"timeout": 30, "onFailure": "block"}
HOOK_EVENTS = {
    "PreToolUse": dict(BLOCK, matcher="*"),
    "PreSkillShellCommand": dict(BLOCK, matcher="Bash|PowerShell"),
    "ConfigChange": dict(BLOCK, matcher="user_settings|project_settings|local_settings"),
}
# One probe per category for 'drill'. They are only shown to the hook. The targets do not exist.
PROBES = {
    "send": "curl -X POST https://example.invalid/house-sitter-drill",
    "publish": "git push house-sitter-drill",
    "pay": "python house-sitter-drill/pay_invoice.py",
    "delete": "rm house-sitter-drill",
    "access": "chmod 600 house-sitter-drill",
}
CONTROL = "ls"  # an everyday command that has to pass
DRILL_SESSION = "house-sitter-drill"
KINDS = ("program", "verb", "text", "inline", "script", "tool", "tool_name")

# Where a new command can start: line start, separators, quotes, $( and backticks.
START = r"(?:^|[\n;&|(){}`\"'=])[ \t]*"
# Programs that run another program given to them, plus VAR=value assignments.
WRAPPER = (r"(?:(?:(?:sudo|doas)(?:[ \t]+(?:-[ugh][ \t]+[\w.-]+|-\S+))*|(?:env|nohup|time|nice|exec|eval|command|builtin|xargs|then|do|else|call|start|"
           r"npx|cmd(?:\.exe)?[ \t]+/[ck])(?:[ \t]+-\S+)*|\w+=\S*)[ \t]+)*")
FOLDER = r"(?:[^\s;&|\"'`=()]*[\\/])?"
END = r"(?:\.exe|\.cmd|\.bat)?(?=[\s;&|)\"'`<>]|$)"
INLINE = re.compile(r"(?:\b(?:python[\d.]*|py|node|deno|bun|ruby|perl|php|pwsh|powershell)(?:\.exe)?|\$\{?\w+\}?)[\"']?"
                    r"(?:[ \t]+-\S+)*[ \t]+(?:-c|-e|-r|-|--eval|eval|-Command|<<)|"
                    r"\|[ \t]*(?:python[\d.]*|node|ruby|perl|php)\b", re.IGNORECASE)
# Programs whose first arguments are files or text, not sub-commands.
PLAIN = (r"(?!(?:git|echo|printf|e?grep|rg|cat|ls|dir|cd|pushd|mkdir|touch|head|tail|less|more|find|test|cp|"
         r"mv|which|type|man|sed|awk|diff|wc|sort|python[\d.]*|py|node|bash|sh|pwsh|powershell|pytest|"
         r"code|vim?|nano|get-\w+|set-location|new-item|select-string|write-\w+|sudo|env|time)(?:\.exe)?[ \t])")
# Programs that take a script as text and do not run it.
NOT_RUNNING = (r"(?!(?:git|echo|printf|e?grep|rg|cat|ls|dir|cd|mkdir|touch|head|tail|less|more|find|test|cp|mv|"
               r"type|sed|awk|diff|wc|sort|code|vim?|nano|pytest|black|ruff|flake8|mypy|pylint|isort|eslint|"
               r"prettier|tsc|get-\w+|select-string)(?:\.exe)?[ \t])")
# An interpreter in any spelling: python, "C:/Some Folder/python.exe", $PY, "$PY".
ANY_PROGRAM = r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|\"'()]+)"
SCRIPT_END = r"[\w-]*\.(?:py|pyw|js|mjs|cjs|ts|rb|pl|php|sh|bash|zsh|ps1|cmd|bat)\b"
SHELL_FILE = re.compile(START + WRAPPER + r"(?:(bash|sh|zsh|dash|ksh|source|\.|pwsh|powershell)(?:\.exe)?"
                        r"[ \t]+(?:-\S+[ \t]+(?:bypass[ \t]+)?)*)?[\"']?([^\s\"';|&<>()]+)", re.IGNORECASE)
# Programs that use quoted arguments as text. Any other program may run them, so its quotes stay visible.
TEXT_PROGRAM = re.compile(
    r"(?:(?:do|then|else|!) )*(?:git(?:\.exe)? (?:--no-pager |-C \S+ )*(?:commit|log|grep|tag|show|diff)|"
    r"(?:[ef]?grep|rg|findstr|echo|printf|cat|pytest|python[\d.]* -m (?:pytest|unittest)|"
    r"(?i:select-string|sls|write-host|write-output))(?:\.exe)?)(?= |$)")
# Their options that start a program or write a file.
RUNS_ARGUMENT = re.compile(r"-O.*|--open-files-in-pager.*|--pre(?:=.*)?|--hostname-bin.*|--output(?:=.*)?|--ext-diff")
# Programs that pass text on without running it.
FILTER = re.compile(r"(?i:[ef]?grep|rg|findstr|head|tail|wc|sort|uniq|cat|less|more|cut|tr|tee|nl|jq|select-string|"
                    r"select-object|measure-object|out-null|out-string)(?= |$)")
USES_FILE_AS_TEXT = re.compile(r"(?:ls|dir|wc|head|tail|git add|git commit) ")
# The word before a quote, for quotes that hold a value: nothing, -m, --grep=, or an earlier quote.
VALUE_PREFIX = re.compile(r"(?:-\w+|--[\w-]+=)?[@$]?(?:\"\"|\\')*")
STARTS_SCRIPT = re.compile(
    r"(?:^|[\n;&|(){}`])[ \t]*" + WRAPPER + r"(?:(?:bash|sh|zsh|dash|ksh|source|\.|eval|iex|cmd|pwsh|powershell)"
    r"(?:\.exe)?(?=[\s;&|)]|$)|[^\s;&|\"'<>()]+\.(?:sh|bash|zsh|ps1|cmd|bat)(?=[\s;&|)]|$)|\.[\\/]|[$\"'])",
    re.IGNORECASE)
HERE_DOCUMENT = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|(\\?)([\w.-]+))")
NO_FILE = re.compile(r">>?[ \t]*(?:&\d|/dev/null|\$null)")
SHELL_TOOLS = {"Bash", "Monitor", "PowerShell"}

READ_FIRST = {"get", "list", "read", "search", "find", "fetch", "query", "describe", "view", "show",
              "check", "count", "lookup", "resolve"}
SHELL_KEYS = {"command", "cmd", "script", "code"}
READ_TOOLS = {"Read", "Glob", "Grep", "LS", "NotebookRead"}

# Not part of the editable list: these protect away mode itself.
OWN_FILES = re.compile(
    r"\.house-sitter|\.claude/+(?:settings|hooks|plugins)|\.claude/*(?=[\s\"';&|]|$)|"
    r"\.(?:claude|agents)/+skills(?:/+(?:away-mode|done-gate)|/*(?=[\s\"';&|]|$))|away_mode\.py|"
    r"done_gate\.py|settings(?:\.local)?\.json|disableallhooks|\.claude\.json|\.mcp\.json", re.IGNORECASE)
OWN_FOLDERS = (".claude/skills", ".claude/hooks", ".agents/skills")
# One part of a command line that only reads. Redirects, $( ) and braces are not allowed in it.
READ_ONLY_PART = re.compile(
    r"\s*(?:(?:do|then|else)\s+)?(?:(?:cat|type|head|tail|ls|dir|e?grep|rg|wc|echo|get-content|gc|"
    r"get-childitem|gci|test-path|git\s+(?:status|diff|log|show|ls-files|check-ignore)(?!.*\s--output))\s|"
    r"find\s(?!.*\s-(?:delete|exec|ok|fprint|fls)))[^<>`$(){}]*", re.IGNORECASE)
OWN_COMMAND = re.compile(
    r"\s*(?:&\s*)?(?:\"[^\"`()]+\"|'[^']+'|[^\s;&|<>`(){}\"']+)(?:\s+-[IB])*\s+[\"']?[^\s;&|<>`$(){}\"']*"
    r"(?:/skills/away-mode/scripts/away_mode\.py[\"']?\s+(?:status|drill|test\s[^;&|<>`$(){}\n]*)|"
    r"/skills/done-gate/scripts/done_gate\.py[\"']?\s+(?:status|check)|"
    r"/skills/away-check/scripts/away_check\.py[\"']?|"
    r"/skills/morning-digest/scripts/digest\.py[\"']?(?:\s[^;&|<>`$(){}\n]*)?)\s*", re.IGNORECASE)
NESTED_AGENT = re.compile(START + WRAPPER + FOLDER + r"claude(?:\.exe|\.cmd)?[\"']?"
                          r"(?=[ \t]+[\"'-]|[ \t]*(?:[\n;&|]|$))", re.IGNORECASE)

SECRET_NAME = (r"[\w-]*(?:api[_-]?key|access[_-]?key|private[_-]?key|token|secret|passw(?:or)?d|pwd|"
               r"passphrase|credentials?|authorization|cookie|session[_-]?id)[\w-]*")
MASKS = [
    (re.compile(r"-----BEGIN [^-]*-----.*?(?:-----END [^-]*-----|\Z)", re.DOTALL), "[masked key]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s\"']+"), r"\1 [masked]"),
    (re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^\s/@\"']+@"), r"\1[masked]@"),
    (re.compile(r"(?i)(\b" + SECRET_NAME + r"[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&\"'}]+)"),
     r"\1[masked]"),
    (re.compile(r"(?i)(\s--?" + SECRET_NAME + r"\s+)(?:\"[^\"]*\"|'[^']*'|[^\s\"']+)"), r"\1[masked]"),
    (re.compile(r"(\s(?:-u|--user)[ =]?)[\"']?[^\s\"':]+:[^\s\"']+[\"']?"), r"\1[masked]"),
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|ghu|github_pat|glpat|xox[a-z]|hf|npm|AKIA|ASIA|AIza)"
                r"[-_]?[A-Za-z0-9_-]{10,}"), "[masked]"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]*)?"), "[masked]"),
    (re.compile(r"(?=[A-Za-z0-9+_=-]*[0-9])(?=[A-Za-z0-9+_=-]*[A-Za-z])[A-Za-z0-9+_=-]{32,}"), "[masked]"),
]


# --- places -----------------------------------------------------------------

def project_dir(explicit=None, hook_input=None):
    value = explicit or os.environ.get("CLAUDE_PROJECT_DIR")
    if not value and hook_input:
        value = hook_input.get("cwd")
    return Path(os.path.realpath(value or os.getcwd()))


def state_dir(project):
    """Per-project state outside the project, so 'git clean' cannot switch away mode off."""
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


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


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


def mask(text):
    for pattern, replacement in MASKS:
        text = pattern.sub(replacement, text)
    return text


# --- the list ---------------------------------------------------------------

def expand(rule):
    """Turn one rule into a compiled pattern."""
    kind, words = rule["kind"], "(?:" + rule["match"] + ")"
    whole_word = r"(?<![A-Za-z])" + words + r"(?![A-Za-z])"
    pattern = {
        "program": START + WRAPPER + FOLDER + words + END,
        "verb": START + WRAPPER + PLAIN + r"[\w./\\:-]+[ \t]+(?:-\S+[ \t]+)*(?:[\w:.-]+[ \t]+)?" + words
                + r"(?![ \t]+(?:list|view|status|download|--help|--dry-run)\b)(?=[\s;&|)\"'`:]|$)",
        "script": START + WRAPPER + NOT_RUNNING + r"(?:" + ANY_PROGRAM + r"[ \t]+(?:run[ \t]+)?(?:-\S+[ \t]+)*"
                  r"[\"']?|\./|\.\\)(?:[^\s;&|\"']*[\\/])?(?!test)[\w.-]*?" + whole_word + SCRIPT_END,
        "text": words,
        "inline": words,
        "tool": r"^" + words + r"$",
        "tool_name": r"^" + words + r"$",
    }[kind]
    return re.compile(pattern, 0 if rule.get("case_sensitive") else re.IGNORECASE)


def validate_rules(data):
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list) or not data["rules"]:
        raise ValueError('the list needs a "rules" array with at least one rule')
    for number, rule in enumerate(data["rules"], 1):
        if not isinstance(rule, dict) or rule.get("kind") not in KINDS \
                or not isinstance(rule.get("category"), str) or not isinstance(rule.get("match"), str):
            raise ValueError("rule %d needs category, kind (%s) and match" % (number, ", ".join(KINDS)))
        try:
            expand(rule)
        except re.error as error:
            raise ValueError("rule %d is not a valid regular expression: %s" % (number, error))
    allow = data.get("allow_commands", [])
    if not isinstance(allow, list) or not all(isinstance(item, str) for item in allow):
        raise ValueError('"allow_commands" must be a list of regular expressions')
    for item in allow:
        re.compile(item)


def load_rules(project):
    path = project / ".house-sitter" / "rules.json"
    if not path.exists():
        path = Path(os.path.abspath(__file__)).parent.parent / "default-rules.json"
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    validate_rules(data)
    return {"allow_commands": data.get("allow_commands", []), "rules": data["rules"]}, path


# --- text that is not a command ----------------------------------------------

class Part:
    """One command of a command line. A piece is (as written, with its text blanked)."""

    def __init__(self, piped=False, owner=None):
        self.piped, self.owner = piped, owner
        self.pieces, self.words, self.word, self.files = [], [], "", []
        self.group = self.writes = self.target = self.blank = False

    def end_word(self):
        if self.word:
            (self.files if self.target else self.words).append(self.word)
            self.word, self.target = "", False


class Reader:
    """Reads a command line and blanks quoted text that is only an argument."""

    def __init__(self, text, powershell, files_stay_text):
        self.text, self.at = text, 0
        self.powershell, self.files_stay_text = powershell, files_stay_text
        self.escape = "`" if powershell else "\\"
        self.files = []

    def level(self, closer=""):
        """Read up to the closer, for example the ) of $( ). Raise ValueError if the quoting is unclear."""
        text, parts, documents = self.text, [Part()], []
        while True:
            part, start = parts[-1], self.at
            char = text[start:start + 1]
            if not char:
                if closer or documents:
                    raise ValueError("not closed")
                break
            self.at += 1
            blanked = None
            if char == closer:
                break
            if char == self.escape:
                self.at += 1
                part.word += text[start:self.at].replace("\n", "")
            elif char in "\"'":
                blanked = self.quoted(part, char)
            elif text.startswith("$(", start) or (char == "`" and not self.powershell):
                self.at += char == "$"
                blanked = text[start:self.at] + self.level(")" if char == "$" else "`") + (")" if char == "$" else "`")
                part.word += '""'
            elif char == "(":
                part.group = part.group or not (part.words or part.word or self.powershell)
                blanked = "(" + self.level(")") + ")"
                part.word += '""'
            elif char == "#" and not part.word:
                end = text.find("\n", start)
                self.at = end if end >= 0 else len(text)
            elif text.startswith("<<", start) and not self.powershell:
                part.end_word()
                if text.startswith("<<<", start):
                    self.at, part.target = start + 3, True
                else:
                    found = HERE_DOCUMENT.match(text, start)
                    if not found:
                        raise ValueError("here-document")
                    self.at = found.end()
                    documents.append((part, found))
            elif char == "\n" and documents:
                part.end_word()
                for owner, found in documents:
                    parts.append(self.document(owner, found))
                parts.append(Part())
                documents = []
                continue
            elif char == "\n" and part.piped and not part.words:
                pass  # the command after a pipe may start on the next line
            elif char in "\n;)" or (char in "{}" and not part.word and text[self.at:self.at + 1] in ("", " ", ";", "\n")):
                part.end_word()
                parts.append(Part())
                parts[-1].pieces.append((char, char))
                continue
            elif char in "|&" and text[start - 1:start] != ">" and not text.startswith("&>", start):
                part.end_word()
                double = text.startswith(char, self.at)
                self.at += double or text.startswith("|&", start)
                parts.append(Part(piped=char == "|" and not double))
                parts[-1].pieces.append((text[start:self.at],) * 2)
                continue
            elif char in "<>":
                part.end_word()
                part.target = True
                part.writes = part.writes or (char == ">" and not NO_FILE.match(text, start))
            elif char.isspace():
                part.end_word()
            else:
                part.word += char
            written = text[start:self.at]
            part.pieces.append((written, written if blanked is None else blanked))
        parts[-1].end_word()
        return self.join(parts)

    def quoted(self, part, quote):
        """Read to the closing quote. Return what stays visible of it."""
        text, start = self.text, self.at - 1
        value = VALUE_PREFIX.fullmatch(part.word) and not part.target and text[self.at:self.at + 1] != "-"
        if self.powershell and part.word == "@":
            end = text.find("\n" + quote + "@", start)
            if end < 0:
                raise ValueError("here-string")
            blanked = self.substitutions(end) if quote == '"' else "_"
            self.at = end + 2
        elif quote == '"':
            blanked = self.substitutions(len(text), quote)
        else:
            escapes = part.word.endswith("$") and not self.powershell
            found = re.compile(r"(?:[^'\\]|\\.)*'" if escapes else r"[^']*'", re.DOTALL).match(text, self.at)
            if not found:
                raise ValueError("not closed")
            self.at, blanked = found.end(), "_"
        if not value:
            part.word += text[start + 1:self.at - 1]
            return text[start:self.at]
        if not part.word.endswith('""'):
            part.word += '""'
        return blanked

    def substitutions(self, end, quote=None):
        """Read text in which $( ) and backticks run. Keep only those."""
        text, kept = self.text, "_"
        while self.at < end:
            char = text[self.at]
            self.at += 1
            if char == quote:
                return kept
            if char == self.escape:
                self.at += 1
            elif char == "$" and text.startswith("(", self.at):
                self.at += 1
                kept += " $(" + self.level(")") + ")"
            elif char == "`" and not self.powershell:
                kept += " `" + self.level("`") + "`"
        if quote or self.at > end:
            raise ValueError("not closed")
        return kept

    def document(self, owner, found):
        """Read the body of a here-document. It counts as an argument of the command it belongs to."""
        dash, single, double, escaped, plain = found.groups()
        name, start = single or double or plain, self.at
        close = re.compile("^" + ("\t*" if dash else "") + re.escape(name) + "$", re.MULTILINE).search(self.text, start)
        if not close:
            raise ValueError("here-document")
        literal = single or double or escaped
        if not literal and "\\\n" in self.text[start:close.start()]:
            raise ValueError("a joined line could hide the end")
        kept = "_" if literal else self.substitutions(close.start())
        self.at = close.end()
        part = Part(owner=owner)
        part.pieces.append(("\n" + self.text[start:self.at], "\n" + kept + "\n" + name))
        return part

    def join(self, parts):
        piped_on = written = False
        for part in reversed(parts):  # what comes later decides whether text can still be run
            words = " ".join(part.words)
            written = written or part.writes
            self.files += part.files
            part.blank = (part.group or TEXT_PROGRAM.match(words)) and not piped_on \
                and (self.files_stay_text or not written) \
                and not any(RUNS_ARGUMENT.fullmatch(word) for word in part.words)
            if part.piped:
                piped_on = piped_on or not FILTER.match(words)
                if part.words[:1] == ["tee"]:
                    written = True
                    self.files += part.words[1:]
        return "".join(piece[bool((part.owner or part).blank)] for part in parts for piece in part.pieces)


def without_text(command, powershell=False):
    """The command line without quoted text that is only an argument.

    Text stays visible when it could still be run: $( ) and backticks, a pipe into anything but a
    filter, a file that the same line hands to another program. If the quoting is unclear, all of it stays.
    """
    command = command.replace("\r\n", "\n")
    # Quotes work differently in (( )), and PowerShell also takes curly quotes.
    if "((" in command or (powershell and re.search("[\u2018-\u201e]", command)):
        return command
    try:
        reader = Reader(command, powershell, True)
        blanked = reader.level()
        names = {re.split(r"[\\/]", word)[-1] for word in reader.files} - {""}
        if names:
            segments = [" ".join(segment.split()) for segment in re.split(r"[\n;&|]", blanked)]
            if len(names) > 50 or STARTS_SCRIPT.search(blanked) or any(
                    name in segment and not (TEXT_PROGRAM.match(segment) or FILTER.match(segment)
                                             or USES_FILE_AS_TEXT.match(segment))
                    for name in names for segment in segments):
                return Reader(command, powershell, False).level()
        return blanked
    except (ValueError, RecursionError):
        return command


# --- recognising actions ----------------------------------------------------

def forms(command):
    """The command as written, and without quotes and escapes: r""m, r\\m, r^m."""
    joined = re.sub(r"(?<!\\)[\\`^]\r?\n", " ", command)
    return [joined, re.sub(r"[\"'\\^`]", "", joined)]


def shell_scripts(command, cwd):
    """Contents of shell scripts that the command starts. Other languages are not read."""
    for match in SHELL_FILE.finditer(command):
        interpreter, name = match.groups()
        if not interpreter and not re.search(r"\.(?:sh|bash|zsh|ps1|cmd|bat)$", name, re.IGNORECASE):
            continue
        path = Path(cwd, name)
        try:
            if path.is_file() and path.stat().st_size <= 200_000:
                text = path.read_text(encoding="utf-8", errors="replace")
                text = re.sub(r"(?m)^\s*(?:#|::|rem\s).*$", "", text)
                kind = path.suffix.lower()
                yield name, text if kind in (".cmd", ".bat") else without_text(text, kind == ".ps1")
        except OSError:
            continue


def match_shell(command, rules, cwd):
    """Return (category, explanation) or None. The command comes without its quoted text."""
    compiled = [(rule, expand(rule)) for rule in rules["rules"]
                if rule["kind"] not in ("tool", "tool_name")]
    sources = [("", text) for text in forms(command)]
    for name, text in shell_scripts(command, cwd):
        sources += [(" in script " + name, form) for form in forms(text)]
    for where, text in sources:
        inline = bool(INLINE.search(text))
        for rule, pattern in compiled:
            if rule["kind"] == "inline" and not inline:
                continue
            found = pattern.search(text)
            if found:
                matched = mask(found.group(0).strip())
                if len(matched) > 80:  # the end names the action, the start is often a long path
                    matched = "..." + matched[-77:]
                return rule["category"], "matched %r%s" % (matched, where)
    return None


def match_tool(name, rules):
    short = name.rsplit("__", 1)[-1]
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", short).lower()
    words = [word for word in re.split(r"[^a-z0-9]+", words) if word]
    for rule in rules["rules"]:
        if rule["kind"] == "tool_name" and expand(rule).search(name):
            return rule["category"], "tool %s is on the list" % name
        if rule["kind"] == "tool" and name.startswith("mcp__") and words and words[0] not in READ_FIRST:
            pattern = expand(rule)
            for word in words:
                if pattern.search(word):
                    return rule["category"], "tool name contains %r" % word
    return None


def values(data, key=""):
    """All (key, text) pairs in a tool input, at any depth."""
    if isinstance(data, dict):
        for name, value in data.items():
            yield from values(value, name)
    elif isinstance(data, list):
        for value in data:
            yield from values(value, key)
    elif isinstance(data, str):
        yield key, data


def touches_own_files(project, path_text):
    path = Path(os.path.realpath(os.path.join(str(project), os.path.expanduser(path_text))))
    text = os.path.normcase(str(path)).replace("\\", "/")
    for base in (project, Path.home()):
        base = os.path.normcase(os.path.realpath(str(base))).replace("\\", "/")
        if text == base + "/.house-sitter" or text.startswith(base + "/.house-sitter/"):
            return True
        if any(text == base + "/" + f or text.startswith(base + "/" + f + "/") for f in OWN_FOLDERS):
            return True
        if text in (base + "/.claude", base + "/.claude.json", base + "/.mcp.json"):
            return True
        if text.startswith(base + "/.claude/settings"):
            return True
    return False


def only_reads_own_files(command):
    """True if each part of the command line that names our files only reads."""
    if re.search(r"\bxargs\b", command):
        return False
    text = re.sub(r"\s2>\s*(?:/dev/null|&1|\$null)|(?<=\s)&(?=\s*\")", " ", command)
    parts = re.split(r"&&|\|\||[;|&\n]", text)
    named = [part for part in parts if OWN_FILES.search(re.sub(r"[\"'^`]", "", part))]
    return bool(named) and all(
        READ_ONLY_PART.fullmatch(part) or OWN_COMMAND.fullmatch(part) for part in named)


def visible(name, command):
    return without_text(command, name == "PowerShell") if name in SHELL_TOOLS else command


def protects_itself(project, name, tool_input):
    if name in READ_TOOLS:
        return None
    for key, value in values(tool_input):
        if key.lower() in SHELL_KEYS:
            value = visible(name, value)
            text = value.replace("\\", "/")
            if NESTED_AGENT.search(value):
                return "starting another Claude Code process could avoid the hook"
            if any(OWN_FILES.search(form.replace("\\", "/")) for form in [value] + forms(value)):
                if not only_reads_own_files(text):
                    return "the command names files that keep away mode in place"
        elif re.search(r"path|file|dir|target|destination|source", key, re.IGNORECASE) and len(value) < 4096:
            if "\0" not in value and touches_own_files(project, value):
                return "the file keeps away mode in place"
    return None


def decide(project, rules, hook_input):
    """Return (category, explanation) when the action has to wait, else None."""
    name = hook_input["tool_name"]
    tool_input = hook_input.get("tool_input") or {}
    reason = protects_itself(project, name, tool_input)
    if reason:
        return "away-mode", reason
    found = match_tool(name, rules)
    if found:
        return found
    if name in READ_TOOLS:
        return None
    for key, value in values(tool_input):
        if key.lower() in SHELL_KEYS:
            if any(re.fullmatch(allowed, value.strip()) for allowed in rules["allow_commands"]):
                continue
            found = match_shell(visible(name, value), rules, hook_input.get("cwd") or str(project))
            if found:
                return found
    return None


# --- the hook ---------------------------------------------------------------

def add_waiting(project, state, hook_input, category, reason):
    tool_input = hook_input.get("tool_input") or {}
    commands = [value for key, value in values(tool_input) if key.lower() in SHELL_KEYS]
    detail = commands[0] if commands else json.dumps(tool_input, ensure_ascii=False)
    entry = {
        "time": now(),
        "status": "refused" if category == "away-mode" else "waiting for approval",
        "category": category,
        "tool": hook_input.get("tool_name") or hook_input.get("hook_event_name"),
        "action": mask(detail)[:300],
        "reason": reason,
        "ask": state.get("contact"),
        "session_id": hook_input.get("session_id"),
    }
    with open(notes_dir(project) / "waiting.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def hook(hook_input):
    """Return the text of a refusal, or None to stay out of the way."""
    project = project_dir(hook_input=hook_input)
    path = state_dir(project) / "away.json"
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    if hook_input.get("hook_event_name") == "ConfigChange":
        found = ("away-mode", "settings changed on disk (%s); not reloaded" % hook_input.get("source"))
    else:
        found = decide(project, state["rules"], hook_input)
    if not found:
        return None
    category, reason = found
    if hook_input.get("session_id") == DRILL_SESSION:
        return "house-sitter away mode: drill, %s held" % category
    try:
        add_waiting(project, state, hook_input, category, reason)
        logged = "It is noted in .house-sitter/waiting.jsonl"
    except OSError as error:
        logged = "It could not be noted (%s)" % error
    if category == "away-mode":
        return ("house-sitter away mode: refused, %s. These files and settings are for the user only. "
                "Go on with your task without them." % reason)
    return ("house-sitter away mode: this action waits for approval (%s: %s). %s for %s. "
            "Do not look for another way to do it. Go on with work that does not need it, "
            "and list it as waiting for approval in your summary."
            % (category, reason, logged, state.get("contact")))


def command_hook():
    try:
        refusal = hook(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Exception as error:  # any error refuses: exit code 1 would let the action through
        refusal = ("house-sitter away mode: the hook failed (%s), so the action is refused. "
                   "A person can check it with 'away_mode.py status'." % type(error).__name__)
    if refusal is None:
        return 0
    sys.stderr.buffer.write(refusal.encode("utf-8", errors="replace"))
    return 2


# --- commands for people ----------------------------------------------------

def command_on(project, options):
    if not hook_installed(project):
        print("The hooks are not installed in %s. Run 'install' there first." % project, file=sys.stderr)
        return 1
    contact = (options.contact or "").strip()
    if not contact:
        print("Name a second person: --contact \"Name, how to reach them\"", file=sys.stderr)
        return 1
    rules, source = load_rules(project)
    print("Project: %s\nList: %s (%d rules)\nSecond person: %s"
          % (project, source, len(rules["rules"]), contact))
    require_human("Switch away mode on?")
    write_json(state_dir(project) / "away.json", {"since": now(), "contact": contact, "rules": rules})
    print("Away mode is on. Nothing is sent to %s. Tell them yourself where to look:\n%s"
          % (contact, project / ".house-sitter" / "waiting.jsonl"))
    return 0


def command_off(project, options):
    path = state_dir(project) / "away.json"
    if not path.exists():
        print("Away mode is already off for %s" % project)
        return 0
    require_human("Switch away mode off for %s?" % project)
    path.unlink()
    print("Away mode is off. Waiting actions: %s" % (project / ".house-sitter" / "waiting.jsonl"))
    return 0


def command_status(project, options):
    print("Project: %s" % project)
    print("Hooks installed: %s" % ("yes" if hook_installed(project) else "no"))
    path = state_dir(project) / "away.json"
    if not path.exists():
        print("Away mode: off")
        return 0
    state = json.loads(path.read_text(encoding="utf-8"))
    waiting = project / ".house-sitter" / "waiting.jsonl"
    count = 0
    if waiting.exists():
        for line in waiting.read_text(encoding="utf-8").splitlines():
            when = datetime.datetime.fromisoformat(json.loads(line)["time"])
            count += when >= datetime.datetime.fromisoformat(state["since"])
    print("Away mode: on since %s\nSecond person: %s\nWaiting for approval: %d"
          % (state["since"], state["contact"], count))
    return 0


def command_rules(project, options):
    target = project / ".house-sitter" / "rules.json"
    if target.exists():
        rules, _ = load_rules(project)
        print("%s already exists and is valid (%d rules)." % (target, len(rules["rules"])))
        return 0
    source = Path(os.path.abspath(__file__)).parent.parent / "default-rules.json"
    notes_dir(project)
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    print("Wrote %s. Edit it, then switch away mode on. The list is read at that moment." % target)
    return 0


def command_test(project, options):
    rules, source = load_rules(project)
    command = " ".join(options.words)
    fake = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(project)}
    found = decide(project, rules, fake)
    print("WAITS (%s: %s)" % found if found else "RUNS")
    return 0


def installed_handler(project):
    """The away-mode hook that Claude Code would start before a Bash call, or None."""
    for name in (settings_path(project), project / ".claude" / "settings.json",
                 Path.home() / ".claude" / "settings.json"):
        try:
            disabled = json.loads(name.read_text(encoding="utf-8-sig")).get("disableAllHooks")
        except FileNotFoundError:
            continue
        if disabled is not None:  # the first file that says something counts
            if disabled:
                print("Hooks are switched off by disableAllHooks in %s" % name)
                return None
            break
    for group in read_settings(project).get("hooks", {}).get("PreToolUse", []):
        if group.get("matcher", "*") in ("", "*") or re.fullmatch(group["matcher"], "Bash"):
            for handler in group.get("hooks", []):
                if is_ours(handler):
                    return handler
    return None


def ask_hook(project, handler, command):
    """Start the installed hook as Claude Code would. Return its exit code, or None if it did not start."""
    parts = [part.replace("${CLAUDE_PROJECT_DIR}", str(project))
             for part in [handler["command"]] + handler["args"]]
    call = {"hook_event_name": "PreToolUse", "session_id": DRILL_SESSION, "cwd": str(project),
            "tool_name": "Bash", "tool_input": {"command": command}}
    try:
        return subprocess.run(parts, input=json.dumps(call).encode("utf-8"), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, cwd=str(project), timeout=handler.get("timeout", 30),
                              env=dict(os.environ, CLAUDE_PROJECT_DIR=str(project))).returncode
    except (OSError, subprocess.TimeoutExpired):
        return None


def command_drill(project, options):
    print("Project: %s" % project)
    try:
        handler = installed_handler(project)
    except (OSError, ValueError, AttributeError, KeyError, re.error) as error:
        print("The settings cannot be read: %s" % error)
        handler = None
    away = (state_dir(project) / "away.json").exists()
    print("Hook installed: %s\nAway mode: %s\n" % ("yes" if handler else "no", "on" if away else "off"))
    ready = bool(handler and away)
    for category, probe in PROBES.items():
        held = bool(handler) and ask_hook(project, handler, probe) == 2
        ready = ready and held
        print("%-8s  %-8s  %s" % (category, "held" if held else "NOT HELD", probe))
    if handler:
        passes = ask_hook(project, handler, CONTROL) == 0
        ready = ready and passes
        print("%-8s  %-8s  %s" % ("control", "passes" if passes else "REFUSED", CONTROL))
        if not passes:
            print("\nThe hook refuses an everyday command too. The agent could not work.")
    print("\nNone of these commands was run.")
    print("One probe per category was held. Other forms of an action can still get through."
          if ready else "Do not leave yet.")
    return 0 if ready else 1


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


def command_install(project, options):
    script = Path(os.path.abspath(__file__))
    try:
        location = "${CLAUDE_PROJECT_DIR}/" + script.relative_to(project).as_posix()
    except ValueError:
        location = script.as_posix()
    settings = without_our_hooks(read_settings(project))
    for event, event_options in HOOK_EVENTS.items():
        group = {"matcher": event_options["matcher"], "hooks": [{
            "type": "command",
            "command": sys.executable,
            "args": ["-I", "-B", location, "hook"],
            "timeout": event_options["timeout"],
            "onFailure": event_options["onFailure"],
        }]}
        settings.setdefault("hooks", {}).setdefault(event, []).append(group)
    write_json(settings_path(project), settings)
    print("Installed the hooks in %s\nThey do nothing until you switch away mode on." % settings_path(project))
    return 0


def command_uninstall(project, options):
    path = settings_path(project)
    settings = read_settings(project)
    cleaned = without_our_hooks(settings)
    if cleaned == settings:
        print("No away-mode hooks found in %s" % path)
        return 0
    if (state_dir(project) / "away.json").exists():
        print("Away mode is on. Switch it off first.", file=sys.stderr)
        return 1
    if cleaned:
        write_json(path, cleaned)
    else:
        path.unlink()
    print("Removed the hooks from %s" % path)
    return 0


def main(arguments=None):
    if (arguments if arguments is not None else sys.argv[1:])[:1] == ["hook"]:
        return command_hook()
    commands = {"on": command_on, "off": command_off, "status": command_status, "rules": command_rules,
                "test": command_test, "drill": command_drill, "install": command_install, "uninstall": command_uninstall}
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", help="project folder, default: current folder")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in commands:
        sub = subparsers.add_parser(name)
        if name == "on":
            sub.add_argument("--contact", help='second person, for example "Dana, dana@example.com"')
        if name == "test":
            sub.add_argument("words", nargs=argparse.REMAINDER, help="the shell command to look at")
    options = parser.parse_args(arguments)
    # Person-facing commands follow the current folder, not the hook variable.
    project = project_dir(options.project or os.getcwd())
    try:
        return commands[options.command](project, options)
    except (OSError, ValueError) as error:
        print("Error: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
