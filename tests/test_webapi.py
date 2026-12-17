import json
import os
import stat
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import time
from pathlib import Path
from unittest import mock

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
from src.sounds import SoundLibrary
from src.wifi import WifiError
from src.webapi import CalendarManager, ClockWebServer, SettingsManager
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


class FakePreview:
    def __init__(self, playback_seconds=5.0):
        self.played = []
        self.playback_seconds = playback_seconds
        self.last_playback_seconds = playback_seconds

    def play(self, name, seconds=5.0):
        self.played.append((name, seconds))
        self.last_playback_seconds = self.playback_seconds
        return name


class LocalCalendarStorageTests(unittest.TestCase):
    def test_round_trip_stores_only_env_name_and_hides_the_url(self):
        with mock.patch.dict(
            os.environ,
            {"CLASS_ICS_URL": "https://calendar.example/secret.ics"},
        ):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "calendars.local.json"
                local = CalendarSetting(
                    name="Class",
                    url_env="CLASS_ICS_URL",
                    minutes_before=45,
                    sound="chime",
                    local=True,
                )
                save_local_calendars((local,), path)
                saved_text = path.read_text()
                self.assertNotIn("secret.ics", saved_text)
                self.assertIn("url_env", json.loads(saved_text)["calendars"][0])

                loaded = load_local_calendars(path)
                self.assertEqual(len(loaded), 1)
                self.assertTrue(loaded[0].local)
                self.assertEqual(loaded[0].name, "Class")
                self.assertEqual(loaded[0].url_env, "CLASS_ICS_URL")
                self.assertEqual(loaded[0].minutes_before, 45)
                self.assertEqual(loaded[0].sound, "chime")
                self.assertEqual(
                    loaded[0].resolved_url(),
                    "https://calendar.example/secret.ics",
                )

                payload = calendar_public_payload(loaded[0])
                self.assertNotIn("url", payload)
                self.assertTrue(payload["has_url"])
                self.assertEqual(payload["source"], "web")

    def test_saving_a_calendar_without_url_env_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            calendar = CalendarSetting(
                name="Class",
                url="https://calendar.example/secret.ics",
                local=True,
            )
            with self.assertRaisesRegex(ValueError, "env"):
                save_local_calendars((calendar,), path)

    def test_local_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            save_local_calendars((), path)
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_saving_settings_excludes_calendars_and_urls(self):
        tracked = CalendarSetting(
            name="Clock", url_env="CLOCK_ICS_URL", minutes_before=15
        )
        local = CalendarSetting(
            name="Class",
            url_env="CLASS_ICS_URL",
            local=True,
        )
        settings = Settings(calendars=(tracked, local))
        payload = settings_payload(settings)
        self.assertNotIn("calendars", payload)
        self.assertNotIn("secret.ics", json.dumps(payload))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(settings, path)
            saved_text = path.read_text()
            saved = json.loads(saved_text)
        self.assertNotIn("calendars", saved)
        self.assertNotIn("secret.ics", saved_text)

    def test_merge_of_legacy_config_and_local_calendars(self):
        tracked = CalendarSetting(
            name="Class",
            url_env="CLASS_ICS_URL",
        )
        local = CalendarSetting(
            name="Study",
            url_env="STUDY_ICS_URL",
            local=True,
        )
        merged = merge_local_calendars(Settings(calendars=(tracked,)), (local,))
        self.assertEqual(merged.calendars, (tracked, local))

    def test_local_calendars_with_the_same_feed_are_both_kept(self):
        with mock.patch.dict(
            os.environ,
            {
                "CLASS_ICS_URL": "https://calendar.example/shared.ics",
                "APPOINTMENT_ICS_URL": "https://calendar.example/shared.ics",
            },
        ):
            class_calendar = CalendarSetting(
                name="Class",
                url_env="CLASS_ICS_URL",
                local=True,
            )
            appointment = CalendarSetting(
                name="Appointment",
                url_env="APPOINTMENT_ICS_URL",
                local=True,
            )
            merged = merge_local_calendars(
                Settings(), (class_calendar, appointment)
            )
        self.assertEqual(merged.calendars, (class_calendar, appointment))

    def test_merge_ignores_a_local_calendar_that_duplicates_the_config(self):
        tracked = CalendarSetting(
            name="Class", url="https://calendar.example/class.ics"
        )
        local = CalendarSetting(
            name="class",
            url="https://calendar.example/other.ics",
            local=True,
        )
        with mock.patch.dict(
            os.environ,
            {"CLASS_URL": "https://calendar.example/other.ics"},
        ):
            merged = merge_local_calendars(
                Settings(calendars=(tracked,)), (local,)
            )
        self.assertEqual(merged.calendars, (tracked,))

    def test_bad_local_file_does_not_raise(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendars.local.json"
            path.write_text("{not json")
            self.assertEqual(load_local_calendars(path), ())


class CalendarManagerTests(unittest.TestCase):
    def test_add_and_remove_update_effective_list_and_env_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {}, clear=False):
                sync = FakeSync()
                changes = []
                local_path = Path(directory) / "calendars.local.json"
                env_path = Path(directory) / "oz64-clock.env"
                env_path.write_text("# keep this comment\nOTHER=value\n")
                manager = CalendarManager(
                    (),
                    local_path,
                    env_path=env_path,
                    on_change=changes.append,
                    sync=sync,
                )

                calendar = manager.add_calendar(
                    {
                        "name": "Class Schedule",
                        "url": "https://calendar.example/secret-class.ics",
                        "minutes_before": 45,
                        "auto_alarm": True,
                        "sound": "chime",
                    }
                )
                self.assertEqual(calendar.name, "Class Schedule")
                self.assertTrue(calendar.local)
                self.assertEqual(
                    calendar.url_env, "CLASS_SCHEDULE_ICS_URL"
                )
                self.assertEqual(
                    calendar.resolved_url(),
                    "https://calendar.example/secret-class.ics",
                )
                self.assertEqual(len(manager.calendars), 1)
                self.assertEqual(sync.sources, manager.calendars)
                self.assertEqual(sync.refreshes, 1)
                self.assertEqual(len(changes), 1)

                stored = json.loads(local_path.read_text())
                self.assertEqual(
                    stored["calendars"][0]["url_env"],
                    "CLASS_SCHEDULE_ICS_URL",
                )
                self.assertNotIn("secret-class.ics", local_path.read_text())
                env_text = env_path.read_text()
                self.assertIn("# keep this comment", env_text)
                self.assertIn("OTHER=value", env_text)
                self.assertIn(
                    "CLASS_SCHEDULE_ICS_URL=https://calendar.example/secret-class.ics",
                    env_text,
                )
                self.assertNotIn("url", stored["calendars"][0])
                self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), 0o600)

                removed = manager.remove_calendar("class schedule")
                self.assertEqual(removed, "Class Schedule")
                self.assertEqual(manager.calendars, ())
                self.assertEqual(sync.sources, ())
                self.assertEqual(sync.refreshes, 2)
                self.assertEqual(len(changes), 2)
                self.assertNotIn("CLASS_SCHEDULE_ICS_URL", env_path.read_text())
                self.assertNotIn(
                    "CLASS_SCHEDULE_ICS_URL", json.loads(local_path.read_text())["calendars"]
                )
                self.assertNotIn(
                    "CLASS_SCHEDULE_ICS_URL", os.environ
                )

    def test_env_name_collision_gets_a_unique_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {}, clear=False):
                local_path = Path(directory) / "calendars.local.json"
                env_path = Path(directory) / ".env"
                env_path.write_text("CLASS_ICS_URL=https://example.com/old.ics\n")
                manager = CalendarManager(
                    (), local_path, env_path=env_path
                )
                calendar = manager.add_calendar(
                    {
                        "name": "Class",
                        "url": "https://calendar.example/new.ics",
                    }
                )
                self.assertEqual(calendar.url_env, "CLASS_2_ICS_URL")
                env_text = env_path.read_text()
                self.assertIn(
                    "CLASS_ICS_URL=https://example.com/old.ics", env_text
                )
                self.assertIn(
                    "CLASS_2_ICS_URL=https://calendar.example/new.ics",
                    env_text,
                )

    def test_update_calendar_changes_metadata_but_not_url(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {}, clear=False):
                local_path = Path(directory) / "calendars.local.json"
                env_path = Path(directory) / "oz64.env"
                env_path.write_text("OTHER=1\n")
                manager = CalendarManager((), local_path, env_path=env_path)
                manager.add_calendar(
                    {
                        "name": "Class",
                        "url": "https://calendar.example/class.ics",
                        "minutes_before": 45,
                        "sound": "chime",
                    }
                )
                updated = manager.update_calendar(
                    "Class",
                    {
                        "name": "Classes",
                        "minutes_before": 30,
                        "auto_alarm": False,
                        "sound": "bell",
                    },
                )
                self.assertEqual(updated.name, "Classes")
                self.assertEqual(updated.url_env, "CLASS_ICS_URL")
                self.assertEqual(updated.minutes_before, 30)
                self.assertFalse(updated.auto_alarm)
                self.assertEqual(updated.sound, "bell")
                stored = json.loads(local_path.read_text())
                self.assertEqual(stored["calendars"][0]["name"], "Classes")
                self.assertEqual(stored["calendars"][0]["url_env"], "CLASS_ICS_URL")
                with self.assertRaisesRegex(Exception, "URL cannot be changed"):
                    manager.update_calendar("Classes", {"url": "https://x.test/a.ics"})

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


class SettingsManagerTests(unittest.TestCase):
    def test_update_validates_saves_and_notifies(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            changes = []
            manager = SettingsManager(
                path,
                Settings(timezone="America/New_York"),
                on_change=changes.append,
            )
            updated = manager.update(
                {
                    "timezone": "America/Chicago",
                    "snooze_minutes": 12,
                    "audio_volume": 40,
                    "font": "bold",
                    "default_alarm": {
                        "time": "06:45",
                        "enabled": True,
                        "sound": "chime",
                    },
                    "backlight": {
                        "brightness": 80,
                        "night_brightness": 15,
                        "night_start": "21:30",
                        "night_end": "06:30",
                        "wake_seconds": 10,
                    },
                }
            )
            self.assertEqual(updated.timezone, "America/Chicago")
            self.assertEqual(updated.snooze_minutes, 12)
            self.assertEqual(updated.audio_volume, 40)
            self.assertEqual(updated.font, "dejavu_bold")
            self.assertEqual(updated.default_alarm.sound, "chime")
            self.assertEqual(updated.default_alarm.at.strftime("%H:%M"), "06:45")
            self.assertEqual(updated.backlight.brightness, 80)
            self.assertEqual(updated.backlight.night_brightness, 15)
            self.assertEqual(updated.backlight.wake_seconds, 10)
            self.assertEqual(changes, [updated])
            saved = json.loads(path.read_text())
            self.assertEqual(saved["font"], "dejavu_bold")
            self.assertEqual(saved["audio_volume"], 40)
            self.assertEqual(saved["backlight"]["night_brightness"], 15)

    def test_night_dimming_off_matches_night_to_day_brightness(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SettingsManager(
                Path(directory) / "settings.json",
                Settings(),
            )
            updated = manager.update(
                {
                    "backlight": {
                        "brightness": 65,
                        "night_brightness": 10,
                        "night_dimming": False,
                    }
                }
            )
            self.assertEqual(updated.backlight.night_brightness, 65)
            self.assertEqual(updated.backlight.brightness, 65)

    def test_location_update_syncs_night_times(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SettingsManager(
                Path(directory) / "settings.json",
                Settings(timezone="America/New_York"),
            )
            updated = manager.update(
                {
                    "latitude": 40.7128,
                    "longitude": -74.006,
                    "night_auto": True,
                }
            )
            self.assertEqual(updated.latitude, 40.7128)
            self.assertEqual(updated.longitude, -74.006)
            self.assertTrue(updated.night_auto)
            self.assertNotEqual(updated.backlight.night_start, time(22, 0))
            self.assertNotEqual(updated.backlight.night_end, time(7, 0))

    def test_saved_locations_are_saved_and_validated(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SettingsManager(
                Path(directory) / "settings.json",
                Settings(),
            )
            locations = [
                {
                    "city": "Plymouth",
                    "state": "Massachusetts",
                    "country": "United States",
                    "latitude": 41.9584,
                    "longitude": -70.6673,
                    "timezone": "America/New_York",
                }
            ]
            updated = manager.update({
                "locations": locations,
                "city": "Plymouth",
                "state": "Massachusetts",
                "country": "United States",
                "latitude": 41.9584,
                "longitude": -70.6673,
                "timezone": "America/New_York",
            })
            self.assertEqual(len(updated.locations), 1)
            self.assertEqual(manager.payload()["locations"][0]["city"], "Plymouth")
            with self.assertRaises(Exception):
                manager.update({"locations": [{"city": "Bad"}]})

    def test_location_names_are_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SettingsManager(
                Path(directory) / "settings.json",
                Settings(),
            )
            updated = manager.update(
                {
                    "city": "New York",
                    "state": "New York",
                    "country": "United States",
                }
            )
            self.assertEqual(updated.city, "New York")
            self.assertEqual(updated.state, "New York")
            self.assertEqual(updated.country, "United States")
            self.assertEqual(manager.payload()["city"], "New York")

    def test_invalid_updates_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SettingsManager(
                Path(directory) / "settings.json",
                Settings(),
            )
            bad = (
                {"audio_volume": 101},
                {"snooze_minutes": 0},
                {"font": "comic"},
                {"timezone": "Mars/Olympus"},
                {"default_alarm": {"sound": "missing_sound"}},
                {"backlight": {"brightness": 0}},
                {"backlight": {"night_start": "25:00"}},
                {"unknown": 1},
            )
            for payload in bad:
                with self.subTest(payload=payload):
                    with self.assertRaises(Exception):
                        manager.update(payload)


class FakeWifi:
    def __init__(self):
        self.networks = (
            WifiNetwork(1, "Home", 50, True, False),
            WifiNetwork(2, "Cafe", 10, False, False),
        )
        self.orders = []
        self.added = []

    def list_networks(self):
        return self.networks

    def add_network(self, ssid, password=""):
        self.added.append((ssid, password))
        if any(network.ssid == ssid for network in self.networks):
            raise WifiError(f"The network '{ssid}' is already saved")
        network = WifiNetwork(99, ssid, 0, False, False)
        self.networks = self.networks + (network,)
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
        self.local_path = Path(self.directory.name) / "calendars.local.json"
        self.env_path = Path(self.directory.name) / "oz64-clock.env"
        self.manager = CalendarManager(
            (tracked,),
            self.local_path,
            env_path=self.env_path,
            sync=self.sync,
        )
        self.preview = FakePreview()
        self.settings_path = Path(self.directory.name) / "settings.json"
        self.settings_manager = SettingsManager(
            self.settings_path,
            Settings(),
        )
        self.server = ClockWebServer(
            self.manager,
            host="127.0.0.1",
            port=0,
            wifi=self.wifi,
            sound_preview=self.preview,
            settings_manager=self.settings_manager,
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

    def request_raw(self, path, method, data, content_type='audio/mpeg'):
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={'Accept': 'application/json', 'Content-Type': content_type},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_sound_api_import_list_use_and_remove(self):
        mp3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + b"\x00" * 128
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "beep.mp3").write_bytes(mp3)
            self.manager.sounds = SoundLibrary(root)

            status, payload = self.request('/api/sounds')
            self.assertEqual(status, 200)
            self.assertEqual([s['name'] for s in payload['sounds']], ['beep'])

            status, payload = self.request_raw(
                '/api/sounds?name=Thunder%20Clap', 'POST', mp3
            )
            self.assertEqual(status, 201)
            self.assertEqual(payload['sound']['name'], 'thunder_clap')
            self.assertFalse(payload['sound']['builtin'])
            self.assertTrue((root / 'custom' / 'thunder_clap.mp3').is_file())

            status, payload = self.request_raw(
                '/api/sounds?name=Bad', 'POST', b'not an mp3'
            )
            self.assertEqual(status, 400)
            self.assertIn('MP3', payload['error'])

            calendar = {
                'name': 'Thunder Calendar',
                'url': 'https://calendar.example/thunder.ics',
                'sound': 'thunder_clap',
            }
            status, payload = self.request('/api/calendars', method='POST', body=calendar)
            self.assertEqual(status, 201)
            self.assertEqual(payload['calendar']['sound'], 'thunder_clap')

            # A sound in use by a calendar cannot be deleted.
            status, payload = self.request('/api/sounds/thunder_clap', method='DELETE')
            self.assertEqual(status, 409)
            self.assertIn('used by calendar', payload['error'])

            quoted = urllib.parse.quote('Thunder Calendar')
            status, _ = self.request(f'/api/calendars/{quoted}', method='DELETE')
            self.assertEqual(status, 200)
            status, payload = self.request('/api/sounds/thunder_clap', method='DELETE')
            self.assertEqual(status, 200)
            self.assertEqual(payload['removed'], 'thunder_clap')
            self.assertFalse((root / 'custom' / 'thunder_clap.mp3').exists())

            status, payload = self.request('/api/sounds/beep', method='DELETE')
            self.assertEqual(status, 409)

    def test_sound_test_plays_for_five_seconds(self):
        status, payload = self.request('/api/sounds/beep/test', method='POST')
        self.assertEqual(status, 202)
        self.assertEqual(payload['playing'], 'beep')
        self.assertEqual(payload['seconds'], 5)
        self.assertEqual(self.preview.played, [('beep', 5.0)])

        status, payload = self.request('/api/sounds/missing/test', method='POST')
        self.assertEqual(status, 404)

    def test_settings_endpoints_read_and_update(self):
        status, payload = self.request('/api/settings')
        self.assertEqual(status, 200)
        self.assertEqual(payload['font'], 'dejavu_sans')
        self.assertIn('fonts', payload)

        status, payload = self.request(
            '/api/settings',
            method='POST',
            body={
                'snooze_minutes': 14,
                'audio_volume': 35,
                'font': 'wide',
                'default_alarm': {
                    'time': '06:30',
                    'enabled': True,
                    'sound': 'chime',
                },
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload['snooze_minutes'], 14)
        self.assertEqual(payload['audio_volume'], 35)
        self.assertEqual(payload['font'], 'dejavu_serif')
        self.assertEqual(payload['default_alarm']['time'], '06:30')
        self.assertEqual(payload['default_alarm']['sound'], 'chime')

        status, payload = self.request(
            '/api/settings', method='POST', body={'audio_volume': 999}
        )
        self.assertEqual(status, 400)

    def test_calendar_edit_endpoint_updates_metadata_only(self):
        status, payload = self.request(
            '/api/calendars', method='POST',
            body={
                'name': 'Class Schedule',
                'url': 'https://calendar.example/class.ics',
                'minutes_before': 45,
                'sound': 'chime',
            },
        )
        self.assertEqual(status, 201)
        quoted = urllib.parse.quote('Class Schedule')
        status, payload = self.request(
            f'/api/calendars/{quoted}',
            method='PUT',
            body={'name': 'Classes', 'minutes_before': 20, 'sound': 'bell'},
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload['calendar']['name'], 'Classes')
        self.assertEqual(payload['calendar']['minutes_before'], 20)
        self.assertEqual(payload['calendar']['sound'], 'bell')
        status, payload = self.request(
            f'/api/calendars/{quoted}',
            method='PUT',
            body={'url': 'https://calendar.example/new.ics'},
        )
        self.assertEqual(status, 400)
        self.assertIn('URL', payload['error'])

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

        stored = json.loads(self.local_path.read_text())
        self.assertEqual(stored["calendars"][0]["name"], "Class Schedule")
        self.assertEqual(
            stored["calendars"][0]["url_env"], "CLASS_SCHEDULE_ICS_URL"
        )
        self.assertNotIn("secret-class.ics", self.local_path.read_text())
        self.assertEqual(
            stat.S_IMODE(self.local_path.stat().st_mode), 0o600
        )
        self.assertIn(
            "CLASS_SCHEDULE_ICS_URL=https://calendar.example/secret-class.ics",
            self.env_path.read_text(),
        )
        self.assertEqual(stat.S_IMODE(self.env_path.stat().st_mode), 0o600)

        status, payload = self.request("/api/calendars")
        names = [item["name"] for item in payload["calendars"]]
        self.assertEqual(names, ["Clock", "Class Schedule"])

        quoted = urllib.parse.quote("Class Schedule")
        status, payload = self.request(
            f"/api/calendars/{quoted}", method="DELETE"
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["removed"], "Class Schedule")
        self.assertNotIn("CLASS_SCHEDULE_ICS_URL", self.env_path.read_text())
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

    def test_wifi_add_saves_a_network_and_rejects_duplicates(self):
        status, payload = self.request(
            '/api/wifi/add',
            method='POST',
            body={'ssid': 'Office', 'password': 'secret-pass'},
        )
        self.assertEqual(status, 201)
        self.assertEqual(self.wifi.added, [('Office', 'secret-pass')])
        self.assertIn('Office', [n['ssid'] for n in payload['networks']])
        self.assertNotIn('secret-pass', json.dumps(payload))

        status, payload = self.request(
            '/api/wifi/add',
            method='POST',
            body={'ssid': 'Office', 'password': 'secret-pass'},
        )
        self.assertEqual(status, 400)
        self.assertIn('already saved', payload['error'])

    def test_wifi_add_requires_a_name(self):
        status, payload = self.request(
            '/api/wifi/add', method='POST', body={'ssid': '  ', 'password': 'secret-pass'}
        )
        self.assertEqual(status, 400)
        self.assertIn('name', payload['error'].lower())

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
