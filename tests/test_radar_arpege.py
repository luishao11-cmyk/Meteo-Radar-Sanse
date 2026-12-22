import unittest
from unittest.mock import Mock, patch

import meteo_radar


class ArpegeSnowTests(unittest.TestCase):
    @patch("meteo_radar.requests.get")
    def test_arpege_request_contains_only_snowfall(self, get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "latitude": 40.55,
            "longitude": -3.62,
            "elevation": 670,
            "hourly": {
                "time": ["2026-12-22T12:00", "2026-12-22T13:00"],
                "snowfall": [0.0, 1.4],
            },
            "hourly_units": {"time": "iso8601", "snowfall": "cm"},
        }
        get.return_value = response

        result = meteo_radar.get_arpege_snow_forecast()

        params = get.call_args.kwargs["params"]
        self.assertEqual(params["models"], "meteofrance_arpege_europe")
        self.assertEqual(params["hourly"], "snowfall")
        self.assertEqual(params["forecast_days"], 4)
        self.assertNotIn("daily", params)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["role"], "snow_only_for_arome")
        self.assertEqual(result["hourly"]["snowfall"], [0.0, 1.4])

    @patch("meteo_radar.time.sleep")
    @patch("meteo_radar.requests.get")
    def test_arpege_missing_snow_returns_error_without_substitution(self, get, _sleep):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "hourly": {
                "time": ["2026-12-22T12:00"],
                "temperature_2m": [2.0],
            }
        }
        get.return_value = response

        result = meteo_radar.get_arpege_snow_forecast()

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["model"], "meteofrance_arpege_europe")
        self.assertNotIn("snowfall", result.get("hourly", {}))
        self.assertEqual(get.call_count, 3)

    @patch("meteo_radar.requests.get")
    def test_arome_hd_request_does_not_request_snow_but_ecmwf_keeps_it(self, get):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "hourly": {
                "time": ["2026-12-22T12:00"],
                "temperature_2m": [4.0],
                "snowfall": [0.0],
            },
            "daily": {"time": ["2026-12-22"]},
        }
        get.return_value = response

        meteo_radar.get_model_forecast(meteo_radar.MODELS["arome"])
        arome_hourly = get.call_args.kwargs["params"]["hourly"]
        self.assertNotIn("snowfall", arome_hourly.split(","))

        meteo_radar.get_model_forecast(meteo_radar.MODELS["ecmwf"])
        ecmwf_hourly = get.call_args.kwargs["params"]["hourly"]
        self.assertIn("snowfall", ecmwf_hourly.split(","))


if __name__ == "__main__":
    unittest.main()
