#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validación aislada de DWD ICON-EU EPS en Sanse y Valdemoro.
No modifica el Radar publicado. Este producto no tiene miembro de control independiente.
"""
import json, math, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
import requests

API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
MODEL_ID, MODEL_NAME, EXPECTED_MEMBERS = "icon_eu_eps", "DWD ICON-EU EPS", 40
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
    a = sorted(x for x in values if x is not None)
    if not a:
        return None
    pos = (len(a) - 1) * p / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return a[lo] if lo == hi else a[lo] + (a[hi] - a[lo]) * (pos - lo)

def request_point(key, loc):
    params = {
        "latitude": loc["latitude"], "longitude": loc["longitude"],
        "elevation": loc["elevation"], "timezone": "Europe/Madrid",
        "forecast_hours": FORECAST_HOURS, "hourly": ",".join(VARIABLES),
        "models": MODEL_ID, "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm",
        "cell_selection": "land",
    }
    error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"):
                raise RuntimeError(payload.get("reason", "Error de API"))
            hourly = payload.get("hourly")
            if not isinstance(hourly, dict) or not hourly.get("time"):
                raise RuntimeError("Sin hourly.time; posible falta de cobertura")
            times, variables, checks = hourly["time"], {}, []
            for variable in VARIABLES:
                pattern = re.compile(rf"^{re.escape(variable)}_member\d+$")
                keys = sorted(k for k in hourly if pattern.fullmatch(k))
                arrays = [hourly[k] for k in keys]
                lengths_ok = bool(keys) and all(isinstance(a, list) and len(a) == len(times) for a in arrays)
                stats = {name: [] for name in ("mean", "p10", "p25", "p50", "p75", "p90", "minimum", "maximum")}
                counts = []
                for i in range(len(times)):
                    vals = [number(a[i]) for a in arrays if i < len(a)]
                    vals = [v for v in vals if v is not None]
                    counts.append(len(vals))
                    stats["mean"].append(mean(vals) if vals else None)
                    for q in (10, 25, 50, 75, 90):
                        stats[f"p{q}"].append(percentile(vals, q))
                    stats["minimum"].append(min(vals) if vals else None)
                    stats["maximum"].append(max(vals) if vals else None)
                variables[variable] = {
                    "unit": UNITS[variable], "member_keys": keys,
                    "members_count": len(keys), "control_available": False,
                    "statistics": stats, "valid_members_per_hour": counts,
                }
                checks.append({
                    "variable": variable, "members_found": len(keys),
                    "expected_members": EXPECTED_MEMBERS,
                    "member_count_matches_expected": len(keys) == EXPECTED_MEMBERS,
                    "time_length": len(times), "all_members_have_time_length": lengths_ok,
                    "valid_members_min": min(counts) if counts else 0,
                    "valid_members_max": max(counts) if counts else 0,
                })
            return {
                "status": "ok", "model": MODEL_NAME, "api_id": MODEL_ID,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "request_url": response.url,
                "metadata": {k: payload.get(k) for k in (
                    "latitude", "longitude", "elevation", "timezone",
                    "timezone_abbreviation", "utc_offset_seconds", "generationtime_ms"
                )},
                "time": times, "time_steps": len(times), "variables": variables,
                "checks": checks, "raw_hourly": hourly,
                "control_note": "DWD ICON-EU EPS no aporta control independiente; las estadísticas usan solo miembros perturbados.",
            }
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"[{key.upper()}] intento {attempt}/3: {error}", flush=True)
            if attempt < 3:
                time.sleep(attempt * 5)
    return {"status": "error", "model": MODEL_NAME, "api_id": MODEL_ID, "error": error}

def main():
    result = {
        "project": "Meteo Radar · Validación DWD ICON-EU EPS",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": {"name": MODEL_NAME, "api_id": MODEL_ID, "expected_perturbed_members": EXPECTED_MEMBERS},
        "forecast_hours_requested": FORECAST_HOURS, "variables_requested": VARIABLES,
        "locations": {},
    }
    for key, loc in LOCATIONS.items():
        print(f"Consultando {MODEL_NAME}: {loc['name']}", flush=True)
        item = request_point(key, loc)
        item["location"] = loc
        result["locations"][key] = item
        if item["status"] == "ok":
            print(f"OK {key}: {item['time_steps']} horas; rejilla {item['metadata'].get('latitude')}, {item['metadata'].get('longitude')}", flush=True)
            for check in item["checks"]:
                print(f"  {check['variable']}: {check['members_found']} miembros; longitudes={check['all_members_have_time_length']}; válidos/hora={check['valid_members_min']}-{check['valid_members_max']}", flush=True)
        else:
            print(f"ERROR {key}: {item.get('error')}", flush=True)

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    lines = [
        "# Validación DWD ICON-EU EPS · Sanse y Valdemoro", "",
        f"- Generado: {result['generated_at']}",
        f"- Modelo/API: {MODEL_NAME} / {MODEL_ID}",
        f"- Miembros esperados: {EXPECTED_MEMBERS} perturbados",
        f"- Horizonte solicitado: {FORECAST_HOURS} horas",
        "- Variables: temperatura, precipitación y viento a 10 m", "",
        "> No existe miembro de control independiente en este producto. No se fabrica ni se sustituye por la media.", "",
    ]
    for key, item in result["locations"].items():
        lines += [f"## {item['location']['name']}", ""]
        if item["status"] != "ok":
            lines += [f"- ERROR: {item.get('error')}", ""]
            continue
        meta = item["metadata"]
        lines += [
            f"- Punto solicitado: {item['location']['latitude']}, {item['location']['longitude']} ({item['location']['elevation']} m)",
            f"- Rejilla devuelta: {meta.get('latitude')}, {meta.get('longitude')}; elevación: {meta.get('elevation')}",
            f"- Horas recibidas: {item['time_steps']}", "",
            "| Variable | Miembros | Esperados | Longitudes | Válidos/hora |",
            "|---|---:|---:|---|---:|",
        ]
        for c in item["checks"]:
            lines.append(f"| {c['variable']} | {c['members_found']} | {c['expected_members']} | {'OK' if c['all_members_have_time_length'] else 'ERROR'} | {c['valid_members_min']}–{c['valid_members_max']} |")
        lines.append("")
    lines += [
        "## Criterios",
        "- 40 miembros perturbados por variable.",
        "- Series con longitud temporal completa.",
        "- Tres variables disponibles en ambos puntos.",
        "- Coordenadas solicitadas y de rejilla documentadas por separado.",
        "- Sin cambios en el Radar publicado ni en data/radar.json.",
        "",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    successes = sum(x.get("status") == "ok" for x in result["locations"].values())
    print(f"Ubicaciones correctas: {successes}/2; generados {OUT_JSON} y {OUT_MD}")
    return 0 if successes == 2 else 1

if __name__ == "__main__":
    sys.exit(main())
