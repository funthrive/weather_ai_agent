"""Bilingual release checks. No production keys, database, or provider calls."""
from datetime import datetime, timezone
from pathlib import Path
from string import Formatter
from urllib.parse import unquote, urlsplit
from unittest.mock import patch
import json
import re
import tempfile
import unittest

with patch("core.database.init_db"):
    import app

from core import database
from core.i18n import CATALOGUE
from core.weather import get_weather_alerts, weather_zone

ROOT = Path(__file__).resolve().parents[1]


class LocaleTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        for target in ("app.WeatherConfig.API_KEY", "app.DeepSeekConfig.API_KEY"):
            provider = patch(target, "")
            provider.start()
            self.addCleanup(provider.stop)
        network = patch("requests.sessions.Session.request", side_effect=AssertionError("unexpected provider call"))
        self.network = network.start()
        self.addCleanup(network.stop)

    def test_language_precedence_and_variance(self):
        def opened(url, accept):
            response = self.client.get(url, headers={"Accept-Language": accept})
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertTrue({"Accept-Language", "Cookie"}.issubset(set(response.vary)))
            lang = response.headers["Content-Language"]
            self.assertIn(f'<html lang="{lang}">', response.get_data(as_text=True))
            return lang

        self.assertEqual(opened("/", "ms-MY,fr;q=0.9"), "en")
        self.assertEqual(opened("/", "en-GB;q=0.3,zh-SG;q=0.8"), "zh-CN")
        self.assertEqual(opened("/", "zh-CN;q=0,fr-FR"), "en")
        self.assertEqual(opened("/?lang=en", "zh-SG"), "en")
        self.assertEqual(opened("/", "zh-SG"), "en")
        self.assertEqual(opened("/?lang=zh-CN", "en-US"), "zh-CN")
        self.assertEqual(opened("/?lang=unknown", "en-US"), "zh-CN")
        self.network.assert_not_called()

    def test_explicit_request_language_wins_for_api_errors(self):
        self.client.get("/?lang=zh-CN")
        result = self.client.post("/get_weather?lang=en", json={"lat": 0, "lon": 0})
        self.assertEqual(result.headers["Content-Language"], "en")
        self.assertEqual(result.json["error_code"], "weather_config_error")
        self.assertIn("restart", result.json["error"])
        result = self.client.post("/get_weather", json={"lat": 0, "lon": 0})
        self.assertEqual(result.headers["Content-Language"], "zh-CN")
        self.assertIn("重启", result.json["error"])
        self.network.assert_not_called()

    def test_weather_and_place_language_at_provider_boundary(self):
        app.WeatherConfig.API_KEY = "local-weather-fixture"
        expected = (("en", "en", "Fixture"), ("zh-CN", "zh_cn", "测试地名"))
        for lang, upstream, name in expected:
            with self.subTest(lang), patch("requests.get") as get, patch("app.save_weather_record", return_value=1):
                get.return_value.status_code = 200
                get.return_value.json.side_effect = [
                    {"current": {"temp": 26}, "timezone": "Asia/Kuala_Lumpur"},
                    [{"name": "Local", "local_names": {"en": "Fixture", "zh": "测试地名"}}],
                ]
                coords = {"lat": 0, "lon": 0, "source": "auto"}
                result = self.client.post("/get_weather?lang=" + lang, json=coords)
                self.assertEqual(result.json["timezone"], "Asia/Kuala_Lumpur")
                self.assertEqual(get.call_args.kwargs["params"]["lang"], upstream)
                name_result = self.client.post("/get_location_name?lang=" + lang, json=coords)
                self.assertEqual(name_result.json["location_name"], name)
        self.network.assert_not_called()

    def test_advice_language_and_minimal_args(self):
        app.DeepSeekConfig.API_KEY = "local-ai-fixture"
        raw = {"lat": 0, "lon": 0, "current": {"temp": 25}, "daily": [{"temp": 26, "sunrise": 1}]}
        for lang, instruction in (("en", "Write in English"), ("zh-CN", "简体中文")):
            with self.subTest(lang), patch("requests.post") as send, patch("app.save_advice_record"):
                send.return_value.status_code = 200
                send.return_value.json.return_value = {"choices": [{"message": {"content": "**Fixture**"}}]}
                result = self.client.post("/get_advice?lang=" + lang, json={
                    "weather_data": raw, "force_update": True,
                })
                self.assertTrue(result.json["need_update"])
                messages = send.call_args.kwargs["json"]["messages"]
                self.assertIn(instruction, messages[0]["content"])
                weather = json.loads(messages[1]["content"])["weather"]
                self.assertEqual(weather, {"current": {"temp": 25}, "daily": [{"temp": 26}]})
        self.network.assert_not_called()

    def test_history_localizes_labels_but_preserves_original_instant(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(database, "DATA_FILE", Path(folder) / "fixture.db"):
            database.init_db()
            doc = {"current": {"temp": 22}, "timezone": "America/New_York"}
            key = database.save_weather_record(0, 0, doc, [])
            with database.sqlite3.connect(database.DATA_FILE) as handle:
                handle.execute("UPDATE weather_records SET timestamp=? WHERE id=?",
                               ("2026-11-01 06:30:00", key))
            handle.close()
            coords = {"lat": 0, "lon": 0}
            for lang, word in (("en", "Temperature"), ("zh-CN", "温度")):
                req = self.client.post("/get_history?lang=" + lang, json=coords)
                row = req.json["history"][0]
                self.assertEqual(row["observed_at"], "2026-11-01T06:30:00+00:00")
                self.assertEqual(row["timestamp"], "2026-11-01 01:30:00")
                self.assertIn(word, row["formatted"])
                self.assertEqual(row["timezone"], "America/New_York")
        self.network.assert_not_called()

    def test_weather_alert_crosses_daylight_saving(self):
        start = int(datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc).timestamp())
        doc = {"timezone": "America/New_York", "alerts": [
            {"event": "Test", "start": start, "end": start + 3600, "sender_name": "Fixture"},
            {"event": "No time given"},
        ]}
        for lang, term in (("en", "Issued by"), ("zh-CN", "发布单位")):
            value, second = get_weather_alerts(doc, lang)
            self.assertIn("01:30 EDT", value)
            self.assertIn("01:30 EST", value)
            self.assertIn(term, value)
            self.assertIn("No time given", second)
        self.assertEqual(weather_zone("Invalid/Zone").zone, "UTC")
        self.assertEqual(weather_zone(None).zone, "UTC")


class PublicEntryTests(unittest.TestCase):
    def test_catalogue_parity(self):
        en, zh = CATALOGUE["en"], CATALOGUE["zh-CN"]
        self.assertEqual(en.keys(), zh.keys())
        tokens = lambda value: {field for _, field, _, _ in Formatter().parse(value) if field}
        for key in en:
            self.assertTrue(en[key] and zh[key], key)
            self.assertEqual(tokens(en[key]), tokens(zh[key]), key)
        for f in ("templates/index.html", "static/script.js", "core/weather.py"):
            src = (ROOT / f).read_text(encoding="utf-8")
            for key in re.findall(r"\bt\('([a-z_]+)'", src):
                self.assertIn(key, en, f)

    def test_readmes_link_both_directions_and_match_commands(self):
        docs = [(ROOT / f).read_text(encoding="utf-8") for f in ("README.md", "README.en.md")]
        for source, counterpart in zip(docs, ("README.en.md", "README.md")):
            self.assertIn(f"]({counterpart})", "\n".join(source.splitlines()[:4]))
            for variable in ("OWM_API_KEY", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "WEATHER_DB_PATH"):
                self.assertIn(variable, source)
            anchors = {re.sub(r"[^\w -]", "", heading.casefold()).replace(" ", "-")
                       for heading in re.findall(r"^#{1,6} (.+)$", source, re.MULTILINE)}
            for url in re.findall(r"\]\(([^)]+)\)", source):
                link = urlsplit(url)
                if link.scheme:
                    self.assertIn(link.scheme, ("https", "http"))
                    if link.scheme == "http":
                        self.assertEqual(link.hostname, "127.0.0.1")
                elif link.path:
                    target = (ROOT / unquote(link.path)).resolve()
                    self.assertTrue(target.is_relative_to(ROOT) and target.exists(), url)
                else:
                    self.assertIn(unquote(link.fragment), anchors, url)
        blocks = lambda doc: re.findall(r"```(?:sh|powershell)\n(.*?)\n```", doc, re.S)
        self.assertTrue(blocks(docs[0]))
        self.assertEqual(blocks(docs[0]), blocks(docs[1]))
