import unittest
from unittest.mock import patch

import meteo_radar


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "latitude": 40.0,
            "longitude": -3.0,
            "elevation": 600,
            "hourly": {
                "time": ["2026-12-24T00:00", "2026-12-24T01:00"],
                "precipitation": [-0.2, 0.0],
                "rain": [-0.1, None],
            },
            "daily": {
                "time": ["2026-12-24"],
                "precipitation_sum": [-0.3],
            },
        }


class EcmwfPrecipitationTests(unittest.TestCase):
    @patch("meteo_radar.requests.get", return_value=FakeResponse())
    def test_ecmwf_negative_hourly_rain_and_daily_values_are_zero(self, _get):
        result = meteo_radar.get_model_forecast(meteo_radar.MODELS["ecmwf"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["hourly"]["precipitation"], [0.0, 0.0])
        self.assertEqual(result["hourly"]["rain"], [0.0, None])
        self.assertEqual(result["daily"]["precipitation_sum"], [0.0])

    @patch("meteo_radar.requests.get", return_value=FakeResponse())
    def test_non_ecmwf_models_are_not_modified_by_ecmwf_rule(self, _get):
        result = meteo_radar.get_model_forecast(meteo_radar.MODELS["gfs"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["hourly"]["precipitation"], [-0.2, 0.0])
        self.assertEqual(result["hourly"]["rain"], [-0.1, None])
        self.assertEqual(result["daily"]["precipitation_sum"], [-0.3])


if __name__ == "__main__":
    unittest.main()
