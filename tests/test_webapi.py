import json
import stat
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

from src.settings import (
    CalendarSetting,
    Settings,
    calendar_public_payload,
    load_local_calendars,
    merge_local_calendars,
    save_local_calendars,
    save_settings,
    settings_payload,
)
from src.webapi import CalendarManager, ClockWebServer
from src.wifi import WifiNetwork


class FakeSync:
    last_synced_at = None
    last_error = ""

    def __init__(self):
        self.sources = ()
        self.refreshes = 0

    def set_sources(self, sources):
        self.sources = tuple(sources)

    def request_refresh(self):
        self.refreshes += 1


class LocalCalendarStorageTests(unittest.TestCase):
    def test_round_trip_marks_calendars_as_local_and_hides_the_url(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            local = CalendarSetting(
                name="Class",
                url="https://calendar.example/secret.ics",
                minutes_before=45,
                sound="chime",
                local=True,
            )
            save_local_calendars((local,), path)

            loaded = load_local_calendars(path)
            self.assertEqual(len(loaded), 1)
            self.assertTrue(loaded[0].local)
            self.assertEqual(loaded[0].name, "Class")
            self.assertEqual(loaded[0].minutes_before, 45)
            self.assertEqual(loaded[0].sound, "chime")

            payload = calendar_public_payload(loaded[0])
            self.assertNotIn("url", payload)
            self.assertTrue(payload["has_url"])
            self.assertEqual(payload["source"], "web")

    def test_local_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            save_local_calendars((), path)
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_saving_settings_excludes_web_calendars_and_their_urls(self):
        tracked = CalendarSetting(
            name="Clock", url_env="CLOCK_ICS_URL", minutes_before=15
        )
        local = CalendarSetting(
            name="Class",
            url="https://calendar.example/secret.ics",
            local=True,
        )
        settings = Settings(calendars=(tracked, local))
        payload = settings_payload(settings)
        self.assertEqual([item["name"] for item in payload["calendars"]], ["Clock"])
        self.assertNotIn("secret.ics", json.dumps(payload))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(settings, path)
            saved_text = path.read_text()
            saved = json.loads(saved_text)
        self.assertEqual([item["name"] for item in saved["calendars"]], ["Clock"])
        self.assertNotIn("secret.ics", saved_text)

    def test_merge_ignores_a_web_calendar_that_duplicates_the_config(self):
        tracked = CalendarSetting(
            name="Class", url="https://calendar.example/class.ics"
        )
        local = CalendarSetting(
            name="class",
            url="https://calendar.example/other.ics",
            local=True,
        )
        merged = merge_local_calendars(Settings(calendars=(tracked,)), (local,))
        self.assertEqual(merged.calendars, (tracked,))

    def test_bad_local_file_does_not_raise(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            path.write_text("{not json")
            self.assertEqual(load_local_calendars(path), ())


class CalendarManagerTests(unittest.TestCase):
    def test_add_and_remove_update_the_effective_list(self):
        with tempfile.TemporaryDirectory() as directory:
            sync = FakeSync()
            changes = []
            manager = CalendarManager(
                (),
                Path(directory) / "calendars.local.json",
                on_change=changes.append,
                sync=sync,
            )

            calendar = manager.add_calendar(
                {
                    "name": "Class",
                    "url": "https://calendar.example/class.ics",
                    "minutes_before": 45,
                    "auto_alarm": True,
                    "sound": "chime",
                }
            )
            self.assertEqual(calendar.name, "Class")
            self.assertTrue(calendar.local)
            self.assertEqual(len(manager.calendars), 1)
            self.assertEqual(sync.sources, manager.calendars)
            self.assertEqual(sync.refreshes, 1)
            self.assertEqual(len(changes), 1)

            removed = manager.remove_calendar("class")
            self.assertEqual(removed, "Class")
            self.assertEqual(manager.calendars, ())
            self.assertEqual(sync.sources, ())
            self.assertEqual(sync.refreshes, 2)
            self.assertEqual(len(changes), 2)

    def test_config_calendars_cannot_be_removed_from_the_web(self):
        manager = CalendarManager(
            (
                CalendarSetting(
                    name="Clock", url="https://calendar.example/clock.ics"
                ),
            ),
            Path(tempfile.gettempdir()) / "unused-calendars.json",
        )
        with self.assertRaisesRegex(Exception, "settings file"):
            manager.remove_calendar("Clock")

    def test_duplicate_name_is_rejected_case_insensitively(self):
        manager = CalendarManager(
            (
                CalendarSetting(
                    name="Class", url="https://calendar.example/class.ics"
                ),
            ),
            Path(tempfile.gettempdir()) / "unused-calendars.json",
        )
        with self.assertRaisesRegex(Exception, "already configured"):
            manager.add_calendar(
                {"name": "class", "url": "https://calendar.example/new.ics"}
            )

    def test_invalid_values_are_rejected(self):
        manager = CalendarManager(
            (), Path(tempfile.gettempdir()) / "unused-calendars.json"
        )
        bad_payloads = (
            {"name": "", "url": "https://example.com/a.ics"},
            {"name": "Class", "url": "ftp://example.com/a.ics"},
            {"name": "Class", "url": "https://example.com/a.ics", "minutes_before": 721},
            {"name": "Class", "url": "https://example.com/a.ics", "auto_alarm": "yes"},
            {"name": "Class", "url": "https://example.com/a.ics", "sound": "loud"},
        )
        for payload in bad_payloads:
            with self.assertRaises(Exception):
                manager.add_calendar(payload)


class FakeWifi:
    def __init__(self):
        self.networks = (
            WifiNetwork(1, "Home", 50, True, False),
            WifiNetwork(2, "Cafe", 10, False, False),
        )
        self.orders = []

    def list_networks(self):
        return self.networks

    def reorder(self, order):
        self.orders.append(list(order))
        by_id = {network.id: network for network in self.networks}
        self.networks = tuple(
            replace(
                by_id[network_id],
                priority=(len(order) - index) * 10,
            )
            for index, network_id in enumerate(order)
        )
        return self.networks


class CalendarHttpApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.sync = FakeSync()
        self.wifi = FakeWifi()
        tracked = CalendarSetting(
            name="Clock", url="https://calendar.example/clock.ics"
        )
        self.manager = CalendarManager(
            (tracked,),
            Path(self.directory.name) / "calendars.local.json",
            sync=self.sync,
        )
        self.server = ClockWebServer(
            self.manager, host="127.0.0.1", port=0, wifi=self.wifi
        )
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self):
        self.server.close()
        self.directory.cleanup()

    def request(self, path, method="GET", body=None):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_list_hides_secret_urls(self):
        status, payload = self.request("/api/calendars")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["calendars"]), 1)
        self.assertEqual(payload["calendars"][0]["name"], "Clock")
        self.assertTrue(payload["calendars"][0]["has_url"])
        self.assertNotIn("url", payload["calendars"][0])
        self.assertNotIn("secret.ics", json.dumps(payload))

    def test_add_list_and_remove_a_calendar(self):
        status, payload = self.request(
            "/api/calendars",
            method="POST",
            body={
                "name": "Class Schedule",
                "url": "https://calendar.example/secret-class.ics",
                "minutes_before": 45,
                "auto_alarm": True,
                "sound": "chime",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(payload["calendar"]["name"], "Class Schedule")
        self.assertNotIn("url", payload["calendar"])
        self.assertEqual(payload["calendar"]["source"], "web")
        self.assertEqual(self.sync.refreshes, 1)

        local_path = Path(self.directory.name) / "calendars.local.json"
        stored = json.loads(local_path.read_text())
        self.assertEqual(stored["calendars"][0]["name"], "Class Schedule")
        self.assertIn("secret-class.ics", local_path.read_text())
        self.assertEqual(stat.S_IMODE(local_path.stat().st_mode), 0o600)

        status, payload = self.request("/api/calendars")
        names = [item["name"] for item in payload["calendars"]]
        self.assertEqual(names, ["Clock", "Class Schedule"])

        quoted = urllib.parse.quote("Class Schedule")
        status, payload = self.request(
            f"/api/calendars/{quoted}", method="DELETE"
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["removed"], "Class Schedule")
        status, payload = self.request("/api/calendars")
        self.assertEqual(
            [item["name"] for item in payload["calendars"]], ["Clock"]
        )

    def test_duplicate_and_invalid_requests_return_4xx(self):
        base = {
            "name": "Class",
            "url": "https://calendar.example/class.ics",
        }
        status, payload = self.request(
            "/api/calendars", method="POST", body=base
        )
        self.assertEqual(status, 201)
        status, payload = self.request(
            "/api/calendars", method="POST", body=base
        )
        self.assertEqual(status, 409)
        self.assertIn("already configured", payload["error"])

        status, payload = self.request(
            "/api/calendars",
            method="POST",
            body={"name": "Bad", "url": "not-a-url"},
        )
        self.assertEqual(status, 400)

    def test_remove_config_calendar_is_conflict(self):
        status, payload = self.request(
            "/api/calendars/Clock", method="DELETE"
        )
        self.assertEqual(status, 409)
        self.assertIn("settings file", payload["error"])

    def test_sync_endpoint_wakes_the_sync_thread(self):
        status, payload = self.request(
            "/api/calendars/sync", method="POST"
        )
        self.assertEqual(status, 202)
        self.assertTrue(payload["ok"])
        self.assertEqual(self.sync.refreshes, 1)

    def test_wifi_list_returns_saved_networks_without_secrets(self):
        status, payload = self.request("/api/wifi")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["networks"]), 2)
        self.assertEqual(payload["networks"][0]["ssid"], "Home")
        self.assertNotIn("psk", json.dumps(payload))

    def test_wifi_order_updates_priorities(self):
        status, payload = self.request(
            "/api/wifi/order",
            method="POST",
            body={"order": [2, 1]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.wifi.orders, [[2, 1]])
        self.assertEqual(
            [network["id"] for network in payload["networks"]], [2, 1]
        )

    def test_wifi_order_rejects_a_bad_body(self):
        status, payload = self.request(
            "/api/wifi/order",
            method="POST",
            body={"order": "2,1"},
        )
        self.assertEqual(status, 400)
        self.assertIn("order", payload["error"].lower())

    def test_unknown_route_returns_json_404(self):
        status, payload = self.request("/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
