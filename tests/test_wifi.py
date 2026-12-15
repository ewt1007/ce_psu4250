import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.wifi import WifiError, WifiManager, WifiNetwork

HELPER_PATH = (
    Path(__file__).resolve().parent.parent / "scripts" / "wifi_manager.py"
)
SPEC = importlib.util.spec_from_file_location("wifi_manager", HELPER_PATH)
wifi_manager = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules["wifi_manager"] = wifi_manager
SPEC.loader.exec_module(wifi_manager)


class WifiHelperParsingTests(unittest.TestCase):
    def test_parses_saved_networks_and_flags(self):
        output = "\n".join(
            [
                "network id / ssid / bssid / flags",
                "0\tcbcIphone\tany\t",
                "1\tMySpectrumWiFi54-2G\tany\t[CURRENT]",
                "2\tPSU MAKERSPACE\tany\t[DISABLED]",
            ]
        )
        self.assertEqual(
            wifi_manager.parse_network_list(output),
            [
                (0, "cbcIphone", ""),
                (1, "MySpectrumWiFi54-2G", "[CURRENT]"),
                (2, "PSU MAKERSPACE", "[DISABLED]"),
            ],
        )

    def test_public_networks_hides_non_public_fields(self):
        networks = [
            wifi_manager.Network(1, "Home", 50, True, False),
            wifi_manager.Network(2, "Cafe", 10, False, True),
        ]
        payload = wifi_manager.public_networks(networks)
        self.assertEqual(
            payload,
            [
                {
                    "id": 1,
                    "ssid": "Home",
                    "priority": 50,
                    "current": True,
                    "disabled": False,
                },
                {
                    "id": 2,
                    "ssid": "Cafe",
                    "priority": 10,
                    "current": False,
                    "disabled": True,
                },
            ],
        )
        self.assertNotIn("psk", repr(payload))

    def test_assign_priorities_puts_the_first_network_highest(self):
        networks = [
            wifi_manager.Network(0, "One", 50, False, False),
            wifi_manager.Network(1, "Two", 40, False, False),
            wifi_manager.Network(2, "Three", 30, False, False),
            wifi_manager.Network(3, "Four", 20, False, False),
        ]
        self.assertEqual(
            wifi_manager.assign_priorities([3, 0, 1, 2], networks),
            {3: 50, 0: 40, 1: 30, 2: 20},
        )

    def test_config_and_backup_are_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "wpa_supplicant.conf"
            backup = Path(directory) / "wpa_supplicant.conf.backup"
            config.write_text("ctrl_interface=DIR=/run/wpa_supplicant\n")
            os.chmod(config, 0o644)
            with mock.patch.object(
                wifi_manager, "CONFIG_PATH", config
            ), mock.patch.object(wifi_manager, "BACKUP_PATH", backup):
                wifi_manager._save_backup()
                wifi_manager._secure_permissions(config)

            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o600)

    def test_assign_priorities_makes_values_distinct_when_needed(self):
        networks = [
            wifi_manager.Network(0, "One", 0, False, False),
            wifi_manager.Network(1, "Two", 0, False, False),
        ]
        self.assertEqual(
            wifi_manager.assign_priorities([1, 0], networks),
            {1: 20, 0: 10},
        )


class WifiOrderValidationTests(unittest.TestCase):
    def setUp(self):
        self.networks = [
            wifi_manager.Network(0, "One", 20, False, False),
            wifi_manager.Network(1, "Two", 10, False, False),
        ]

    def test_valid_order_is_returned(self):
        self.assertEqual(
            wifi_manager.validate_order([1, 0], self.networks), [1, 0]
        )

    def test_duplicate_ids_are_rejected(self):
        with self.assertRaises(wifi_manager.WifiError):
            wifi_manager.validate_order([1, 1], self.networks)

    def test_missing_ids_are_rejected(self):
        with self.assertRaises(wifi_manager.WifiError):
            wifi_manager.validate_order([1], self.networks)

    def test_extra_ids_are_rejected(self):
        with self.assertRaises(wifi_manager.WifiError):
            wifi_manager.validate_order([1, 0, 9], self.networks)

    def test_non_integer_ids_are_rejected(self):
        with self.assertRaises(wifi_manager.WifiError):
            wifi_manager.validate_order(["one", 0], self.networks)

    def test_apply_order_sets_priorities_and_saves(self):
        initial = self.networks
        final = [
            wifi_manager.Network(1, "Two", 20, False, False),
            wifi_manager.Network(0, "One", 10, False, False),
        ]
        with mock.patch.object(
            wifi_manager, "read_networks", side_effect=[initial, final]
        ), mock.patch.object(
            wifi_manager, "_run_wpa", return_value="OK"
        ) as run, mock.patch.object(
            wifi_manager, "_save_backup"
        ) as backup, mock.patch.object(
            wifi_manager, "_secure_permissions"
        ) as secure:
            result = wifi_manager.apply_order([1, 0])

        self.assertEqual(result, final)
        backup.assert_called_once()
        secure.assert_called_once_with(wifi_manager.CONFIG_PATH)
        calls = [call.args for call in run.call_args_list]
        self.assertIn(("set_network", "1", "priority", "20"), calls)
        self.assertIn(("set_network", "0", "priority", "10"), calls)
        self.assertEqual(calls[-1], ("save_config",))


class WifiAddNetworkTests(unittest.TestCase):
    def setUp(self):
        self.networks = [
            wifi_manager.Network(0, "One", 20, False, False),
            wifi_manager.Network(1, "Two", 10, False, False),
        ]

    def test_validate_new_network_accepts_valid_credentials(self):
        ssid, password = wifi_manager.validate_new_network(
            " Home Wi-Fi ", "secret-pass", self.networks
        )
        self.assertEqual(ssid, "Home Wi-Fi")
        self.assertEqual(password, "secret-pass")
        ssid, password = wifi_manager.validate_new_network(
            "Open", "", self.networks
        )
        self.assertEqual((ssid, password), ("Open", ""))

    def test_validate_new_network_rejects_duplicates_and_bad_inputs(self):
        bad = (
            ("", "password1"),
            ("One", "password1"),
            ("x" * 33, "password1"),
            ('Bad"Name', "password1"),
            ("Home", "short"),
            ("Home", "x" * 64 + "z"),
            ("Home", 'bad"pass'),
        )
        for ssid, password in bad:
            with self.subTest(ssid=ssid, password=password):
                with self.assertRaises(wifi_manager.WifiError):
                    wifi_manager.validate_new_network(
                        ssid, password, self.networks
                    )

    def test_add_network_sets_ssid_psk_priority_and_saves(self):
        final = self.networks + [
            wifi_manager.Network(4, "Home", 0, False, False)
        ]
        responses = iter(["4", "OK", "OK", "OK", "OK"])
        with mock.patch.object(
            wifi_manager, "read_networks", side_effect=[self.networks, final]
        ), mock.patch.object(
            wifi_manager, "_run_wpa", side_effect=lambda *a: next(responses)
        ) as run, mock.patch.object(
            wifi_manager, "_save_backup"
        ) as backup, mock.patch.object(
            wifi_manager, "_secure_permissions"
        ) as secure:
            result = wifi_manager.add_network("Home", "secret-pass")

        self.assertEqual(result, final)
        backup.assert_called_once()
        secure.assert_called_once_with(wifi_manager.CONFIG_PATH)
        calls = [call.args for call in run.call_args_list]
        self.assertIn(("add_network",), calls)
        self.assertIn(("set_network", "4", "ssid", '"Home"'), calls)
        self.assertIn(("set_network", "4", "psk", '"secret-pass"'), calls)
        self.assertIn(("set_network", "4", "priority", "0"), calls)
        self.assertEqual(calls[-1], ("save_config",))

    def test_add_open_network_uses_no_key_mgmt(self):
        responses = iter(["2", "OK", "OK", "OK", "OK"])
        with mock.patch.object(
            wifi_manager, "read_networks", side_effect=[self.networks, self.networks]
        ), mock.patch.object(
            wifi_manager, "_run_wpa", side_effect=lambda *a: next(responses)
        ) as run, mock.patch.object(wifi_manager, "_save_backup"), mock.patch.object(
            wifi_manager, "_secure_permissions"
        ):
            wifi_manager.add_network("Open", "")
        calls = [call.args for call in run.call_args_list]
        self.assertIn(("set_network", "2", "key_mgmt", "NONE"), calls)
        self.assertNotIn(("set_network", "2", "psk", '""'), calls)

    def test_failed_add_removes_the_partial_network(self):
        responses = iter(["4", "OK", "FAIL"])
        with mock.patch.object(
            wifi_manager, "read_networks", return_value=self.networks
        ), mock.patch.object(
            wifi_manager, "_run_wpa", side_effect=lambda *a: next(responses)
        ) as run:
            with self.assertRaises(wifi_manager.WifiError):
                wifi_manager.add_network("Home", "secret-pass")
        calls = [call.args for call in run.call_args_list]
        self.assertIn(("remove_network", "4"), calls)


class WifiManagerClientTests(unittest.TestCase):
    def _manager(self, body):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        script = Path(directory.name) / "helper.py"
        script.write_text(body)
        return WifiManager(command=[sys.executable, str(script)])

    def test_list_returns_typed_networks(self):
        manager = self._manager(
            """
import json, sys
json.load(sys.stdin)
print(json.dumps({"ok": True, "networks": [
    {"id": 1, "ssid": "Home", "priority": 50, "current": True, "disabled": False},
    {"id": 2, "ssid": "Cafe", "priority": 10, "current": False, "disabled": False},
]}))
"""
        )
        networks = manager.list_networks()
        self.assertEqual(
            networks,
            (
                WifiNetwork(1, "Home", 50, True, False),
                WifiNetwork(2, "Cafe", 10, False, False),
            ),
        )

    def test_reorder_sends_the_order(self):
        manager = self._manager(
            """
import json, sys
request = json.load(sys.stdin)
assert request["action"] == "order"
assert request["order"] == [2, 1]
print(json.dumps({"ok": True, "networks": [
    {"id": 2, "ssid": "Cafe", "priority": 20, "current": False, "disabled": False},
    {"id": 1, "ssid": "Home", "priority": 10, "current": True, "disabled": False},
]}))
"""
        )
        networks = manager.reorder([2, 1])
        self.assertEqual([network.id for network in networks], [2, 1])

    def test_add_sends_network_credentials(self):
        manager = self._manager(
            """
import json, sys
request = json.load(sys.stdin)
assert request["action"] == "add"
assert request["ssid"] == "Home"
assert request["password"] == "secret-pass"
print(json.dumps({"ok": True, "networks": [
    {"id": 3, "ssid": "Home", "priority": 0, "current": False, "disabled": False},
]}))
"""
        )
        networks = manager.add_network(" Home ", "secret-pass")
        self.assertEqual(networks[0].ssid, "Home")

    def test_helper_error_is_raised(self):
        manager = self._manager(
            """
import json, sys
print(json.dumps({"ok": False, "error": "permission denied"}))
sys.exit(1)
"""
        )
        with self.assertRaisesRegex(WifiError, "permission denied"):
            manager.list_networks()

    def test_malformed_helper_output_is_raised(self):
        manager = self._manager(
            """
print("not json")
"""
        )
        with self.assertRaises(WifiError):
            manager.list_networks()


if __name__ == "__main__":
    unittest.main()
