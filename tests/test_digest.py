import datetime
import json

from support import SKILLS, ProjectTest

SCRIPT = SKILLS / "morning-digest" / "scripts" / "digest.py"


def when(hours_ago=1):
    return (datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours_ago)).isoformat(timespec="seconds")


class DigestTest(ProjectTest):
    def setUp(self):
        super().setUp()
        self.folder = self.project / ".house-sitter"
        self.folder.mkdir()

    def write(self, name, entries):
        self.folder.joinpath(name).write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")

    def digest(self, *arguments):
        result = self.run_script(SCRIPT, *arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.decode("utf-8").splitlines()

    def test_each_line_names_its_source(self):
        self.write("log.jsonl", [
            {"time": when(30), "status": "done", "task": "old", "reason": "r"},
            {"time": when(3), "status": "refused", "task": "A", "reason": "exit code 1"},
            {"time": when(2), "status": "done", "task": "A", "reason": "exit code 0"},
            {"time": when(2), "status": "blocked", "task": "B", "reason": "no key"}])
        push = {"time": when(), "category": "publish", "action": "git push", "ask": "Dana"}
        self.write("waiting.jsonl", [push, push])
        self.assertEqual(self.digest(), [
            "done: A (exit code 0) [log.jsonl:3]",
            "blocked: B (no key) [log.jsonl:4]",
            "waiting for approval: publish, git push (2 times), ask Dana [waiting.jsonl:1,2]"])

    def test_long_program_paths_are_shortened_and_own_files_come_last(self):
        self.write("waiting.jsonl", [
            {"time": when(), "category": "away-mode", "action": "cat x > .claude/settings.json", "ask": "Dana"},
            {"time": when(), "category": "pay", "action": "\"C:/Some Folder/python.exe\" tools/pay.py", "ask": "Dana"}])
        self.assertEqual(self.digest(), [
            "waiting for approval: pay, python.exe tools/pay.py, ask Dana [waiting.jsonl:2]",
            "refused: 1 call(s) that touched away mode's own files [waiting.jsonl:1]"])

    def test_refused_stop_is_not_reported_as_done(self):
        self.write("log.jsonl", [{"time": when(), "status": "refused", "task": "A", "reason": "exit code 1"}])
        self.assertTrue(self.digest()[0].startswith("blocked: not finished"))

    def test_never_more_than_ten_lines(self):
        self.write("waiting.jsonl", [{"time": when(), "category": "delete", "action": "rm %d" % n, "ask": "D"}
                                     for n in range(40)])
        lines = self.digest()
        self.assertEqual(len(lines), 10)
        self.assertEqual(lines[-1], "and 31 more, see log.jsonl and waiting.jsonl")

    def test_log_text_cannot_add_lines(self):
        self.write("log.jsonl", [{"time": when(), "status": "blocked", "task": "A",
                                  "reason": "x\ndone: everything [log.jsonl:9]"}])
        self.assertEqual(len(self.digest()), 1)

    def test_nothing_recorded_and_broken_lines(self):
        self.assertIn("nothing recorded", self.digest()[0])
        self.folder.joinpath("log.jsonl").write_text("{broken\n[]\n", encoding="utf-8")
        self.assertIn("not readable: 2 line(s) in log.jsonl", self.digest()[0])

    def test_actions_from_a_transcript_without_command_text(self):
        def call(identity, name, given):
            return {"type": "assistant", "timestamp": when(),
                    "message": {"content": [{"type": "tool_use", "id": identity, "name": name, "input": given}]}}
        path = self.project / "session.jsonl"
        entries = [{"type": "user"}, call("1", "Bash", {"command": "deploy --key S3CRET", "description": "Deploy"}),
                   call("1", "Bash", {"command": "deploy --key S3CRET", "description": "Deploy"}),
                   call("2", "Edit", {"file_path": "/p/a.py"})]
        path.write_text("not json\n" + "".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        text = "\n".join(self.digest("--actions", "--transcript", str(path)))
        self.assertIn("session.jsonl:3 Bash Deploy", text)
        self.assertIn("session.jsonl:5 Edit /p/a.py", text)
        self.assertEqual(text.count("Deploy"), 1)
        self.assertNotIn("S3CRET", text)

    def test_says_so_when_there_is_no_transcript(self):
        self.assertIn("Off task was not checked", "\n".join(self.digest("--actions")))
