#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prueba aislada de ECMWF IFS ENS y NOAA GEFS para Meteo Radar Sanse.

No modifica radar.json ni el motor actual de Meteo Radar.
Permite consultar la API o reprocesar un JSON anterior:
    python meteo_ensemble_test.py
    python meteo_ensemble_test.py --input-json ensemble_test_sanse.json
"""

from __future__ import annotations

import argparse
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
UNITS = {"temperature_2m": "°C", "precipitation": "mm", "wind_speed_10m": "km/h"}
STAT_SUFFIXES = {
    "mean", "median", "spread", "min", "max", "p10", "p25", "p50",
    "p75", "p90", "control", "member00",
}


def percentile(values: list[float], p: float) -> float | None:
    clean = sorted(v for v in values if math.isfinite(v))
    if not clean:
        return None
    if len(clean) == 1:
        return clean[0]
    pos = (len(clean) - 1) * p / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return clean[lo] if lo == hi else clean[lo] + (clean[hi] - clean[lo]) * (pos - lo)


def numeric_array(values) -> list[float]:
    if not isinstance(values, list):
        return []
    return [
        float(v) if isinstance(v, (int, float)) and math.isfinite(v) else float("nan")
        for v in values
    ]


def identify_series(hourly: dict, variable: str) -> dict:
    """Encuentra perturbados y control según los nombres reales de Open-Meteo.

    En la respuesta de esta prueba, la clave sin sufijo (p. ej. temperature_2m)
    representa el pronóstico de control. Se admiten también los nombres
    explícitos *_control y *_member00 por compatibilidad.
    """
    pattern = re.compile(rf"^{re.escape(variable)}_member\d+$")
    members = sorted(
        key for key in hourly
        if pattern.fullmatch(key) and not key.endswith("_member00")
    )

    if f"{variable}_control" in hourly:
        control_key = f"{variable}_control"
    elif f"{variable}_member00" in hourly:
        control_key = f"{variable}_member00"
    elif variable in hourly:
        control_key = variable
    else:
        control_key = None

    published = {}
    for suffix in STAT_SUFFIXES:
        key = f"{variable}_{suffix}"
        if key in hourly and key != control_key:
            published[suffix] = key

    return {
        "members": members,
        "control_key": control_key,
        "published_statistic_keys": published,
        "all_variable_keys": sorted(
            key for key in hourly if key == variable or key.startswith(variable + "_")
        ),
    }


def calculate_statistics(hourly: dict, variable: str, member_keys: list[str],
                          control_key: str | None) -> dict:
    times = hourly.get("time", [])
    arrays = {key: numeric_array(hourly.get(key)) for key in member_keys}
    control = numeric_array(hourly.get(control_key)) if control_key else []

    result = {
        "unit": UNITS[variable],
        "members_count": len(member_keys) + int(control_key is not None),
        "perturbed_members_count": len(member_keys),
        "control_included": control_key is not None,
        "mean": [], "median": [], "p10": [], "p25": [], "p75": [], "p90": [],
        "minimum": [], "maximum": [], "control": [], "valid_members_per_hour": [],
    }

    for i in range(len(times)):
        values = [
            arr[i] for arr in arrays.values()
            if i < len(arr) and math.isfinite(arr[i])
        ]
        control_value = (
            control[i] if i < len(control) and math.isfinite(control[i]) else None
        )
        if control_value is not None:
            values.append(control_value)

        result["valid_members_per_hour"].append(len(values))
        result["mean"].append(mean(values) if values else None)
        result["median"].append(median(values) if values else None)
        result["p10"].append(percentile(values, 10))
        result["p25"].append(percentile(values, 25))
        result["p75"].append(percentile(values, 75))
        result["p90"].append(percentile(values, 90))
        result["minimum"].append(min(values) if values else None)
        result["maximum"].append(max(values) if values else None)
        result["control"].append(control_value)

    return result


def inspect_model(short_name: str, model_data: dict, hourly_override: dict | None = None) -> dict:
    if model_data.get("status") != "ok":
        return {"status": "error", "error": model_data.get("error", "Modelo no disponible")}

    hourly = hourly_override if hourly_override is not None else model_data.get("hourly", {})
    times = hourly.get("time", [])
    if not isinstance(times, list) or not times:
        return {"status": "error", "error": "No hay una serie hourly.time válida."}

    variables, checks = {}, []
    for variable in VARIABLES:
        found = identify_series(hourly, variable)
        stats = calculate_statistics(hourly, variable, found["members"], found["control_key"])
        variables[variable] = {**found, "statistics": stats}

        all_series = list(found["members"])
        if found["control_key"]:
            all_series.append(found["control_key"])
        lengths_ok = all(
            isinstance(hourly.get(key), list) and len(hourly[key]) == len(times)
            for key in all_series
        )
        total = len(found["members"]) + int(found["control_key"] is not None)
        checks.append({
            "variable": variable,
            "perturbed_member_series": len(found["members"]),
            "control_found": found["control_key"] is not None,
            "control_key": found["control_key"],
            "control_time_length": (
                len(hourly[found["control_key"]])
                if found["control_key"] and isinstance(hourly.get(found["control_key"]), list)
                else None
            ),
            "ensemble_total_including_control": total,
            "expected_members": model_data.get("expected_members", MODELS[short_name]["expected_members"]),
            "member_count_matches_expected": total == model_data.get(
                "expected_members", MODELS[short_name]["expected_members"]
            ),
            "time_length": len(times),
            "all_members_and_control_have_time_length": lengths_ok,
        })

    parsed = []
    for value in times:
        try:
            parsed.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except (TypeError, ValueError, AttributeError):
            parsed.append(None)
    deltas = [
        (b - a).total_seconds() / 3600
        for a, b in zip(parsed, parsed[1:]) if a is not None and b is not None
    ]

    return {
        "status": "ok",
        "model": model_data.get("model", MODELS[short_name]["name"]),
        "api_id": model_data.get("api_id", MODELS[short_name]["api_id"]),
        "metadata": model_data.get("metadata", {}),
        "time": times,
        "time_steps": len(times),
        "time_step_hours_observed": sorted(set(deltas)),
        "variables": variables,
        "checks": checks,
    }


def request_model(short_name: str, config: dict) -> dict:
    params = {
        "latitude": LOCATION["latitude"], "longitude": LOCATION["longitude"],
        "elevation": LOCATION["elevation"], "timezone": LOCATION["timezone"],
        "forecast_hours": FORECAST_HOURS, "hourly": ",".join(VARIABLES),
        "models": config["api_id"], "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm",
        "cell_selection": "land",
    }
    last_error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"):
                raise RuntimeError(payload.get("reason", "Error de API"))
            hourly = payload.get("hourly")
            if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list) or not hourly["time"]:
                raise ValueError("Respuesta sin hourly.time válida.")
            return {
                "status": "ok", "model": config["name"], "api_id": config["api_id"],
                "expected_members": config["expected_members"],
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "request_url": response.url,
                "metadata": {
                    k: payload.get(k) for k in (
                        "latitude", "longitude", "elevation", "timezone",
                        "timezone_abbreviation", "utc_offset_seconds", "generationtime_ms"
                    )
                },
                "hourly": hourly,
            }
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            print(f"[{short_name.upper()}] intento {attempt}/3: {last_error}", flush=True)
            if attempt < 3:
                time.sleep(attempt * 5)
    return {"status": "error", "model": config["name"], "api_id": config["api_id"],
            "expected_members": config["expected_members"], "error": last_error}


def write_markdown(results: dict) -> None:
    lines = [
        "# Prueba de ensembles · Meteo Radar Sanse", "",
        f"- Generado: {results['generated_at']}",
        f"- Punto: {LOCATION['name']} ({LOCATION['latitude']}, {LOCATION['longitude']})",
        f"- Altitud solicitada: {LOCATION['elevation']} m",
        f"- Horizonte solicitado: {FORECAST_HOURS} horas",
        "- Variables: temperatura, precipitación y viento a 10 m", "",
        "## Resultado por modelo", "",
    ]
    for name, model in results["models"].items():
        lines.append(f"### {name.upper()} — {model.get('model', MODELS[name]['name'])}")
        if model.get("status") != "ok":
            lines += [f"- **ERROR:** {model.get('error')}", ""]
            continue
        lines += [
            f"- Identificador API: `{model['api_id']}`",
            f"- Horas recibidas: {model['time_steps']}",
            f"- Intervalos temporales observados (h): `{model['time_step_hours_observed']}`", "",
            "| Variable | Perturbados | Total con control | Esperados | Control | Longitud completa |",
            "|---|---:|---:|---:|---|---|",
        ]
        for c in model["checks"]:
            lines.append(
                f"| {c['variable']} | {c['perturbed_member_series']} | "
                f"{c['ensemble_total_including_control']} | {c['expected_members']} | "
                f"{'Sí' if c['control_found'] else 'No'} | "
                f"{'Sí' if c['all_members_and_control_have_time_length'] else 'No'} |"
            )
        lines.append("")
        for variable, data in model["variables"].items():
            stats = data["statistics"]
            counts = stats["valid_members_per_hour"]
            low, high = (min(counts), max(counts)) if counts else (0, 0)
            lines.append(
                f"- `{variable}`: {stats['members_count']} miembros totales "
                f"({stats['perturbed_members_count']} perturbados + "
                f"{'1 control' if stats['control_included'] else 'sin control'}); "
                f"miembros válidos por hora: {low}–{high}."
            )
        lines.append("")
    lines += [
        "## Interpretación y límites", "",
        "- Los percentiles se calculan con las series individuales, incluyendo el control cuando está disponible.",
        "- La media y la mediana son cálculos de esta prueba; no son el pronóstico determinista.",
        "- En esta respuesta de Open-Meteo, la clave de variable sin sufijo (p. ej. `temperature_2m`) se interpreta como control.",
        "- El paso horario recibido no debe confundirse con la resolución nativa del modelo.",
        "- Esta prueba no modifica `data/radar.json` ni el motor publicado de Radar.", "",
    ]
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")


def load_previous(path: Path) -> tuple[dict, dict]:
    previous = json.loads(path.read_text(encoding="utf-8"))
    raw = previous.get("raw_hourly", {})
    inspected = {}
    for name, config in MODELS.items():
        hourly = raw.get(name)
        if isinstance(hourly, dict):
            old_model = previous.get("models", {}).get(name, {})
            inspected[name] = inspect_model(name, {
                "status": "ok", "model": config["name"], "api_id": config["api_id"],
                "expected_members": config["expected_members"],
                "metadata": old_model.get("metadata", {}),
            }, hourly_override=hourly)
        else:
            inspected[name] = {"status": "error", "error": "No hay raw_hourly para este modelo."}
    return previous, inspected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-json", type=Path, help="Reprocesa el raw_hourly de un JSON previo sin llamar a la API.")
    args = parser.parse_args()

    raw_models = {}
    if args.input_json:
        previous, inspected_models = load_previous(args.input_json)
        raw_hourly = previous.get("raw_hourly", {})
        for name, config in MODELS.items():
            if name in raw_hourly:
                raw_models[name] = {
                    "status": "ok", "model": config["name"], "api_id": config["api_id"],
                    "expected_members": config["expected_members"], "hourly": raw_hourly[name],
                    "metadata": previous.get("models", {}).get(name, {}).get("metadata", {}),
                }
    else:
        inspected_models = {}
        for name, config in MODELS.items():
            print(f"Consultando {config['name']} ({config['api_id']})...", flush=True)
            raw_models[name] = request_model(name, config)
            inspected_models[name] = inspect_model(name, raw_models[name])
            if inspected_models[name].get("status") == "ok":
                print(f"OK: {inspected_models[name]['time_steps']} horas recibidas.", flush=True)
            else:
                print(f"ERROR: {inspected_models[name].get('error')}", flush=True)

    results = {
        "project": "Meteo Radar Sanse · Ensemble Fase 1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "location": LOCATION,
        "forecast_hours_requested": FORECAST_HOURS,
        "variables_requested": VARIABLES,
        "models": inspected_models,
        "raw_hourly": {
            name: data["hourly"] for name, data in raw_models.items()
            if data.get("status") == "ok"
        },
    }
    OUTPUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    write_markdown(results)

    ok = sum(m.get("status") == "ok" for m in inspected_models.values())
    print(f"Modelos procesados: {ok}/{len(MODELS)}")
    for name, model in inspected_models.items():
        if model.get("status") == "ok":
            for check in model["checks"]:
                print(
                    f"{name.upper()} {check['variable']}: "
                    f"{check['perturbed_member_series']} perturbados + "
                    f"{'control' if check['control_found'] else 'SIN CONTROL'} = "
                    f"{check['ensemble_total_including_control']}; "
                    f"{check['time_length']} horas; "
                    f"longitudes correctas={check['all_members_and_control_have_time_length']}"
                )
    print(f"Generados: {OUTPUT_JSON} y {OUTPUT_MD}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
