#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prueba aislada de ECMWF IFS ENS y NOAA GEFS para Meteo Radar Sanse.

No modifica radar.json ni utiliza/modifica el motor actual de Meteo Radar.
Genera:
  - ensemble_test_sanse.json: respuestas y estadísticas derivadas.
  - ensemble_test_sanse.md: resumen legible de la prueba.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median

import requests

LOCATION = {
    "name": "San Sebastián de los Reyes",
    "latitude": 40.5479,
    "longitude": -3.6262,
    "elevation": 670,
    "timezone": "Europe/Madrid",
}

API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
OUTPUT_JSON = Path("ensemble_test_sanse.json")
OUTPUT_MD = Path("ensemble_test_sanse.md")
FORECAST_HOURS = 120

MODELS = {
    "ecmwf": {
        "name": "ECMWF IFS Ensemble 0.25°",
        "api_id": "ecmwf_ifs025_ensemble",
        "expected_members": 51,
    },
    "gefs": {
        "name": "NOAA GEFS 0.25°",
        "api_id": "ncep_gefs025",
        "expected_members": 31,
    },
}

VARIABLES = ["temperature_2m", "precipitation", "wind_speed_10m"]
UNITS = {
    "temperature_2m": "°C",
    "precipitation": "mm",
    "wind_speed_10m": "km/h",
}
STAT_SUFFIXES = {
    "mean", "median", "spread", "min", "max",
    "p10", "p25", "p50", "p75", "p90",
    "control", "member00",
}


def percentile(values: list[float], p: float) -> float | None:
    """Percentil lineal inclusivo, sin dependencias externas."""
    clean = sorted(v for v in values if math.isfinite(v))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    pos = (len(clean) - 1) * p / 100.0
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return clean[low]
    return clean[low] + (clean[high] - clean[low]) * (pos - low)


def finite_values(values) -> list[float]:
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, (int, float)) and math.isfinite(value):
            result.append(float(value))
        else:
            result.append(float("nan"))
    return result


def request_model(short_name: str, config: dict) -> dict:
    params = {
        "latitude": LOCATION["latitude"],
        "longitude": LOCATION["longitude"],
        "elevation": LOCATION["elevation"],
        "timezone": LOCATION["timezone"],
        "forecast_hours": FORECAST_HOURS,
        "hourly": ",".join(VARIABLES),
        "models": config["api_id"],
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "cell_selection": "land",
    }

    last_error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            payload = response.json()

            if payload.get("error"):
                raise RuntimeError(payload.get("reason", "Error devuelto por la API"))

            hourly = payload.get("hourly")
            if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
                raise ValueError("La respuesta no contiene una serie hourly.time válida.")

            if not hourly["time"]:
                raise ValueError("La API ha devuelto una serie horaria vacía.")

            return {
                "status": "ok",
                "model": config["name"],
                "api_id": config["api_id"],
                "expected_members": config["expected_members"],
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "request_url": response.url,
                "metadata": {
                    key: payload.get(key)
                    for key in (
                        "latitude", "longitude", "elevation", "timezone",
                        "timezone_abbreviation", "utc_offset_seconds",
                        "generationtime_ms",
                    )
                },
                "hourly": hourly,
            }

        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            print(f"[{short_name.upper()}] intento {attempt}/3: {last_error}", flush=True)
            if attempt < 3:
                time.sleep(attempt * 5)

    return {
        "status": "error",
        "model": config["name"],
        "api_id": config["api_id"],
        "expected_members": config["expected_members"],
        "error": last_error,
    }


def identify_series(hourly: dict, variable: str) -> dict:
    """Identifica miembros, control y posibles estadísticas publicadas por API."""
    member_pattern = re.compile(rf"^{re.escape(variable)}_member\d+$")
    members = sorted(
        key for key in hourly
        if member_pattern.match(key) and not key.endswith("_member00")
    )
    control_key = f"{variable}_control"
    if control_key not in hourly:
        control_key = f"{variable}_member00" if f"{variable}_member00" in hourly else None

    stats = {}
    for suffix in STAT_SUFFIXES:
        key = f"{variable}_{suffix}"
        if key in hourly and key != control_key:
            stats[suffix] = key

    return {
        "members": members,
        "control_key": control_key,
        "published_statistic_keys": stats,
        "all_variable_keys": sorted(
            key for key in hourly
            if key == variable or key.startswith(variable + "_")
        ),
    }


def calculate_statistics(hourly: dict, variable: str, member_keys: list[str], control_key: str | None) -> dict:
    times = hourly.get("time", [])
    member_arrays = {key: finite_values(hourly.get(key)) for key in member_keys}
    control = finite_values(hourly.get(control_key)) if control_key else []

    result = {
        "unit": UNITS[variable],
        # El control forma parte del ensemble total y participa en la distribución.
        "members_count": len(member_keys) + (1 if control_key else 0),
        "mean": [],
        "median": [],
        "p10": [],
        "p25": [],
        "p75": [],
        "p90": [],
        "minimum": [],
        "maximum": [],
        "control": [],
        "valid_members_per_hour": [],
    }

    for index in range(len(times)):
        values = [
            arr[index] for arr in member_arrays.values()
            if index < len(arr) and math.isfinite(arr[index])
        ]
        if index < len(control) and math.isfinite(control[index]):
            values.append(control[index])
        result["valid_members_per_hour"].append(len(values))
        result["mean"].append(mean(values) if values else None)
        result["median"].append(median(values) if values else None)
        result["p10"].append(percentile(values, 10))
        result["p25"].append(percentile(values, 25))
        result["p75"].append(percentile(values, 75))
        result["p90"].append(percentile(values, 90))
        result["minimum"].append(min(values) if values else None)
        result["maximum"].append(max(values) if values else None)
        result["control"].append(
            control[index] if index < len(control) and math.isfinite(control[index]) else None
        )

    return result


def inspect_model(short_name: str, model_data: dict) -> dict:
    if model_data.get("status") != "ok":
        return {"status": "error", "error": model_data.get("error")}

    hourly = model_data["hourly"]
    times = hourly["time"]
    variables = {}
    checks = []

    for variable in VARIABLES:
        found = identify_series(hourly, variable)
        stats = calculate_statistics(
            hourly, variable, found["members"], found["control_key"]
        )
        variables[variable] = {
            **found,
            "statistics": stats,
        }

        member_count = len(found["members"])
        total_count = member_count + (1 if found["control_key"] is not None else 0)
        checks.append({
            "variable": variable,
            "perturbed_member_series": member_count,
            "ensemble_total_including_control": total_count,
            "expected_members": model_data["expected_members"],
            "member_count_matches_expected": total_count == model_data["expected_members"],
            "control_found": found["control_key"] is not None,
            "time_length": len(times),
            "all_members_have_time_length": all(
                isinstance(hourly.get(key), list) and len(hourly[key]) == len(times)
                for key in found["members"]
            ),
        })

    time_deltas = []
    parsed = []
    for value in times:
        try:
            parsed.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except (TypeError, ValueError):
            parsed.append(None)
    for left, right in zip(parsed, parsed[1:]):
        if left is not None and right is not None:
            time_deltas.append((right - left).total_seconds() / 3600)

    return {
        "status": "ok",
        "model": model_data["model"],
        "api_id": model_data["api_id"],
        "metadata": model_data.get("metadata", {}),
        "time": times,
        "time_steps": len(times),
        "time_step_hours_observed": sorted(set(time_deltas)),
        "variables": variables,
        "checks": checks,
    }


def write_markdown(results: dict) -> None:
    lines = [
        "# Prueba de ensembles · Meteo Radar Sanse",
        "",
        f"- Generado: {results['generated_at']}",
        f"- Punto: {LOCATION['name']} ({LOCATION['latitude']}, {LOCATION['longitude']})",
        f"- Altitud solicitada: {LOCATION['elevation']} m",
        f"- Horizonte solicitado: {FORECAST_HOURS} horas",
        "- Variables: temperatura, precipitación y viento a 10 m",
        "",
        "## Resultado por modelo",
        "",
    ]

    for short_name, model in results["models"].items():
        lines.append(f"### {short_name.upper()} — {model.get('model', MODELS[short_name]['name'])}")
        if model.get("status") != "ok":
            lines += [f"- **ERROR:** {model.get('error')}", ""]
            continue

        lines += [
            f"- Identificador API: `{model['api_id']}`",
            f"- Horas recibidas: {model['time_steps']}",
            f"- Intervalos temporales observados (h): `{model['time_step_hours_observed']}`",
            "",
            "| Variable | Miembros perturbados | Total con control | Esperados | Control | Longitud correcta |",
            "|---|---:|---:|---:|---|---|",
        ]
        for check in model["checks"]:
            lines.append(
                f"| {check['variable']} | {check['perturbed_member_series']} | "
                f"{check['ensemble_total_including_control']} | {check['expected_members']} | "
                f"{'Sí' if check['control_found'] else 'No'} | "
                f"{'Sí' if check['all_members_have_time_length'] else 'No'} |"
            )
        lines.append("")
        for variable, data in model["variables"].items():
            stats = data["statistics"]
            valid_counts = stats["valid_members_per_hour"]
            minimum = min(valid_counts) if valid_counts else 0
            maximum = max(valid_counts) if valid_counts else 0
            lines.append(
                f"- `{variable}`: {data['members_count']} miembros totales (incluido el control); "
                f"miembros válidos por hora: {minimum}–{maximum}."
            )
        lines.append("")

    lines += [
        "## Interpretación y límites",
        "",
        "- Los percentiles se calculan a partir de las series individuales recibidas.",
        "- La media y la mediana son cálculos de esta prueba; no se sustituyen por la predicción determinista.",
        "- El miembro de control solo se identifica si la API lo entrega explícitamente.",
        "- La API puede interpolar a una hora común datos cuyo paso nativo sea de 3 horas; "
        "el intervalo recibido no debe confundirse con la resolución nativa del modelo.",
        "- Esta prueba no modifica `data/radar.json` ni el motor de Radar.",
        "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    print("METEO RADAR SANSE · PRUEBA ENSEMBLE FASE 1", flush=True)
    print(f"Punto: {LOCATION['latitude']}, {LOCATION['longitude']} · {LOCATION['elevation']} m", flush=True)

    raw_models = {}
    inspected_models = {}

    for short_name, config in MODELS.items():
        print(f"\nConsultando {config['name']} ({config['api_id']})...", flush=True)
        raw_models[short_name] = request_model(short_name, config)
        inspected_models[short_name] = inspect_model(short_name, raw_models[short_name])
        if inspected_models[short_name].get("status") == "ok":
            print(
                f"OK: {inspected_models[short_name]['time_steps']} horas recibidas.",
                flush=True,
            )
        else:
            print(f"ERROR: {inspected_models[short_name].get('error')}", flush=True)

    results = {
        "project": "Meteo Radar Sanse · Ensemble Fase 1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "location": LOCATION,
        "forecast_hours_requested": FORECAST_HOURS,
        "variables_requested": VARIABLES,
        "models": inspected_models,
        "raw_hourly": {
            name: data.get("hourly")
            for name, data in raw_models.items()
            if data.get("status") == "ok"
        },
    }

    OUTPUT_JSON.write_text(
        json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    write_markdown(results)

    successful = sum(m.get("status") == "ok" for m in inspected_models.values())
    print(f"\nModelos recibidos correctamente: {successful}/{len(MODELS)}", flush=True)
    print(f"Archivos generados: {OUTPUT_JSON} y {OUTPUT_MD}", flush=True)

    # La prueba termina con error si no se ha recibido ningún modelo.
    return 0 if successful else 1


if __name__ == "__main__":
    sys.exit(main())
