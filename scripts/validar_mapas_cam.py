#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación en vivo de AROME HD y ARPEGE nieve para MAPAS METEO CAM.

No modifica data/radar.json ni consume datos de otros proyectos.
Genera data/mapas_cam_validacion.json como informe de diagnóstico.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://api.open-meteo.com/v1/meteofrance"
TIMEZONE = "Europe/Madrid"
OUT = Path("data/mapas_cam_validacion.json")
LOCATIONS = [
    {"id": "sanse", "name": "San Sebastián de los Reyes", "latitude": 40.547900, "longitude": -3.626200, "elevation": 670},
    {"id": "valdemoro", "name": "Valdemoro", "latitude": 40.190453, "longitude": -3.677503, "elevation": 615},
    {"id": "hortaleza", "name": "Hortaleza", "latitude": 40.469457, "longitude": -3.640482, "elevation": 720},
    {"id": "aranjuez", "name": "Aranjuez", "latitude": 40.032210, "longitude": -3.603967, "elevation": 489},
    {"id": "alcala", "name": "Alcalá de Henares", "latitude": 40.481512, "longitude": -3.367952, "elevation": 587},
    {"id": "collado_villalba", "name": "Collado Villalba", "latitude": 40.635158437453, "longitude": -4.026910552979507, "elevation": 917},
    {"id": "rascafria", "name": "Rascafría", "latitude": 40.904266, "longitude": -3.880273, "elevation": 1163},
    {"id": "cercedilla", "name": "Cercedilla", "latitude": 40.741467, "longitude": -4.055026, "elevation": 1188},
    {"id": "somosierra", "name": "Somosierra", "latitude": 41.133200, "longitude": -3.581600, "elevation": 1434},
]
AROME_HOURLY = [
    "temperature_2m", "apparent_temperature", "precipitation", "rain",
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
    "relative_humidity_2m", "cloud_cover", "weather_code",
]
AROME_DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum"]
ARPEGE_HOURLY = ["snowfall"]
ARPEGE_DAILY = ["snowfall_sum"]


def fetch(params: dict) -> dict:
    last_error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API, params=params, timeout=(10, 70))
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("error"):
                raise ValueError(str(payload.get("reason", "Respuesta JSON no válida")))
            return payload
        except (requests.RequestException, ValueError) as exc:
            last_error = str(exc)
            if attempt < 3:
                time.sleep(attempt * 2)
    raise RuntimeError(last_error or "Error desconocido")


def count_values(data: dict, section: str, fields: list[str]) -> dict:
    block = data.get(section) or {}
    result = {}
    for field in fields:
        values = block.get(field)
        if isinstance(values, list):
            result[field] = {
                "non_null": sum(value is not None for value in values),
                "total": len(values),
                "first": next((v for v in values if v is not None), None),
            }
        else:
            result[field] = {"non_null": 0, "total": 0, "first": None}
    return result


def main() -> int:
    report = {
        "project": "MAPAS METEO CAM",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "timezone": TIMEZONE,
        "locations": [],
        "summary": {"locations": len(LOCATIONS), "arome_hd_ok": 0, "arpege_snow_ok": 0, "errors": 0},
        "notes": [
            "AROME HD se valida solo para variables generales; no se solicita nieve a este modelo.",
            "ARPEGE Europe se consulta exclusivamente para nieve.",
            "Los valores nulos se conservan; no se interpolan ni se rellenan.",
        ],
    }

    for location in LOCATIONS:
        item = {"location": location, "arome_hd": {}, "arpege_europe_snow": {}}
        common = {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "elevation": location["elevation"],
            "timezone": TIMEZONE,
            "wind_speed_unit": "kmh",
            "temperature_unit": "celsius",
            "precipitation_unit": "mm",
        }
        try:
            arome = fetch({
                **common, "models": "meteofrance_arome_france_hd",
                "forecast_days": 2,
                "hourly": ",".join(AROME_HOURLY),
                "daily": ",".join(AROME_DAILY),
            })
            hourly = count_values(arome, "hourly", AROME_HOURLY)
            daily = count_values(arome, "daily", AROME_DAILY)
            times = (arome.get("hourly") or {}).get("time") or []
            temperature_ok = hourly["temperature_2m"]["non_null"] > 0
            item["arome_hd"] = {
                "status": "ok" if temperature_ok else "no_data",
                "model": "meteofrance_arome_france_hd",
                "returned_coordinates": {"latitude": arome.get("latitude"), "longitude": arome.get("longitude"), "elevation": arome.get("elevation")},
                "hourly_count": len(times),
                "first_time": times[0] if times else None,
                "last_time": times[-1] if times else None,
                "hourly_fields": hourly,
                "daily_fields": daily,
            }
            if temperature_ok:
                report["summary"]["arome_hd_ok"] += 1
        except Exception as exc:
            item["arome_hd"] = {"status": "error", "error": str(exc)}
            report["summary"]["errors"] += 1

        try:
            arpege = fetch({
                **common, "models": "meteofrance_arpege_europe",
                "forecast_days": 4,
                "hourly": ",".join(ARPEGE_HOURLY),
                "daily": ",".join(ARPEGE_DAILY),
            })
            hourly = count_values(arpege, "hourly", ARPEGE_HOURLY)
            daily = count_values(arpege, "daily", ARPEGE_DAILY)
            times = (arpege.get("hourly") or {}).get("time") or []
            snow_ok = daily["snowfall_sum"]["non_null"] > 0 or hourly["snowfall"]["non_null"] > 0
            item["arpege_europe_snow"] = {
                "status": "ok" if snow_ok else "no_snow_data",
                "model": "meteofrance_arpege_europe",
                "returned_coordinates": {"latitude": arpege.get("latitude"), "longitude": arpege.get("longitude"), "elevation": arpege.get("elevation")},
                "hourly_count": len(times),
                "first_time": times[0] if times else None,
                "last_time": times[-1] if times else None,
                "hourly_fields": hourly,
                "daily_fields": daily,
            }
            if snow_ok:
                report["summary"]["arpege_snow_ok"] += 1
        except Exception as exc:
            item["arpege_europe_snow"] = {"status": "error", "error": str(exc)}
            report["summary"]["errors"] += 1

        report["locations"].append(item)
        print(
            f"{location['name']}: AROME HD={item['arome_hd'].get('status')} · "
            f"ARPEGE nieve={item['arpege_europe_snow'].get('status')}"
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nResumen:", json.dumps(report["summary"], ensure_ascii=False))
    print(f"Informe: {OUT}")
    return 0 if report["summary"]["arome_hd_ok"] == len(LOCATIONS) and report["summary"]["arpege_snow_ok"] == len(LOCATIONS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
