import plistlib
import unittest
from argparse import Namespace
from unittest.mock import patch

import eligibility_tool as tool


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


if __name__ == "__main__":
    unittest.main()
