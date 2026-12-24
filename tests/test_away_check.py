import json
import os

from support import SKILLS, ProjectTest, load

away_check = load("away-check", "away_check")
SCRIPT = SKILLS / "away-check" / "scripts" / "away_check.py"

SECRETS = {
    "env": "Kx81hunter2value", "header": "Bearer hdr-77-secret", "url": "urlsecret99", "arg": "argsecret42",
    "rule": "rulesecret55", "hook": "hooksecret66", "user": "urluser:urlpass", "inline": "sk-abcdefghijk123",
}


class AwayCheckTest(ProjectTest):
    def setUp(self):
        super().setUp()
        (self.home / ".claude").mkdir()
        (self.project / ".claude").mkdir()
        self.write(self.home / ".claude" / "settings.json", {
            "env": {"SHOP_API_KEY": SECRETS["env"]},
            "permissions": {"defaultMode": "bypassPermissions",
                            "allow": ["Bash", "Bash(npm run test)", "mcp__mail",
                                      "Bash(curl -H 'X-Key: %s' *)" % SECRETS["rule"],
                                      "Bash(TOKEN=%s deploy)" % SECRETS["rule"],
                                      "Bash(mysql -p%s *)" % SECRETS["rule"]]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "guard.sh --key %s" % SECRETS["hook"]},
                {"type": "http", "url": "https://hooks.example.com/%s" % SECRETS["url"]}]}]},
            "enabledPlugins": {"notes@market": True, "off@market": False}})
        self.write(self.project / ".claude" / "settings.json", {
            "permissions": {"defaultMode": "auto", "additionalDirectories": ["../other"]}})
        self.write(self.home / ".claude.json", {"mcpServers": {
            "mail": {"type": "http", "url": "https://%s@mail.example.com/mcp?key=%s" % (SECRETS["user"], SECRETS["url"]),
                     "headers": {"Authorization": SECRETS["header"]}}},
            "projects": {str(self.project): {"mcpServers": {
                "db": {"command": "/opt/db-server", "args": ["--pass", SECRETS["arg"]],
                       "env": {"DB_PASSWORD": SECRETS["env"]}},
                SECRETS["inline"]: {"command": "x"}}}}})

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def snapshot(self):
        return {str(path): (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else None
                for base in (self.home, self.project) for path in base.rglob("*")}

    def assert_no_secret(self, text):
        for name, secret in SECRETS.items():
            self.assertNotIn(secret, text, name)

    def test_shows_names_but_no_values_and_changes_nothing(self):
        before = self.snapshot()
        result = self.run_script(SCRIPT)
        text = result.stdout.decode("utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("SHOP_API_KEY", "DB_PASSWORD", "Authorization", "mail.example.com", "db-server", "guard.sh",
                     "notes@market", "../other", "Bash(npm run ...)", "Bash(curl ...)"):
            self.assertIn(name, text)
        self.assertNotIn("off@market", text)
        self.assert_no_secret(text)
        self.assertEqual(self.snapshot(), before)

    def test_project_file_cannot_set_auto_mode(self):
        text = self.run_script(SCRIPT).stdout.decode("utf-8", errors="replace")
        self.assertIn("Permission mode at start: bypassPermissions (user)", text)

    def test_points_out_wide_access(self):
        text = self.run_script(SCRIPT).stdout.decode("utf-8", errors="replace").split("Worth a look")[1]
        for part in ("bypassPermissions", "without a limit: Bash ", "without a limit: mcp__mail", "no deny rule",
                     "lets the action through when it fails"):
            self.assertIn(part, text)

    def test_proposal_is_a_separate_file_without_secrets(self):
        before = self.snapshot()
        result = self.run_script(SCRIPT, "--propose", "proposal.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (self.project / "proposal.json").read_text(encoding="utf-8")
        self.assert_no_secret(text)
        data = json.loads(text)["permissions"]
        self.assertEqual(data["defaultMode"], "dontAsk")
        self.assertNotIn("Bash", data["allow"])
        self.assertIn("mcp__mail", data["deny"])
        after = self.snapshot()
        after.pop(str(self.project / "proposal.json"))
        self.assertEqual(after, before)

    def test_proposal_never_touches_settings_or_existing_files(self):
        (self.project / "mine.json").write_text("mine", encoding="utf-8")
        before = self.snapshot()
        for target in (".claude/settings.json", ".claude/new.json", "settings.local.json", ".mcp.json", "mine.json",
                       str(self.home / ".claude" / "settings.json")):
            self.assertEqual(self.run_script(SCRIPT, "--propose", target).returncode, 1, target)
        self.assertEqual(self.snapshot(), before)

    def test_works_without_any_settings(self):
        for path in (self.home / ".claude.json", self.home / ".claude" / "settings.json",
                     self.project / ".claude" / "settings.json"):
            os.remove(path)
        result = self.run_script(SCRIPT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"default (no file sets one)", result.stdout)

    def test_broken_file_is_named_without_its_content(self):
        (self.home / ".claude.json").write_text('{"mcpServers": %s' % SECRETS["env"], encoding="utf-8")
        text = self.run_script(SCRIPT).stdout.decode("utf-8", errors="replace")
        self.assertIn("could not be read", text)
        self.assert_no_secret(text)
