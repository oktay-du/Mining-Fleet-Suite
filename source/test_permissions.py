import unittest
from unittest.mock import patch

import suite_link as link


class Permissions(unittest.TestCase):
    def test_mcp_health_needs_both_local_permissions(self):
        for settings in ([], {"mcp_ai": True}, {"ai": True}, {"ai": 1, "mcp_ai": True}):
            with (
                patch.object(link.fleet, "read", return_value=settings),
                patch.object(link, "health") as health,
                self.assertRaises(ValueError),
            ):
                link.Session().run("suite-status", {}, via_mcp=True)
            health.assert_not_called()
        with (
            patch.object(link.fleet, "read", return_value={"ai": True, "mcp_ai": True}),
            patch.object(link, "health", return_value={"online": False}) as health,
        ):
            self.assertEqual(link.Session().run("suite-status", {}, True), {"online": False})
            health.assert_called_once_with()
