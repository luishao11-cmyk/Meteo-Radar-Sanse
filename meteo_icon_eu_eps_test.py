#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación aislada de DWD ICON-EU EPS en Sanse y Valdemoro.

ICON-EU EPS entrega 40 series: la variable base (control) y 39 miembros
perturbados (_member01 ... _member39). Las estadísticas incluyen las 40
series, y la ausencia de valores en horas concretas se informa sin ocultarla.
No modifica el Radar publicado.
"""
import argparse
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import requests

API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
MODEL_ID, MODEL_NAME = "icon_eu_eps", "DWD ICON-EU EPS"
EXPECTED_TOTAL_MEMBERS, EXPECTED_PERTURBED_MEMBERS = 40, 39
FORECAST_HOURS = 120
VARIABLES = ["temperature_2m", "precipitation", "wind_speed_10m"]
UNITS = {"temperature_2m": "°C", "precipitation": "mm", "wind_speed_10m": "km/h"}
LOCATIONS = {
    "sanse": {"name": "San Sebastián de los Reyes", "latitude": 40.5479, "longitude": -3.6262, "elevation": 670},
    "valdemoro": {"name": "Valdemoro", "latitude": 40.1908, "longitude": -3.6789, "elevation": 610},
}
OUT_JSON, OUT_MD = Path("icon_eu_eps_test.json"), Path("icon_eu_eps_test.md")


def number(x):
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


def percentile(values, p):
    ordered = sorted(x for x in values if x is not None)
    if not ordered:
        return None
    pos = (len(ordered) - 1) * p / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return ordered[lo] if lo == hi else ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def analyse_payload(payload, location):
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list) or not hourly["time"]:
        raise RuntimeError("Respuesta sin hourly.time; posible falta de cobertura")

    times = hourly["time"]
    variables, checks = {}, []
    for variable in VARIABLES:
        # En ICON-EU EPS, la clave sin sufijo es el control; los sufijos 01..39
        # son los miembros perturbados. No confundir la clave base con ausencia.
        perturb_pattern = re.compile(rf"^{re.escape(variable)}_member\d+$")
        perturb_keys = sorted(k for k in hourly if perturb_pattern.fullmatch(k))
        control_key = variable if isinstance(hourly.get(variable), list) else None
        member_keys = ([control_key] if control_key else []) + perturb_keys
        arrays = [hourly[k] for k in member_keys]
        lengths_ok = bool(member_keys) and all(isinstance(a, list) and len(a) == len(times) for a in arrays)

        stats = {name: [] for name in ("mean", "p10", "p25", "p50", "p75", "p90", "minimum", "maximum")}
        counts = []
        for i in range(len(times)):
            vals = [number(a[i]) for a in arrays if isinstance(a, list) and i < len(a)]
            vals = [v for v in vals if v is not None]
            counts.append(len(vals))
            stats["mean"].append(mean(vals) if vals else None)
            for q in (10, 25, 50, 75, 90):
                stats[f"p{q}"].append(percentile(vals, q))
            stats["minimum"].append(min(vals) if vals else None)
            stats["maximum"].append(max(vals) if vals else None)

        empty_hours = [times[i] for i, count in enumerate(counts) if count == 0]
        partial_hours = [times[i] for i, count in enumerate(counts) if 0 < count < EXPECTED_TOTAL_MEMBERS]
        variables[variable] = {
            "unit": UNITS[variable],
            "control_key": control_key,
            "control_available": control_key is not None,
            "perturbed_member_keys": perturb_keys,
            "perturbed_members_count": len(perturb_keys),
            "member_keys": member_keys,
            "members_count": len(member_keys),
            "statistics_include_control": control_key is not None,
            "statistics": stats,
            "valid_members_per_hour": counts,
            "hours_with_all_members": sum(c == EXPECTED_TOTAL_MEMBERS for c in counts),
            "hours_with_some_missing_members": len(partial_hours),
            "hours_with_no_values": len(empty_hours),
            "empty_hours": empty_hours,
        }
        checks.append({
            "variable": variable,
            "control_found": control_key is not None,
            "perturbed_members_found": len(perturb_keys),
            "total_members_found": len(member_keys),
            "expected_perturbed_members": EXPECTED_PERTURBED_MEMBERS,
            "expected_total_members": EXPECTED_TOTAL_MEMBERS,
            "member_count_matches_expected": len(member_keys) == EXPECTED_TOTAL_MEMBERS and len(perturb_keys) == EXPECTED_PERTURBED_MEMBERS,
            "time_length": len(times),
            "all_members_have_time_length": lengths_ok,
            "valid_members_min": min(counts) if counts else 0,
            "valid_members_max": max(counts) if counts else 0,
            "hours_with_all_members": sum(c == EXPECTED_TOTAL_MEMBERS for c in counts),
            "hours_with_no_values": len(empty_hours),
            "empty_hours": empty_hours,
        })

    meta = {k: payload.get(k) for k in (
        "latitude", "longitude", "elevation", "timezone", "timezone_abbreviation",
        "utc_offset_seconds", "generationtime_ms"
    )}
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "api_id": MODEL_ID,
        "location": location,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "request_url": payload.get("_request_url"),
        "metadata": meta,
        "time": times,
        "time_steps": len(times),
        "variables": variables,
        "checks": checks,
        "raw_hourly": hourly,
        "member_definition": "40 series total: 1 control in the base variable key + 39 perturbed members (_member01.._member39).",
        "statistics_note": "All statistics include the control and the available perturbed members at each hour. Missing values are not imputed.",
    }


def request_point(key, loc):
    params = {
        "latitude": loc["latitude"], "longitude": loc["longitude"],
        "elevation": loc["elevation"], "timezone": "Europe/Madrid",
        "forecast_hours": FORECAST_HOURS, "hourly": ",".join(VARIABLES),
        "models": MODEL_ID, "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm", "cell_selection": "land",
    }
    error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"):
                raise RuntimeError(payload.get("reason", "Error de API"))
            payload["_request_url"] = response.url
            return analyse_payload(payload, loc)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"[{key.upper()}] intento {attempt}/3: {error}", flush=True)
            if attempt < 3:
                time.sleep(attempt * 5)
    return {"status": "error", "model": MODEL_NAME, "api_id": MODEL_ID, "location": loc, "error": error}


def load_offline(path):
    source = json.loads(Path(path).read_text(encoding="utf-8"))
    # El artefacto de prueba guarda la respuesta de cada punto dentro de raw_hourly.
    result = {
        "project": "Meteo Radar · Validación DWD ICON-EU EPS",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": {"name": MODEL_NAME, "api_id": MODEL_ID,
                  "expected_total_members": EXPECTED_TOTAL_MEMBERS,
                  "expected_perturbed_members": EXPECTED_PERTURBED_MEMBERS},
        "forecast_hours_requested": FORECAST_HOURS,
        "variables_requested": VARIABLES,
        "locations": {},
        "offline_source": str(path),
    }
    for key, old in source.get("locations", {}).items():
        if old.get("status") != "ok":
            result["locations"][key] = old
            continue
        payload = dict(old.get("metadata", {}))
        payload["hourly"] = old.get("raw_hourly", {})
        payload["_request_url"] = old.get("request_url")
        loc = old.get("location", LOCATIONS.get(key, {}))
        result["locations"][key] = analyse_payload(payload, loc)
    return result


def write_markdown(result):
    lines = [
        "# Validación DWD ICON-EU EPS · Sanse y Valdemoro", "",
        f"- Generado: {result['generated_at']}",
        f"- Modelo/API: {MODEL_NAME} / {MODEL_ID}",
        f"- Miembros por variable: {EXPECTED_TOTAL_MEMBERS} series totales = 1 control + {EXPECTED_PERTURBED_MEMBERS} perturbados",
        f"- Horizonte solicitado: {FORECAST_HOURS} horas", "- Variables: temperatura, precipitación y viento a 10 m", "",
        "> La clave de variable sin sufijo es el control. Las estadísticas incluyen el control y los miembros perturbados disponibles. No se rellenan horas sin datos.", "",
    ]
    for key, item in result["locations"].items():
        loc = item.get("location", LOCATIONS.get(key, {}))
        lines += [f"## {loc.get('name', key)}", ""]
        if item.get("status") != "ok":
            lines += [f"- ERROR: {item.get('error', 'sin detalle')}", ""]
            continue
        meta = item["metadata"]
        lines += [
            f"- Punto solicitado: {loc.get('latitude')}, {loc.get('longitude')} ({loc.get('elevation')} m)",
            f"- Rejilla devuelta: {meta.get('latitude')}, {meta.get('longitude')}; elevación: {meta.get('elevation')} m",
            f"- Horas de eje temporal: {item['time_steps']}", "",
            "| Variable | Perturbados | Control | Total | Horas con 40/40 | Horas vacías |",
            "|---|---:|---|---:|---:|---:|",
        ]
        for c in item["checks"]:
            lines.append(f"| {c['variable']} | {c['perturbed_members_found']} | {'Sí' if c['control_found'] else 'No'} | {c['total_members_found']} | {c['hours_with_all_members']} | {c['hours_with_no_values']} |")
        lines += ["", "| Variable | Horas con los 40 miembros disponibles | Horas sin ningún valor |", "|---|---:|---:|"]
        for c in item["checks"]:
            lines.append(f"| {c['variable']} | {c['hours_with_all_members']}/{item['time_steps']} | {c['hours_with_no_values']} |")
        lines.append("")
        for c in item["checks"]:
            if c["empty_hours"]:
                lines.append(f"- **{c['variable']}**, horas sin datos: {', '.join(c['empty_hours'])}.")
        lines.append("")
    lines += [
        "## Interpretación y criterios", "",
        "- La validación estructural exige 40 series (1 control + 39 perturbados) y longitud temporal completa.",
        "- La cobertura efectiva se informa por separado: puede haber horas en el eje temporal sin ningún valor de miembro.",
        "- Las estadísticas se calculan con todas las series disponibles, incluido el control; no se imputan valores.",
        "- Las coordenadas de la rejilla se documentan aparte de las coordenadas solicitadas.",
        "- Esta prueba no modifica el Radar publicado ni sus datos.", "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-json", help="Reprocesa offline un JSON anterior, sin consultar la API")
    args = parser.parse_args()

    if args.input_json:
        result = load_offline(args.input_json)
    else:
        result = {
            "project": "Meteo Radar · Validación DWD ICON-EU EPS",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": {"name": MODEL_NAME, "api_id": MODEL_ID,
                      "expected_total_members": EXPECTED_TOTAL_MEMBERS,
                      "expected_perturbed_members": EXPECTED_PERTURBED_MEMBERS},
            "forecast_hours_requested": FORECAST_HOURS,
            "variables_requested": VARIABLES,
            "locations": {},
        }
        for key, loc in LOCATIONS.items():
            print(f"Consultando {MODEL_NAME}: {loc['name']}", flush=True)
            result["locations"][key] = request_point(key, loc)

    for key, item in result["locations"].items():
        loc = item.get("location", LOCATIONS.get(key, {}))
        if item.get("status") != "ok":
            print(f"ERROR {key}: {item.get('error')}", flush=True)
            continue
        print(f"OK {key}: {item['time_steps']} horas; rejilla {item['metadata'].get('latitude')}, {item['metadata'].get('longitude')}", flush=True)
        for c in item["checks"]:
            print(f"  {c['variable']}: {c['perturbed_members_found']} perturbados + control={c['control_found']}; total={c['total_members_found']}; cobertura={c['valid_members_min']}-{c['valid_members_max']}/h; horas vacías={c['hours_with_no_values']}", flush=True)

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    OUT_MD.write_text(write_markdown(result), encoding="utf-8")
    successful = [x for x in result["locations"].values() if x.get("status") == "ok"]
    structural_ok = len(successful) == 2 and all(
        len(x.get("time", [])) == FORECAST_HOURS and
        all(c["member_count_matches_expected"] and c["all_members_have_time_length"] for c in x.get("checks", []))
        for x in successful
    )
    print(f"Ubicaciones correctas: {len(successful)}/2; validación estructural={'OK' if structural_ok else 'INCOMPLETA'}")
    print("La cobertura de horas vacías queda documentada y no se oculta.")
    return 0 if structural_ok else 1


if __name__ == "__main__":
    sys.exit(main())
