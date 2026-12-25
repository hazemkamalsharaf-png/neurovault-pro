"""Settings persistence tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from neurovault.settings import AppSettings, SettingsManager


class AppSettingsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        settings = AppSettings()
        self.assertEqual(settings.llm_endpoint, "http://127.0.0.1:1234/v1")
        self.assertEqual(settings.max_tokens, 1024)
        self.assertFalse(settings.clipboard_enabled)  # recording is opt-in

    def test_clamping_on_construction(self) -> None:
        settings = AppSettings(temperature=9, max_tokens=1, request_timeout=0)
        self.assertEqual(settings.temperature, 2.0)
        self.assertEqual(settings.max_tokens, 64)
        self.assertEqual(settings.request_timeout, 5)

    def test_from_dict_ignores_junk(self) -> None:
        settings = AppSettings.from_dict(
            {
                "temperature": "0.7",
                "max_tokens": "not a number",
                "unknown": True,
            }
        )
        self.assertEqual(settings.temperature, 0.7)
        self.assertEqual(settings.max_tokens, 1024)

    def test_roundtrip(self) -> None:
        original = AppSettings(llm_endpoint="http://localhost:8080/v1", temperature=1.1)
        restored = AppSettings.from_dict(original.to_dict())
        self.assertEqual(original, restored)


class SettingsManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "settings.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_file_uses_defaults(self) -> None:
        manager = SettingsManager(self.path)
        self.assertEqual(manager.get_endpoint(), "http://127.0.0.1:1234/v1")
        self.assertFalse(self.path.exists())

    def test_save_writes_to_configured_path(self) -> None:
        manager = SettingsManager(self.path)
        manager.set_llm_endpoint("http://127.0.0.1:9999/v1")
        manager.set_temperature(0.8)
        manager.save()

        self.assertTrue(self.path.exists())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["llm_endpoint"], "http://127.0.0.1:9999/v1")

        reloaded = SettingsManager(self.path)
        self.assertEqual(reloaded.get_endpoint(), "http://127.0.0.1:9999/v1")
        self.assertEqual(reloaded.get_temperature(), 0.8)

    def test_broken_file_falls_back_to_defaults(self) -> None:
        self.path.write_text("{not valid json", encoding="utf-8")
        manager = SettingsManager(self.path)
        self.assertEqual(manager.get_endpoint(), "http://127.0.0.1:1234/v1")

    def test_setters_clamp(self) -> None:
        manager = SettingsManager(self.path)
        manager.set_max_tokens(1)
        manager.set_request_timeout(9999)
        self.assertEqual(manager.get_max_tokens(), 64)
        self.assertEqual(manager.get_request_timeout(), 600)

    def test_listener_is_notified(self) -> None:
        manager = SettingsManager(self.path)
        seen: list[str] = []
        manager.on_change(lambda settings: seen.append(settings.llm_endpoint))
        manager.set_llm_endpoint("http://127.0.0.1:5000/v1")
        self.assertEqual(seen, ["http://127.0.0.1:5000/v1"])

    def test_empty_endpoint_rejected(self) -> None:
        manager = SettingsManager(self.path)
        with self.assertRaises(ValueError):
            manager.set_llm_endpoint("   ")


if __name__ == "__main__":
    unittest.main()
