"""Checks on the repository itself, and on the steps that need a person."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
import zipfile

from support import ROOT, SKILLS, ProjectTest, load

TEXT_FILES = [path for path in ROOT.rglob("*")
              if path.is_file() and path.suffix in (".md", ".py", ".json", ".yml", ".txt")
              and not {".git", ".claude", ".house-sitter", "__pycache__"} & set(path.relative_to(ROOT).parts)]


class RepoTest(unittest.TestCase):
    def test_skill_files_follow_the_format(self):
        for folder in SKILLS.iterdir():
            text = (folder / "SKILL.md").read_text(encoding="utf-8")
            header = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL).group(1)
            fields = dict(re.findall(r"^(\w[\w-]*): (.*)$", header, re.MULTILINE))
            self.assertEqual(fields["name"], folder.name)
            self.assertRegex(fields["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
            self.assertLessEqual(len(fields["description"]), 1024)
            self.assertNotIn(": ", fields["description"], "would break the YAML header")
            self.assertLessEqual(len(fields["compatibility"]), 500)

    def test_zip_files_match_the_skills(self):
        spec = importlib.util.spec_from_file_location("build", ROOT / "dist" / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        for skill in build.SKILLS:
            with zipfile.ZipFile(ROOT / "dist" / (skill + ".zip")) as archive:
                packed = {name: archive.read(name) for name in archive.namelist()}
            self.assertEqual(packed, build.files(skill), "run: python dist/build.py")

    def test_wording(self):
        banned = re.compile(r"\bguarantee[ds]?\b|\bfr" + r"ee\b", re.IGNORECASE)
        emoji = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")
        for path in TEXT_FILES:
            text = path.read_text(encoding="utf-8")
            if path.name != "test_repo.py":
                self.assertIsNone(banned.search(text), path)
            self.assertIsNone(emoji.search(text), path)

    def test_scripts_use_only_the_standard_library_and_no_network(self):
        allowed = {"argparse", "datetime", "hashlib", "json", "os", "pathlib", "re", "signal", "subprocess",
                   "sys", "tempfile", "urllib"}
        for path in SKILLS.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            modules = set(re.findall(r"^(?:import|from) (\w+)", text, re.MULTILINE))
            self.assertLessEqual(modules, allowed, path)
            self.assertNotIn("urllib.request", text)


@unittest.skipIf(os.name == "nt", "needs a pseudo terminal; checked by hand on Windows")
class PersonTest(ProjectTest):
    def answer(self, script, arguments, text, extra=None):
        import pty
        main, other = pty.openpty()
        process = subprocess.Popen(
            [sys.executable, "-B", str(script), *arguments], stdin=other, stdout=other, stderr=other,
            cwd=str(self.project), env=dict(self.environment, **(extra or {})))
        os.close(other)
        os.write(main, text)
        output = b""
        try:
            while True:
                part = os.read(main, 4096)
                if not part:
                    break
                output += part
        except OSError:  # Linux reports the closed terminal this way
            pass
        os.close(main)
        return process.wait(timeout=30), output.decode("utf-8", errors="replace")

    def test_a_person_switches_on_and_off(self):
        away_mode = load("away-mode", "away_mode")
        script = SKILLS / "away-mode" / "scripts" / "away_mode.py"
        self.run_script(script, "install")
        state = away_mode.state_dir(self.project) / "away.json"
        on = ["on", "--contact", "Dana"]
        self.assertEqual(self.answer(script, on, b"no\n")[0], 1)
        self.assertEqual(self.answer(script, on, b"yes\n", {"CLAUDECODE": "1"})[0], 3)
        self.assertFalse(state.exists())
        self.assertEqual(self.answer(script, on, b"yes\n")[0], 0)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["contact"], "Dana")
        self.assertEqual(self.answer(script, ["off"], b"yes\n")[0], 0)
        self.assertFalse(state.exists())

    def test_a_person_confirms_the_check(self):
        folder = self.project / ".house-sitter"
        folder.mkdir()
        (folder / "done.json").write_text(json.dumps(
            {"task": "t", "check": {"type": "file", "path": "out.md"}}), encoding="utf-8")
        script = SKILLS / "done-gate" / "scripts" / "done_gate.py"
        code, output = self.answer(script, ["confirm"], b"yes\n")
        self.assertEqual(code, 0, output)
        self.assertIn("It fails now", output)
