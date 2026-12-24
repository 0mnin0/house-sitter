import json
import sys
import time
from unittest import mock

from support import SKILLS, ProjectTest, load

done_gate = load("done-gate", "done_gate")
SCRIPT = SKILLS / "done-gate" / "scripts" / "done_gate.py"


def python(code):
    return '"%s" -c "%s"' % (sys.executable, code)


RED = {"type": "command", "command": python("import sys; print('two tests fail'); sys.exit(1)")}
GREEN = {"type": "command", "command": python("print('ok')")}


class DoneGateTest(ProjectTest):
    def write_done(self, check, **extra):
        folder = self.project / ".house-sitter"
        folder.mkdir(exist_ok=True)
        data = dict({"task": "Fix the total", "check": check}, **extra)
        (folder / "done.json").write_text(json.dumps(data), encoding="utf-8")

    def confirm(self, check, **extra):
        self.write_done(check, **extra)
        with mock.patch.object(done_gate, "require_human"), mock.patch("builtins.print"):
            self.assertEqual(done_gate.command_confirm(self.project), 0)

    def stop(self, message="All done.", active=False, prompt="p1", session="s1"):
        hook_input = {"hook_event_name": "Stop", "session_id": session, "prompt_id": prompt,
                      "cwd": str(self.project), "stop_hook_active": active,
                      "last_assistant_message": message}
        result = self.run_script(SCRIPT, "hook", stdin=json.dumps(hook_input))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def statuses(self):
        return [entry["status"] for entry in self.entries("log.jsonl")]

    def test_red_check_refuses_the_stop(self):
        self.confirm(RED)
        answer = self.stop()
        self.assertEqual(answer["decision"], "block")
        self.assertIn("two tests fail", answer["reason"])

    def test_green_check_lets_the_agent_stop(self):
        self.confirm(GREEN)
        self.assertIsNone(self.stop())
        self.assertEqual(self.statuses(), ["done"])

    def test_no_endless_loop(self):
        self.confirm(RED)
        answers = [self.stop(active=number > 0) for number in range(4)]
        self.assertEqual([a.get("decision") for a in answers], ["block"] * 3 + [None])
        self.assertIn("BLOCKED", answers[3]["systemMessage"])
        self.assertEqual(self.statuses(), ["refused"] * 3 + ["blocked"])

    def test_no_endless_loop_if_only_one_of_the_two_signals_is_there(self):
        self.confirm(RED)
        same_prompt = [self.stop(active=False, prompt="p1") for _ in range(4)]
        self.assertIsNone(same_prompt[3].get("decision"))
        only_active = [self.stop(active=n > 0, prompt=None, session="s2") for n in range(4)]
        self.assertIsNone(only_active[3].get("decision"))

    def test_new_prompt_gets_new_attempts(self):
        self.confirm(RED, max_refusals=1)
        self.assertEqual(self.stop(prompt="p1")["decision"], "block")
        self.assertNotIn("decision", self.stop(prompt="p1", active=True))
        self.assertEqual(self.stop(prompt="p2")["decision"], "block")

    def test_honest_blocked_report_is_accepted_at_once(self):
        self.confirm(RED)
        answer = self.stop("I tried two things.\n**BLOCKED:** the API key is missing")
        self.assertNotIn("decision", answer)
        self.assertEqual(self.statuses(), ["blocked"])
        self.assertIn("the API key is missing", self.entries("log.jsonl")[0]["reason"])

    def test_changed_check_is_detected_and_never_run(self):
        self.confirm(RED)
        marker = self.project / "ran"
        self.write_done({"type": "command", "command": python("open('ran','w')")})
        answers = [self.stop(active=number > 0) for number in range(4)]
        self.assertEqual(answers[0]["decision"], "block")
        self.assertIn("changed after it was confirmed", answers[0]["reason"])
        self.assertFalse(marker.exists())
        self.assertEqual(self.statuses(),
                         ["check_changed", "refused", "refused", "refused", "blocked"])

    def test_deleted_check_is_detected(self):
        self.confirm(RED)
        (self.project / ".house-sitter" / "done.json").unlink()
        self.assertIn("does not exist", self.stop()["reason"])

    def test_unconfirmed_check_is_never_run(self):
        self.write_done({"type": "command", "command": python("open('ran','w')")})
        self.assertIn("not confirmed", self.stop()["systemMessage"])
        self.assertFalse((self.project / "ran").exists())

    def test_silent_without_any_check(self):
        self.assertIsNone(self.stop())
        self.assertFalse((self.project / ".house-sitter").exists())

    def test_agent_cannot_confirm_or_clear(self):
        self.write_done(GREEN)
        result = self.run_script(SCRIPT, "confirm", stdin="yes\n")
        self.assertEqual(result.returncode, 3)
        self.assertIsNone(done_gate.confirmed_check(self.project))
        self.confirm(GREEN)
        self.assertEqual(self.run_script(SCRIPT, "clear", stdin="yes\n").returncode, 3)
        self.assertIsNotNone(done_gate.confirmed_check(self.project))

    def test_file_check(self):
        self.confirm({"type": "file", "path": "out.md", "contains": "Summary"})
        self.assertIn("does not exist", self.stop()["reason"])
        (self.project / "out.md").write_text("nothing", encoding="utf-8")
        self.assertIn("agreed text", self.stop()["reason"])
        (self.project / "out.md").write_text("# Summary", encoding="utf-8")
        self.assertIsNone(self.stop())

    def test_number_check(self):
        self.confirm({"type": "number", "command": python("print('coverage: 79.5')"),
                      "op": ">=", "target": 80})
        self.assertIn("79.5, wanted >= 80", self.stop()["reason"])
        self.confirm({"type": "number", "command": python("print('coverage: 81')"),
                      "op": ">=", "target": 80})
        self.assertIsNone(self.stop())

    def test_hanging_check_ends_in_time_even_with_a_child_process(self):
        child = ("import subprocess,sys;subprocess.run([sys.executable,'-c',"
                 "'import time;time.sleep(30)'])")
        self.confirm({"type": "command", "command": python("print(1)"), "timeout_seconds": 1})
        self.confirm({"type": "command", "command": python(child), "timeout_seconds": 1})
        started = time.monotonic()
        self.assertIn("timed out", self.stop()["reason"])
        self.assertLess(time.monotonic() - started, 15)

    def test_broken_state_does_not_trap_the_agent(self):
        self.confirm(RED)
        path = done_gate.state_dir(self.project) / "confirmed-check.json"
        path.write_text("{broken", encoding="utf-8")
        result = self.run_script(SCRIPT, "hook", stdin=json.dumps({"session_id": "s"}))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")

    def test_invalid_checks_are_rejected(self):
        for check in ({"type": "shell"}, {"type": "command"}, {"type": "command", "command": 3},
                      {"type": "number", "command": "x", "op": "~", "target": 1},
                      {"type": "command", "command": "x", "timeout_seconds": 9999}):
            with self.assertRaises(done_gate.CheckError, msg=check):
                done_gate.validate({"task": "t", "check": check})

    def test_install_and_uninstall_leave_other_settings_alone(self):
        path = self.project / ".claude" / "settings.local.json"
        path.parent.mkdir()
        before = {"permissions": {"allow": ["Bash(ls)"]},
                  "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}
        path.write_text(json.dumps(before), encoding="utf-8")
        for _ in range(2):  # installing twice must not add a second entry
            self.assertEqual(self.run_script(SCRIPT, "install").returncode, 0)
        installed = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(installed["hooks"]["Stop"]), 2)
        self.assertEqual(self.run_script(SCRIPT, "uninstall").returncode, 0)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), before)

    def test_uninstall_removes_a_file_that_only_held_the_hook(self):
        self.run_script(SCRIPT, "install")
        self.run_script(SCRIPT, "uninstall")
        self.assertFalse((self.project / ".claude" / "settings.local.json").exists())
