#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Motor independiente de datos para MAPAS METEO CAM.

Actualización forzada de previsiones para validar los horizontes reales tras la
corrección de selección de iconos del visor.

No modifica data/radar.json ni consume las ubicaciones del radar principal.
AROME HD aporta las variables generales; ARPEGE Europe aporta únicamente
la nieve de AROME*.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

OUTPUT = Path("data/mapas_cam.json")
TIMEZONE = "Europe/Madrid"
API_STANDARD = "https://api.open-meteo.com/v1/forecast"
API_METEOFRANCE = "https://api.open-meteo.com/v1/meteofrance"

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

HOURLY = [
    "temperature_2m", "apparent_temperature", "precipitation", "rain",
    "snowfall", "weather_code", "wind_speed_10m", "wind_direction_10m",
    "wind_gusts_10m", "relative_humidity_2m", "cloud_cover",
]
DAILY = [
    "weather_code", "temperature_2m_max", "temperature_2m_min",
    "precipitation_sum", "wind_speed_10m_max", "wind_gusts_10m_max",
]
SNOW_HOURLY = ["snowfall"]
SNOW_DAILY = ["snowfall_sum"]

MODELS = {
    "ecmwf": {"id": "ecmwf_ifs025", "api": API_STANDARD, "days": 4},
    "gfs": {"id": "gfs_seamless", "api": API_STANDARD, "days": 4},
    "arome": {"id": "meteofrance_arome_france_hd", "api": API_METEOFRANCE, "hours": 48},
}

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MeteoRadar-MAPAS-METEO-CAM/1.0"})


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    last_error = None
    for attempt in range(1, 4):
        try:
            response = SESSION.get(url, params=params, timeout=(10, 70))
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("error"):
                raise ValueError(str(payload.get("reason", "Respuesta JSON no válida")))
            hourly = payload.get("hourly") or {}
            times = hourly.get("time")
            if not isinstance(times, list) or not times:
                raise ValueError("La respuesta no contiene horas de previsión.")
            return payload
        except (requests.RequestException, ValueError) as exc:
            last_error = str(exc)
            print(f"  Intento {attempt}/3: {last_error}")
            if attempt < 3:
                time.sleep(attempt * 2)
    raise RuntimeError(last_error or "Error desconocido")


def request_model(location: dict, model_key: str) -> dict:
    meta = MODELS[model_key]
    common = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "elevation": location["elevation"],
        "timezone": TIMEZONE,
        "wind_speed_unit": "kmh",
        "temperature_unit": "celsius",
        "precipitation_unit": "mm",
        "models": meta["id"],
        "hourly": ",".join(HOURLY),
        "daily": ",".join(DAILY),
    }
    if "hours" in meta:
        common["forecast_hours"] = meta["hours"]
    else:
        common["forecast_days"] = meta["days"]
    payload = fetch_json(meta["api"], common)
    return {
        "status": "ok",
        "model": meta["id"],
        "retrieved_at": now_utc(),
        "returned_coordinates": {
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
            "elevation": payload.get("elevation"),
        },
        "hourly": payload.get("hourly") or {},
        "hourly_units": payload.get("hourly_units") or {},
        "daily": payload.get("daily") or {},
        "daily_units": payload.get("daily_units") or {},
    }


def request_arpege_snow(location: dict) -> dict:
    params = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "elevation": location["elevation"],
        "timezone": TIMEZONE,
        "temperature_unit": "celsius",
        "precipitation_unit": "mm",
        "forecast_days": 4,
        "models": "meteofrance_arpege_europe",
        "hourly": ",".join(SNOW_HOURLY),
        "daily": ",".join(SNOW_DAILY),
    }
    payload = fetch_json(API_METEOFRANCE, params)
    return {
        "status": "ok",
        "model": "meteofrance_arpege_europe",
        "role": "snow_only_for_arome",
        "retrieved_at": now_utc(),
        "returned_coordinates": {
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
            "elevation": payload.get("elevation"),
        },
        "hourly": payload.get("hourly") or {},
        "hourly_units": payload.get("hourly_units") or {},
        "daily": payload.get("daily") or {},
        "daily_units": payload.get("daily_units") or {},
    }


def keep_previous(previous: dict, key: str, error: str) -> dict:
    previous_hourly = previous.get("hourly") or {}
    if previous.get("status") in ("ok", "stale") and previous_hourly.get("time"):
        return {
            **previous,
            "status": "stale",
            "error": error,
            "last_successful_at": previous.get("retrieved_at") or previous.get("last_successful_at"),
        }
    return {"status": "error", "error": error}


def load_previous() -> dict:
    try:
        if OUTPUT.exists():
            return json.loads(OUTPUT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"AVISO: no se pudo leer el archivo anterior: {exc}")
    return {}


def main() -> int:
    previous = load_previous()
    previous_locations = previous.get("locations") or {}
    results: dict[str, dict] = {}
    tasks = {}

    print("MAPAS METEO CAM · consulta independiente de nueve ubicaciones")
    with ThreadPoolExecutor(max_workers=4) as executor:
        for location in LOCATIONS:
            for model_key in MODELS:
                tasks[executor.submit(request_model, location, model_key)] = (location, model_key)
            tasks[executor.submit(request_arpege_snow, location)] = (location, "arome_snow")

        for future in as_completed(tasks):
            location, key = tasks[future]
            try:
                result = future.result()
            except Exception as exc:
                error = str(exc)
                previous_block = (previous_locations.get(location["id"]) or {}).get(
                    "arome_snow" if key == "arome_snow" else key, {}
                )
                result = keep_previous(previous_block, key, error)
                print(f"AVISO {location['name']} · {key}: {result['status']} · {error}")
            else:
                print(f"OK {location['name']} · {key}: {result.get('status')}")
            results.setdefault(location["id"], {})[
                "arome_snow" if key == "arome_snow" else key
            ] = result

    locations_out = {}
    summary = {
        "locations": len(LOCATIONS),
        "models": {key: {"fresh": 0, "stale": 0, "error": 0} for key in MODELS},
        "arome_snow": {"fresh": 0, "stale": 0, "error": 0},
    }
    for location in LOCATIONS:
        blocks = results.get(location["id"], {})
        for key in MODELS:
            status = blocks.get(key, {}).get("status", "error")
            summary["models"][key][status if status in ("fresh", "stale") else ("fresh" if status == "ok" else "error")] += 1
        snow_status = blocks.get("arome_snow", {}).get("status", "error")
        summary["arome_snow"][snow_status if snow_status in ("fresh", "stale") else ("fresh" if snow_status == "ok" else "error")] += 1
        locations_out[location["id"]] = {
            **location,
            "models": {key: blocks.get(key, {"status": "error", "error": "Sin resultado"}) for key in MODELS},
            "arome_snow": blocks.get("arome_snow", {"status": "error", "error": "Sin resultado"}),
        }

    usable = sum(
        1 for location in locations_out.values()
        for block in [*location["models"].values(), location["arome_snow"]]
        if block.get("status") in ("ok", "stale") and (block.get("hourly") or {}).get("time")
    )
    if usable == 0:
        raise RuntimeError("Ninguna consulta produjo datos nuevos ni conservados; no se modifica el JSON anterior.")

    output = {
        "project": "MAPAS METEO CAM",
        "version": "1.0",
        "generated_at": now_utc(),
        "timezone": TIMEZONE,
        "horizons_hours": [24, 48, 72],
        "arome_note": (
            "AROME* usa AROME France HD para todas las variables generales. "
            "Únicamente la nieve procede de ARPEGE Europe."
        ),
        "locations": locations_out,
        "summary": summary,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(OUTPUT)
    print(f"Archivo generado: {OUTPUT} · bloques utilizables: {usable}/36")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
