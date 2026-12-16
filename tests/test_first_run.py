"""Exercise setup and provider boundaries without keys, location access or a local database."""
import unittest
from unittest.mock import patch

with patch('core.database.init_db'):
    import app


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        for config in (app.WeatherConfig, app.DeepSeekConfig):
            key = patch.object(config, 'API_KEY', '')
            key.start()
            self.addCleanup(key.stop)
        network = patch('requests.sessions.Session.request', side_effect=AssertionError('unexpected network call'))
        self.network = network.start()
        self.addCleanup(network.stop)

    def test_unavailable_database_is_not_empty_history_and_recovers(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from core import database

        with TemporaryDirectory() as folder:
            path = Path(folder) / "later" / "history.db"
            with patch.object(database, "DATA_FILE", path):
                for locale in ("en", "zh-CN"):
                    result = self.client.post("/get_history?lang=" + locale, json={"lat": 0, "lon": 0})
                    self.assertEqual(result.status_code, 500)
                    self.assertEqual(result.json["error_code"], "history_data_error")
                path.parent.mkdir()
                database.init_db()
                result = self.client.post("/get_history", json={"lat": 0, "lon": 0})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json["history"], [])
        self.network.assert_not_called()

    def test_unconfigured(self):
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('data-weather-ready="no"', html)
        self.assertIn('.env.example', html)
        self.assertEqual(self.client.post('/get_weather', json={'lat': 0, 'lon': 0}).status_code, 503)
        self.assertEqual(self.client.post('/get_location_name', json={'lat': 0, 'lon': 0}).json['location_name'], '')
        self.assertEqual(self.client.post('/get_advice', json={}).status_code, 503)
        self.network.assert_not_called()

    def test_weather_only(self):
        app.WeatherConfig.API_KEY = 'local-weather-fixture'
        html = self.client.get('/').get_data(as_text=True)
        self.assertIn('data-weather-ready="yes"', html)
        self.assertIn('data-ai-ready="no"', html)
        self.assertNotIn(app.WeatherConfig.API_KEY, html)
        with patch('app.get_weather_data', return_value={'current': {'temp': 20}}), \
             patch('app.save_weather_record', return_value=1):
            result = self.client.post('/get_weather', json={'lat': 0, 'lon': 0})
            self.assertTrue(result.json['success'])
            self.assertEqual(result.json['record_id'], 1)
        self.assertEqual(self.client.post('/get_advice', json={}).status_code, 503)
        self.network.assert_not_called()

    def test_out_of_range_does_not_request_data(self):
        app.WeatherConfig.API_KEY = 'local-weather-fixture'
        for coords in ({'lat': 91, 'lon': 0}, {'lat': 0, 'lon': -181}, {'lat': None, 'lon': 0}):
            self.assertEqual(self.client.post('/get_weather', json=coords).status_code, 400)
            self.assertEqual(self.client.post('/get_location_name', json=coords).json['location_name'], '')
        self.network.assert_not_called()

    def test_city_lookup_and_timeout(self):
        app.WeatherConfig.API_KEY = 'local-weather-fixture'
        with patch('requests.get') as lookup:
            lookup.return_value.status_code = 200
            lookup.return_value.json.return_value = [{'name': 'Sample'}]
            result = self.client.post('/get_location_name', json={'lat': 0, 'lon': 0})
            self.assertEqual(result.json['location_name'], 'Sample')
            self.assertTrue(lookup.call_args.args[0].startswith('https://'))
            self.assertGreater(lookup.call_args.kwargs['timeout'], 0)
        self.network.assert_not_called()

    def test_failed_ai_is_not_saved_or_retried(self):
        app.DeepSeekConfig.API_KEY = 'local-ai-fixture'
        self.assertNotIn(app.DeepSeekConfig.API_KEY, self.client.get('/').get_data(as_text=True))
        with patch('requests.post') as post, patch('app.save_advice_record') as save:
            post.return_value.status_code = 503
            result = self.client.post('/get_advice', json={
                'weather_data': {'current': {'temp': 20}}, 'force_update': True, 'record_id': 1,
            })
            self.assertFalse(result.json['need_update'])
            self.assertTrue(result.json['advice'])
            post.assert_called_once()
            self.assertIn('timeout', post.call_args.kwargs)
            save.assert_not_called()
        self.network.assert_not_called()


if __name__ == '__main__':
    unittest.main()
