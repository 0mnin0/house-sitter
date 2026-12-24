"""Shared helpers. Every test gets its own project folder and its own home folder."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"


def load(skill, script):
    path = SKILLS / skill / "scripts" / (script + ".py")
    spec = importlib.util.spec_from_file_location(script, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProjectTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(os.path.realpath(folder.name))
        self.home = base / "home"
        self.project = base / "my project"  # the space is on purpose
        self.home.mkdir()
        self.project.mkdir()
        self.environment = {name: value for name, value in os.environ.items()
                            if not name.startswith("CLAUDE")}
        self.environment.update(HOME=str(self.home), USERPROFILE=str(self.home))
        patcher = mock.patch.dict(os.environ, self.environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_script(self, script, *arguments, stdin="", project_variable=True):
        environment = dict(self.environment)
        if project_variable:
            environment["CLAUDE_PROJECT_DIR"] = str(self.project)
        return subprocess.run(
            [sys.executable, "-I", "-B", str(script), *arguments], input=stdin.encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.project),
            env=environment, timeout=60)

    def entries(self, name):
        path = self.project / ".house-sitter" / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
