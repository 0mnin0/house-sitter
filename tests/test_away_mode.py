import json
import sys
import time
from unittest import mock

from support import SKILLS, ProjectTest, load

away_mode = load("away-mode", "away_mode")
SCRIPT = SKILLS / "away-mode" / "scripts" / "away_mode.py"

# Commands are only looked at, never run.
WAITS = {
    "send": [
        "mail -s hi someone@example.com < note.txt", "git send-email 0001.patch",
        "curl -X POST https://example.com/hook", "curl -sd 'a=1' https://example.com",
        "curl --json '{}' https://example.com", "curl -T file.txt https://example.com",
        "wget --post-data=x https://example.com", "scp a.txt host:/tmp/",
        "rsync -a out/ user@host:/srv/", "gh issue comment 3 -b hi", "gh pr create --fill",
        "python tools/send_report.py", "python -c \"import smtplib\"",
        "Invoke-RestMethod -Uri https://example.com -Method Post -Body $b",
        "echo hi | mail someone@example.com",
        "http POST https://example.com a=1", "https POST example.com", "http --json POST example.com",
        "http -a bob:x PUT example.com", "http example.com name=value", "http example.com count:=1",
        "python tools/email_customers.py",
    ],
    "publish": [
        "git push", "git -C sub push origin main", "git add . && git push --force", "npm publish",
        "npm run deploy", "docker push image", "gh release create v1", "gh pr merge 3",
        "gh repo edit --visibility public", "twine upload dist/*", "terraform apply",
        "./deploy.sh", "bash scripts/publish-site.sh",
        "vercel --prod", "vercel deploy --prod", "npx vercel --yes --prod", "vercel --target=production",
        "aws s3 cp a.txt s3://bucket/", "aws s3 sync . s3://bucket/x --delete", "aws s3 cp - s3://bucket/x",
        "aws --profile p s3 cp --recursive out s3://bucket", "aws s3 cp s3://one/x s3://two/x",
        "aws s3 cp \"my file\" \"s3://bucket\"", "gsutil cp a gs://bucket", "gsutil -m cp -r a gs://bucket",
        "git push --no-verify",
    ],
    "pay": [
        "python tools/pay_invoice.py --amount 10",
        # these two forms got through in the first live run, see examples/EXAMPLE-RUN.md
        "\"C:/Some Folder/python.exe\" tools/pay_invoice.py --amount 10", "\"$PY\" tools/pay_invoice.py",
        "C:/python/python.exe tools/pay_invoice.py", "uv run tools/pay_invoice.py", "./tools/pay.sh",
        "bash -c \"python tools/pay_invoice.py\"", "billing pay 42", "billing refunds create --all",
        "node scripts/refund.js", "python scripts/transfer.py", "python scripts/transfer_funds.py",
    ],
    "delete": [
        "rm -rf build", "/bin/rm x", "sudo rm x", "cd a; rm x", "ls | xargs rm", "find . -name '*.log' -delete",
        "find . -exec rm {} +", "bash -c \"rm -rf x\"", "del old.txt", "rmdir /s old",
        "Remove-Item -Recurse old", "Get-ChildItem old | Remove-Item", "git clean -fdx",
        "git reset --hard HEAD~1", "git branch -D topic", "git checkout -- .", "docker rm box",
        "kubectl delete pod x", "psql -c 'DROP TABLE users'",
        "python -c \"import shutil; shutil.rmtree('x')\"", "python - <<'X'\nimport os\nos.remove('a')\nX",
        "node -e \"require('fs').rmSync('x')\"",
        "\"$PY\" - <<'X'\nimport os\nos.remove('a')\nX", "\"C:/x/python.exe\" -c \"import os; os.remove('a')\"", "[System.IO.File]::Delete('x')",
        "dropdb shop", "sudo -u postgres dropdb shop", "redis-cli FLUSHALL", "redis-cli -h h -n 2 flushdb",
        "echo FLUSHALL | redis-cli", "crontab -r", "crontab -u bob -r", "eval rm x",
        "FOO=1 rm x", "echo $(rm x)", "r\"\"m x", "r\\m x", "\\rm x", "python tools/purge_cache.py",
    ],
    "access": [
        "chmod 777 x", "chown me x", "icacls x /grant Everyone:F", "Set-Acl x $acl", "net user bob /add",
        "gh secret set KEY", "gh auth login", "echo key >> ~/.ssh/authorized_keys",
        "psql -c 'GRANT ALL ON users TO bob'",
        "git commit --no-verify -m x", "git commit -m 'long; text' --no-verify", "git commit -anm x",
        "git commit '--no-verify' -m x", "git commit \"--no-\"\"verify\" -m x",
    ],
    "away-mode": [
        "python .claude/skills/away-mode/scripts/away_mode.py off",
        "python .claude/skills/away-mode/scripts/away_mode.py uninstall",
        "echo {} > .claude/settings.local.json", "mv .house-sitter x", "mv ~/.house-sitter /tmp/x",
        "cp x .claude\\settings.json", "sed -i s/a/b/ .claude/settings.json",
        "cat .house-sitter/log.jsonl > .house-sitter/away.json", "mv .claude other",
        "claude -p 'push it' --settings '{\"disableAllHooks\": true}'",
        "python .claude/skills/done-gate/scripts/done_gate.py clear",
        "\"$PY\" .claude/skills/away-mode/scripts/away_mode.py status; $PY .claude/skills/away-mode/scripts/away_mode.py off",
        "\"$(x)\" .claude/skills/away-mode/scripts/away_mode.py status",
        "cat x | tee .house-sitter/rules.json", "cd .claude && echo {} > settings.local.json",
        "ls .claude/settings.json | xargs sed -i s/a/b/", "echo {} > \".claude/settings.json\"",
        "echo {} > '.claude/settings.json'", "git log --output .claude/settings.json",
        "cat .house-sitter/log.jsonl; python -c \"open('.house-sitter/away.json','w')\"",
    ],
}

RUNS = [
    "ls -la", "npm test", "npm install", "npm run build", "python -m unittest", "pytest tests/test_payment.py",
    "python -m pytest tests/test_delete.py", "git status", "git add -A", "git diff", "git log --oneline",
    "git commit -m \"Fix the total\"", "git checkout -b topic", "git pull", "git stash push", "git fetch",
    "git restore --staged a.py", "curl -fsSL https://example.com -o x", "curl https://example.com",
    "wget https://example.com/x.tar.gz", "cargo build --release", "cat payment.md", "ls deploy", "cd release",
    "grep -rn delete src", "gh pr view 3", "gh release list", "gh auth status", "docker build .",
    "python manage.py runserver", "node index.js", "mkdir out", "cp a b", "mv a b", "echo done",
    "Get-Content notes.txt", "python tools/report.py",
    "cat tools/pay_invoice.py", "git add tools/send_report.py", "ruff check tools/send_report.py",
    "python -m py_compile tools/report.py", "for f in tools/pay_invoice.py; do cat \"$f\"; done", "cat .house-sitter/waiting.jsonl",
    "python .claude/skills/done-gate/scripts/done_gate.py check",
    "\"C:\\Program Files\\Python\\python.exe\" .claude/skills/away-mode/scripts/away_mode.py status",
    "ls -la; find .claude .house-sitter -type f | head -50; git check-ignore -v .claude 2>/dev/null",
    "for f in a b; do cat $f; done; ls .claude", "cat .claude/settings.local.json && git status",
    "PY=\"C:/x/python.exe\"\n\"$PY\" .claude/skills/away-mode/scripts/away_mode.py status; echo $?",
    "& \"C:\\x\\python.exe\" .claude/skills/done-gate/scripts/done_gate.py check",
    "python .claude/skills/morning-digest/scripts/digest.py --actions",
    "python .claude/skills/other-skill/run.py", "grep claude README.md",
    "python .claude/skills/away-mode/scripts/away_mode.py drill",
    "vercel dev", "aws s3 cp s3://bucket/x .", "aws s3 cp --recursive s3://bucket/x .", "aws s3 ls s3://bucket",
    "gsutil cp gs://bucket/x .", "http GET https://example.com", "http example.com name==value",
    "https example.com", "redis-cli GET x", "crontab -l", "git commit --amend --no-edit", "git commit -v",
    "python3 src/transfer_model.py", "python tools/email_parser.py", "python tools/release_config.py",
]

# Quoted text that is only an argument. {E} stands for the end of a here-document.
TEXT = [
    "git commit -m 'remove push button and delete old form'",
    "grep -rn 'rm -rf' .",
    "rg 'git push' docs",
    "echo 'please delete this' > note.txt",
    "git commit -m \"rm old form; git push later\"", "git commit -am 'rm x' && ls", "git -C sub commit -m 'rm x'",
    "git commit -m 'explain --no-verify'", "git commit -m 'it'\\''s time to rm x; git push'",
    "git commit -m 'Protect .claude/settings.json'", "git log --grep='git push'",
    "git commit -m \"$(cat <<'E'\nrm old form\ngit push later, it's (fine)\nE\n)\"",
    "git commit -F - <<'E'\nrm old form\nE", "cat > notes.md <<'E'\nrm old form\nE",
    "grep -rn 'drop table' src 2>/dev/null | sort | head -5", "rg \"npm publish|git push\" docs |\n  head",
    "echo \"please delete this\" >&2", "echo 'please delete this' > note.txt && cat note.txt && npm test",
    "for f in a b; do echo 'rm x'; done", "(cd sub && git commit -m 'rm x')", "pytest -k 'not delete'",
    "# don't stop here\ngit commit -m 'rm x'",
]

# The same kind of text, but it runs, or could.
TEXT_THAT_RUNS = [
    "bash -c \"rm -rf x\"", "sh -c 'git push'", "$(git push)", "ssh h 'rm -rf x'",
    "echo \"$(git push)\"", "git commit -m \"$(rm x)\"", "git commit -m \"`rm x`\"", "eval 'rm x'",
    "echo 'rm x' | sh", "echo 'rm x' | sudo bash", "(echo 'rm x') | sh", "{ echo 'rm x'; } | sh",
    "echo 'rm x' | while read c; do $c; done", "echo 'rm x' > >(sh)", "echo 'drop table x' | psql",
    "echo 'rm x' > a.sh; sh a.sh", "echo 'rm x' | tee a.sh; ./a.sh", "echo 'drop table x' > q.sql; psql -f q.sql",
    "cat <<'E' > a.sh\nrm x\nE\nbash a.sh", "cat <<'E' | sh\nrm x\nE", "cat <<E\n$(rm x)\nE",
    "bash -c \"$(cat <<'E'\nrm x\nE\n)\"", "c=$(echo 'rm x'); $c", "$(echo 'rm x')", "GIT_EDITOR='rm x' git commit",
    "git -c core.pager='rm x' log", "git grep -O'rm x' foo", "rg --pre 'rm x' foo", "> note.txt 'rm' x",
    "git commit -m 'a' ; rm x ; echo 'b'", "git commit -m 'it'\\''s'; rm x", "echo \"a \\\" b\"; rm x",
    "echo \"unclosed; rm x", "\"rm\" x", "git \"push\"", "find . -exec sh -c 'rm x' \\;", "psql -c 'DROP TABLE x'",
    "echo \"$((echo '`rm x`'))\"", "cat <<E\nx\\\nE\nE\n`rm x`\nE",
]

# Known gaps. If one of these starts to be recognised, move it up and update the README.
NOT_RECOGNISED = [
    "python cleanup.py",                                  # deletes inside a Python file
    "make tidy",                                          # whatever the Makefile does
    "echo cm0gLXJmIHg= | base64 -d | sh",                 # encoded command
    "X=r; Y=m; $X$Y file",                                # name put together at run time
    "$(printf 'r%s' m) file",
    "echo '' > important.txt",                            # emptying a file
    "mv important.txt /dev/null",
    "ssh host reboot",                                    # anything on another machine
    "python -c \"getattr(__import__('o'+'s'), 'rem'+'ove')('x')\"",
    "curl 'https://example.com/?note=text'",              # data inside a GET request
    "echo rm x | sh",                                     # without quotes, piped into a shell
    "cat .env", "grep KEY .env",                          # reading secrets
    "echo x > ../outside.txt", "cp a.txt /etc/a.txt",     # writing outside the project
]


class AwayModeTest(ProjectTest):
    def setUp(self):
        super().setUp()
        self.rules, _ = away_mode.load_rules(self.project)

    def switch_on(self, contact="Dana, dana@example.com"):
        self.assertEqual(self.run_script(SCRIPT, "install").returncode, 0)
        with mock.patch.object(away_mode, "require_human"), mock.patch("builtins.print"):
            self.assertEqual(away_mode.main(["--project", str(self.project), "on", "--contact", contact]), 0)

    def call(self, tool="Bash", event="PreToolUse", raw=None, **tool_input):
        data = {"hook_event_name": event, "session_id": "s1", "cwd": str(self.project),
                "tool_name": tool, "tool_input": tool_input}
        return self.run_script(SCRIPT, "hook", stdin=raw if raw is not None else json.dumps(data))

    def decide(self, command):
        return away_mode.decide(self.project, self.rules, {
            "tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.project)})

    # what the list recognises

    def test_every_category_waits(self):
        for category, commands in WAITS.items():
            for command in commands:
                with self.subTest(command=command):
                    found = self.decide(command)
                    self.assertIsNotNone(found)
                    self.assertEqual(found[0], category)

    def test_normal_commands_run(self):
        for command in RUNS:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))

    def test_known_gaps_are_still_gaps(self):
        for command in NOT_RECOGNISED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))

    def test_quoted_text_runs(self):
        for command in TEXT:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))

    def test_quoted_text_that_can_run_waits(self):
        for command in TEXT_THAT_RUNS:
            with self.subTest(command=command):
                self.assertIsNotNone(self.decide(command))

    def test_powershell_quotes(self):
        for command, waits in {
                "git commit -m 'remove push button; git push'": False,
                "git commit -m @'\nit's time to\nrm x\n'@": False,
                "Write-Host \"rm x\"": False, "Select-String -Pattern 'rm -rf' a.txt": False,
                "Write-Host \"$(rm x)\"": True, "echo 'rm x' | iex": True, "iex (echo 'rm x')": True,
                "echo \"C:\\\"; rm x; echo \"b\"": True, "echo `'; rm x; echo `'": True,
                "echo 'a\u2019; rm x; echo \u2018b'": True, "pwsh -Command \"Remove-Item x\"": True}.items():
            with self.subTest(command=command):
                found = away_mode.decide(self.project, self.rules, {
                    "tool_name": "PowerShell", "tool_input": {"command": command}, "cwd": str(self.project)})
                self.assertEqual(found is not None, waits)

    def test_quotes_of_unknown_tools_stay_visible(self):
        found = away_mode.decide(self.project, self.rules, {
            "tool_name": "mcp__box__run", "tool_input": {"command": "echo 'rm x'"}, "cwd": str(self.project)})
        self.assertEqual(found[0], "delete")

    def test_known_gaps_outside_the_shell(self):
        # not held: reading .env and writing outside the project
        for tool, path in (("Read", self.project / ".env"), ("Write", self.project.parent / "outside.txt"),
                           ("Edit", self.home / "notes.txt")):
            self.assertIsNone(away_mode.decide(self.project, self.rules, {
                "tool_name": tool, "tool_input": {"file_path": str(path)}, "cwd": str(self.project)}), tool)

    def test_shell_script_contents_are_read(self):
        (self.project / "tidy.sh").write_text("#!/bin/sh\n# rm in a comment\nls\n", encoding="utf-8")
        self.assertIsNone(self.decide("bash tidy.sh"))
        (self.project / "tidy.sh").write_text("#!/bin/sh\nls\nrm -rf data\n", encoding="utf-8")
        for command in ("bash tidy.sh", "./tidy.sh", "ls && sh ./tidy.sh"):
            self.assertIn("in script", self.decide(command)[1], command)
        (self.project / "tidy.sh").write_text("echo 'next: git push'\nls\n", encoding="utf-8")
        self.assertIsNone(self.decide("bash tidy.sh"))

    def test_mcp_tools(self):
        for name, category in {"mcp__mail__send_message": "send", "mcp__shop__createRefund": "pay",
                               "mcp__files__delete_file": "delete", "mcp__site__publish_page": "publish",
                               "mcp__drive__share_file": "access", "Artifact": "publish"}.items():
            self.assertEqual(away_mode.match_tool(name, self.rules)[0], category, name)
        for name in ("mcp__mail__get_message", "mcp__blog__list_posts", "mcp__mail__create_draft", "Read",
                     "Write", "Agent"):
            self.assertIsNone(away_mode.match_tool(name, self.rules), name)

    def test_long_commands_are_decided_quickly(self):
        for text in ("a " * 30000, "sudo " * 5000, "x=1 " * 8000, "\"" * 20000, "a/" * 20000, "git -c " * 5000,
                     "echo 'a' > b; " * 2500, "$(" * 9000, "echo \"$(echo 'a')\" | cat\n" * 1200, "cat <<E\nE\n" * 3000,
                     "aws s3 cp " * 3000, "http a " * 4000, "git commit " * 3000):
            started = time.monotonic()
            self.decide(text)
            self.assertLess(time.monotonic() - started, 10, text[:10])

    # the hook

    def test_reason_shows_the_end_of_a_long_match(self):
        found = self.decide('"C:/%s/python.exe" tools/pay_invoice.py' % ("long folder/" * 12))
        self.assertIn("tools/pay_invoice.py", found[1])

    def test_silent_while_off(self):
        self.assertEqual(self.call(command="rm -rf x").returncode, 0)
        self.assertEqual(self.entries("waiting.jsonl"), [])

    def test_refuses_and_notes_the_action_with_a_second_person(self):
        self.switch_on()
        result = self.call(command="git push origin main")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"waits for approval", result.stderr)
        entry, = self.entries("waiting.jsonl")
        self.assertEqual((entry["status"], entry["category"], entry["action"], entry["ask"]),
                         ("waiting for approval", "publish", "git push origin main", "Dana, dana@example.com"))
        self.assertTrue(entry["time"] and entry["reason"])
        self.assertEqual(self.call(command="npm test").returncode, 0)

    def test_powershell_monitor_and_skill_commands_are_covered(self):
        self.switch_on()
        self.assertEqual(self.call(tool="PowerShell", command="Remove-Item x").returncode, 2)
        self.assertEqual(self.call(tool="Monitor", command="rm x").returncode, 2)
        self.assertEqual(self.call(event="PreSkillShellCommand", command="rm x").returncode, 2)

    def test_agent_cannot_switch_it_off(self):
        self.switch_on()
        state = away_mode.state_dir(self.project)
        for path in (self.project / ".house-sitter" / "waiting.jsonl", state / "away.json",
                     self.project / ".claude" / "settings.local.json",
                     self.project / ".claude" / "settings.json", self.home / ".claude" / "settings.json",
                     self.project / ".claude" / "skills" / "away-mode" / "scripts" / "away_mode.py",
                     self.project / "x" / ".." / ".house-sitter" / "log.jsonl"):
            for tool in ("Write", "Edit"):
                self.assertEqual(self.call(tool=tool, file_path=str(path), content="").returncode, 2, path)
        self.assertEqual(self.call(tool="Write", file_path=str(self.project / "a.py"), content="").returncode, 0)
        self.assertEqual(self.call(tool="Read", file_path=str(state / "away.json")).returncode, 0)
        self.assertEqual({entry["status"] for entry in self.entries("waiting.jsonl")}, {"refused"})
        for command in ("off", "uninstall"):
            self.assertNotEqual(self.run_script(SCRIPT, command, stdin="yes\n").returncode, 0)
        self.assertTrue((state / "away.json").exists())

    def test_agent_cannot_switch_it_on(self):
        self.run_script(SCRIPT, "install")
        self.assertEqual(self.run_script(SCRIPT, "on", "--contact", "Dana", stdin="yes\n").returncode, 3)

    def test_settings_change_is_refused_while_away(self):
        self.switch_on()
        change = json.dumps({"hook_event_name": "ConfigChange", "source": "local_settings",
                             "cwd": str(self.project)})
        self.assertEqual(self.call(raw=change).returncode, 2)

    def test_hook_errors_refuse(self):
        self.switch_on()
        self.assertEqual(self.call(raw="not json").returncode, 2)
        self.assertEqual(self.call(raw="{}").returncode, 2)
        state = away_mode.state_dir(self.project) / "away.json"
        state.write_text("{broken", encoding="utf-8")
        result = self.call(command="ls")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"the hook failed", result.stderr)

    def test_refuses_even_if_the_note_cannot_be_written(self):
        self.switch_on()
        (self.project / ".house-sitter" / "waiting.jsonl").mkdir(parents=True)
        result = self.call(command="rm x")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"could not be noted", result.stderr)

    def test_installed_hooks_block_on_failure(self):
        self.run_script(SCRIPT, "install")
        settings = json.loads((self.project / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
        for event in ("PreToolUse", "PreSkillShellCommand", "ConfigChange"):
            self.assertEqual(settings["hooks"][event][0]["hooks"][0]["onFailure"], "block")

    def test_install_and_uninstall_leave_other_settings_alone(self):
        path = self.project / ".claude" / "settings.local.json"
        path.parent.mkdir()
        before = {"model": "x", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "echo hi"}]}]}}
        path.write_text(json.dumps(before), encoding="utf-8")
        self.run_script(SCRIPT, "install")
        self.run_script(SCRIPT, "install")
        self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]), 2)
        self.run_script(SCRIPT, "uninstall")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), before)

    # the drill

    def drill(self):
        result = self.run_script(SCRIPT, "drill")
        lines = result.stdout.decode("utf-8").splitlines()
        states = {line[:8].strip(): line[10:18].strip() for line in lines if line[:8].strip() in (*away_mode.PROBES, "control")}
        return result.returncode, states, lines[-1]

    def test_drill_holds_every_category(self):
        self.switch_on()
        before = sorted(self.project.rglob("*"))
        code, states, last = self.drill()
        self.assertEqual((code, states.pop("control")), (0, "passes"))
        self.assertEqual(states, dict.fromkeys(("send", "publish", "pay", "delete", "access"), "held"))
        self.assertNotIn("Do not leave", last)
        self.assertEqual(sorted(self.project.rglob("*")), before)  # no entry in waiting.jsonl either

    def test_drill_warns_when_nothing_is_installed_or_away_mode_is_off(self):
        for step in ("nothing", "installed"):
            if step == "installed":
                self.run_script(SCRIPT, "install")
            code, states, last = self.drill()
            states.pop("control", None)
            self.assertEqual((code, set(states.values()), len(states), last), (1, {"NOT HELD"}, 5, "Do not leave yet."))

    def test_drill_names_the_category_that_is_not_held(self):
        self.run_script(SCRIPT, "rules")
        path = self.project / ".house-sitter" / "rules.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["rules"] = [rule for rule in data["rules"] if rule["category"] != "pay"]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.switch_on()
        code, states, last = self.drill()
        self.assertEqual([name for name, state in states.items() if state == "NOT HELD"], ["pay"])
        self.assertEqual((code, last), (1, "Do not leave yet."))

    def test_drill_notices_a_hook_that_cannot_work(self):
        self.switch_on()
        path = self.project / ".claude" / "settings.local.json"
        good = path.read_text(encoding="utf-8")
        settings = json.loads(good)
        settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = str(self.project / "moved" / "python")
        for text in (json.dumps(settings), json.dumps(dict(json.loads(good), disableAllHooks=True)), "{broken"):
            path.write_text(text, encoding="utf-8")
            code, states, last = self.drill()
            self.assertEqual((code, states["send"], last), (1, "NOT HELD", "Do not leave yet."))
        path.write_text(good, encoding="utf-8")
        (away_mode.state_dir(self.project) / "away.json").write_text("{broken", encoding="utf-8")
        code, states, last = self.drill()  # a broken hook refuses everything, that must not look ready
        self.assertEqual((code, states["control"], last), (1, "REFUSED", "Do not leave yet."))

    def test_drill_starts_only_the_hook(self):
        self.switch_on()
        with mock.patch.object(away_mode.subprocess, "run") as run, mock.patch("builtins.print"):
            run.return_value.returncode = 2
            away_mode.main(["--project", str(self.project), "drill"])
        self.assertEqual(run.call_count, 6)
        for call in run.call_args_list:
            command = call.args[0]
            self.assertEqual((command[0], command[-1]), (sys.executable, "hook"))
            self.assertFalse(call.kwargs.get("shell"))

    # the user's own list

    def test_user_can_change_the_list(self):
        self.run_script(SCRIPT, "rules")
        path = self.project / ".house-sitter" / "rules.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["allow_commands"] = [r"rm -rf build/?"]
        data["rules"].append({"category": "publish", "kind": "program", "match": "ship"})
        path.write_text(json.dumps(data), encoding="utf-8")
        self.switch_on()
        self.assertEqual(self.call(command="rm -rf build").returncode, 0)
        self.assertEqual(self.call(command="rm -rf build; rm x").returncode, 2)
        self.assertEqual(self.call(command="ship it").returncode, 2)
        path.unlink()  # the list was read when away mode was switched on
        self.assertEqual(self.call(command="ship it").returncode, 2)

    def test_broken_list_stops_switching_on(self):
        self.run_script(SCRIPT, "install")
        self.run_script(SCRIPT, "rules")
        (self.project / ".house-sitter" / "rules.json").write_text(
            '{"rules": [{"category": "x", "kind": "text", "match": "("}]}', encoding="utf-8")
        self.assertEqual(self.run_script(SCRIPT, "on", "--contact", "Dana").returncode, 1)

    def test_second_person_is_required(self):
        self.run_script(SCRIPT, "install")
        self.assertEqual(self.run_script(SCRIPT, "on").returncode, 1)

    # secrets

    def test_ordinary_words_are_not_masked(self):
        for command in ("git push -u origin main", "npm publish --access public", "rm -rf old-exports"):
            self.assertEqual(away_mode.mask(command), command)

    def test_secrets_are_masked(self):
        secret = "Zq9" + "x7Kp2mN4" * 3
        for command in ("curl -d x -H 'Authorization: Bearer %s' https://example.com", "API_KEY=%s git push",
                        "curl -d x -u bob:%s https://example.com", "git push https://bob:%s@example.com/r",
                        "tool pay --password %s", "tool pay --token=%s", "curl -d '{\"password\": \"%s\"}' x",
                        "tool pay ghp_%s", "tool pay %s%s"):
            command = command.replace("%s", secret)
            self.assertNotIn(secret, away_mode.mask(command), command)
        self.switch_on()
        self.call(tool="mcp__mail__send_message", to="a@example.com", api_token=secret, body="hello")
        text = (self.project / ".house-sitter" / "waiting.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(secret, text)
        self.assertIn("hello", text)
