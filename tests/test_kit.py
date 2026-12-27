import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import kit

MARKER = "never-print-this-synthetic-value"
SAMPLE = (kit.ROOT / "examples/valid.env.sample").read_bytes()


def codes(**changes):
    env = kit.parse_env(SAMPLE)
    env.update(changes)
    return {s.split()[0] for s in kit.diagnose(env)}


class Settings(unittest.TestCase):
    def test_good(self):
        self.assertEqual(codes(), set())

    def test_singular(self):
        raw = SAMPLE.replace(b"URLS=", b"URL=").replace(b"KEYS=", b"KEY=")
        self.assertEqual(kit.diagnose(kit.parse_env(raw)), [])

    def test_alias_and_precedence(self):
        for alias in ["OPENAI_API_BASE", "OPENAI_BASE_URL"]:
            self.assertIn("E_ALIAS", codes(**{alias: kit.BASE}))
        self.assertIn("E_SHADOW", codes(OPENAI_API_KEY=MARKER))

    def test_saved_config(self):
        self.assertEqual(codes(ENABLE_PERSISTENT_CONFIG="true"), {"W_SAVED"})

    def test_policy(self):
        for name, value in [("ENABLE_OPENAI_API", "false"), ("WEBUI_AUTH", "0"),
                            ("ENABLE_FORWARD_USER_INFO_HEADERS", "true"),
                            ("ENABLE_OPENAI_API_PASSTHROUGH", "True")]:
            self.assertIn("E_POLICY", codes(**{name: value}))

    def test_url(self):
        for url in (kit.BASE[:-3], kit.BASE + "/v1", kit.BASE + "/chat/completions",
                    kit.BASE + "?key=" + MARKER, kit.BASE.replace("https:", "http:")):
            self.assertIn("E_URL", codes(OPENAI_API_BASE_URLS=url))

    def test_slots(self):
        self.assertTrue({"E_PAIRS", "E_EMPTY_URL", "E_MULTIPLE"} <=
                        codes(OPENAI_API_BASE_URLS=kit.BASE + ";"))

    def test_no_interpolation(self):
        self.assertIn("E_KEY", codes(OPENAI_API_KEYS="$LOCAL_VALUE"))

    def test_duplicate_and_limits(self):
        for raw in (SAMPLE + b"OPENAI_API_KEYS=x", b"OPENAI_API_KEY='open", b"x" * 65537):
            with self.assertRaises(kit.Problem):
                kit.parse_env(raw)

    def test_no_disclosure(self):
        for raw, expected in [(b"OPENAI_BASE_URL=" + MARKER.encode(), 1),
                              (MARKER.encode() + b"\xff", 2), (MARKER.encode(), 1)]:
            result = subprocess.run(
                [sys.executable, "kit.py", "check-env", "-"], cwd=kit.ROOT,
                input=raw, capture_output=True,
            )
            self.assertEqual(result.returncode, expected)
            self.assertNotIn(MARKER.encode(), result.stdout + result.stderr)


class Secret(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / ".local" / "key"

    def create(self, value=MARKER):
        with patch("kit.sys.stdin") as stdin, patch("kit.getpass.getpass", return_value=value):
            stdin.isatty.return_value = True
            kit.setup(self.path)

    def test_create(self):
        self.create()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        kit.check(self.path)

    def test_exclusive(self):
        self.create()
        with self.assertRaisesRegex(kit.Problem, "E_EXISTS"):
            self.create("replacement")
        self.assertEqual(self.path.read_text(), MARKER + "\n")

    def test_terminal(self):
        with patch("kit.sys.stdin") as stdin:
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(kit.Problem, "E_TERMINAL"):
                kit.setup(self.path)

    def test_invalid(self):
        for value in ("", "Bearer value", "one;two", "a\nb", "x" * 4097):
            with self.assertRaisesRegex(kit.Problem, "E_KEY"):
                self.create(value)
            self.assertFalse(self.path.exists())

    def test_permissions(self):
        self.create()
        self.path.chmod(0o640)
        with self.assertRaisesRegex(kit.Problem, "E_PERMISSIONS"):
            kit.check(self.path)
        self.path.parent.chmod(0o755)
        with self.assertRaisesRegex(kit.Problem, "E_DIRECTORY"):
            kit.check(self.path)

    def test_links(self):
        self.create()
        link = self.path.with_name("link")
        link.symlink_to(self.path)
        with self.assertRaises(kit.Problem):
            kit.check(link)
        self.path.with_name("hard").hardlink_to(self.path)
        with self.assertRaises(kit.Problem):
            kit.check(self.path)

    def test_directory_link(self):
        self.path.parent.symlink_to(self.path.parent.parent, target_is_directory=True)
        with self.assertRaisesRegex(kit.Problem, "E_DIRECTORY"):
            self.create()


@unittest.skipUnless(shutil.which("docker"), "Docker Compose unavailable")
class Profile(unittest.TestCase):
    def test_render_offline(self):
        raw = subprocess.check_output(
            ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml",
             "config", "--format", "json"], cwd=kit.ROOT,
        )
        service = json.loads(raw)["services"]["webui"]
        self.assertEqual([p["host_ip"] for p in service["ports"]], ["127.0.0.1"])
        env = service["environment"]
        self.assertFalse({"OPENAI_API_KEY", "OPENAI_API_KEYS"} & env.keys())
        self.assertEqual(kit.diagnose(dict(env, OPENAI_API_KEYS=MARKER)), [])
        self.assertEqual(env["ENABLE_SIGNUP"], "False")
        self.assertEqual(env["ENABLE_LOGIN_FORM"], "True")
        self.assertEqual(env["WEBUI_SECRET_KEY_FILE"], "/app/backend/data/.webui_secret_key")
        self.assertEqual(service["volumes"][0]["target"], "/app/backend/data")
        self.assertEqual(service["secrets"][0]["source"], "api429_key")
        self.assertEqual(Path(json.loads(raw)["secrets"]["api429_key"]["file"]), kit.KEY)
        script = service["command"][2].replace("$$", "$")
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
        self.assertIn("/run/secrets/api429_key", script)
        self.assertIn('export OPENAI_API_KEYS="$key"', script)

        # Exercise the actual wrapper with a dummy mount and an in-memory shell assertion.
        # Never execute start.sh, use a real credential or contact a daemon.
        wrapper = script.replace("/run/secrets/api429_key", "./dummy").replace(
            "exec bash start.sh", '[[ "$OPENAI_API_KEYS" == "synthetic" ]]'
        )
        self.assertNotIn("start.sh", wrapper)
        with tempfile.TemporaryDirectory() as folder:
            for value, expected in [("synthetic", 0), ("", 1), ("a;b", 1), ("a b", 1)]:
                Path(folder, "dummy").write_text(value + "\n")
                proc = subprocess.run(["bash", "-ec", wrapper], cwd=folder, capture_output=True)
                self.assertEqual(proc.returncode, expected)
                self.assertNotIn(b"synthetic", proc.stdout + proc.stderr)
