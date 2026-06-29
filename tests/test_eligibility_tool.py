import contextlib
import io
import plistlib
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import eligibility_tool as tool


class FakeLaunchEnvironment:
    def __init__(self, plist: dict, *, open_fails: bool = False):
        self.raw = plistlib.dumps(plist, fmt=plistlib.FMT_BINARY, sort_keys=False)
        self.original_raw = self.raw
        self.open_fails = open_fails
        self.flags = 0
        self.events: list[str] = []

    def app_exists(self) -> bool:
        return True

    def console_user(self) -> str:
        self.events.append("console_user")
        return "virk"

    def read_target(self) -> tuple[bytes, dict]:
        self.events.append("read_target")
        return self.raw, plistlib.loads(self.raw)

    def target_metadata(self) -> dict[str, object]:
        self.events.append("metadata")
        return {"flags": self.flags}

    def create_backup(self, raw: bytes) -> Path:
        self.events.append("backup")
        self.backed_up_raw = raw
        return Path("backups/eligibility-test.plist")

    def write_patched(self, plist: dict, source_metadata: dict[str, object]) -> None:
        self.events.append("patch")
        self.raw = tool.patched_bytes(plist)

    def enable_immutable_lock(self) -> None:
        self.events.append("lock")
        self.flags |= tool.IMMUTABLE_FLAG

    def open_app(self, console_user: str) -> None:
        self.events.append(f"open:{console_user}")
        if self.open_fails:
            raise tool.ToolError("open failed")

    def sleep(self, seconds: float) -> None:
        self.events.append(f"sleep:{seconds}")

    def restore(self, raw: bytes, source_metadata: dict[str, object]) -> None:
        self.events.append("restore")
        self.raw = raw
        self.flags = int(source_metadata.get("flags", 0))


class EligibilityToolTests(unittest.TestCase):
    def setUp(self):
        self.plist = {
            tool.DOMAIN: {
                tool.ANSWER: 2,
                tool.STATUS: {
                    tool.COUNTRY_BILLING: 2,
                    tool.COUNTRY_LOCATION: 2,
                },
            },
            "unrelated": {"preserved": True},
        }

    def test_patched_bytes_changes_only_expected_values(self):
        patched = plistlib.loads(tool.patched_bytes(self.plist))

        self.assertEqual(tool.iron_values(patched), tool.PATCH_VALUES)
        self.assertEqual(patched["unrelated"], {"preserved": True})

    def test_iron_values_rejects_missing_domain(self):
        with self.assertRaises(tool.ToolError):
            tool.iron_values({})

    def test_launch_rejects_unsafe_hold_duration_before_system_access(self):
        with patch.object(tool, "require_root"):
            with self.assertRaisesRegex(tool.ToolError, "between 1 and 30"):
                tool.command_launch(Namespace(hold_seconds=0, yes=True))

    def test_temporary_launch_restores_after_opening_app(self):
        env = FakeLaunchEnvironment(self.plist)

        with contextlib.redirect_stdout(io.StringIO()):
            tool.run_temporary_launch(3, assume_yes=True, env=env)

        self.assertEqual(env.raw, env.original_raw)
        self.assertEqual(env.flags, 0)
        self.assertEqual(env.backed_up_raw, env.original_raw)
        self.assertIn("open:virk", env.events)
        self.assertEqual(env.events[-1], "restore")

    def test_temporary_launch_restores_when_opening_app_fails(self):
        env = FakeLaunchEnvironment(self.plist, open_fails=True)

        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(tool.ToolError, "open failed"):
                tool.run_temporary_launch(3, assume_yes=True, env=env)

        self.assertEqual(env.raw, env.original_raw)
        self.assertEqual(env.flags, 0)
        self.assertEqual(env.backed_up_raw, env.original_raw)
        self.assertIn("open:virk", env.events)
        self.assertEqual(env.events[-1], "restore")


if __name__ == "__main__":
    unittest.main()
