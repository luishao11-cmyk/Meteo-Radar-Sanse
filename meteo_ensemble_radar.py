
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Genera data/ensemble.json para la sección Ensemble de Meteo Radar Sanse.
Consulta ECMWF IFS ENS, NOAA GEFS y DWD ICON-EU EPS. No modifica radar.json.
"""
from __future__ import annotations
import json, math, os, re, time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
import requests

API_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
OUTPUT = Path("data/ensemble.json")
FORECAST_HOURS = 120
VARIABLES = ["temperature_2m", "precipitation", "wind_speed_10m"]
UNITS = {"temperature_2m": "°C", "precipitation": "mm", "wind_speed_10m": "km/h"}
LOCATION = {"name": "San Sebastián de los Reyes", "latitude": 40.5479, "longitude": -3.6262, "elevation": 670, "timezone": "Europe/Madrid"}
MODELS = {
    "ecmwf": {"name": "ECMWF IFS Ensemble", "api_id": "ecmwf_ifs025_ensemble", "total": 51, "perturbed": 50},
    "gefs": {"name": "NOAA GEFS", "api_id": "ncep_gefs025", "total": 31, "perturbed": 30},
    "icon": {"name": "DWD ICON-EU EPS", "api_id": "dwd_icon_eu_eps", "total": 40, "perturbed": 39},
}

def finite(value):
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None

def percentile(values, p):
    clean = sorted(v for v in values if v is not None)
    if not clean: return None
    pos = (len(clean) - 1) * p / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return clean[lo] if lo == hi else clean[lo] + (clean[hi] - clean[lo]) * (pos - lo)

def request_model(key, config):
    params = {
        "latitude": LOCATION["latitude"], "longitude": LOCATION["longitude"],
        "elevation": LOCATION["elevation"], "timezone": LOCATION["timezone"],
        "forecast_hours": FORECAST_HOURS, "hourly": ",".join(VARIABLES),
        "models": config["api_id"], "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm", "cell_selection": "land",
    }
    last_error = None
    for attempt in range(1, 4):
        try:
            response = requests.get(API_URL, params=params, timeout=(15, 90))
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"): raise RuntimeError(payload.get("reason", "Error de Open-Meteo"))
            hourly = payload.get("hourly")
            times = hourly.get("time") if isinstance(hourly, dict) else None
            if not isinstance(times, list) or not times: raise ValueError("La API no devolvió hourly.time.")
            variables = {}
            for variable in VARIABLES:
                pattern = re.compile(rf"^{re.escape(variable)}_member\d+$")
                perturbed = sorted(k for k in hourly if pattern.fullmatch(k) and not k.endswith("_member00"))
                if isinstance(hourly.get(f"{variable}_control"), list): control_key = f"{variable}_control"
                elif isinstance(hourly.get(f"{variable}_member00"), list): control_key = f"{variable}_member00"
                elif isinstance(hourly.get(variable), list): control_key = variable
                else: control_key = None
                keys = ([control_key] if control_key else []) + perturbed
                if len(keys) != config["total"]:
                    raise ValueError(f"{variable}: {len(perturbed)} perturbados + {'control' if control_key else 'sin control'}; esperadas {config['total']} series.")
                series = []
                for series_key in keys:
                    raw = hourly.get(series_key)
                    if not isinstance(raw, list) or len(raw) != len(times): raise ValueError(f"{series_key}: longitud distinta del eje temporal.")
                    series.append({"key": series_key, "label": "Control" if series_key == control_key else series_key.rsplit("_member", 1)[-1], "control": series_key == control_key, "values": [finite(v) for v in raw]})
                stats = {name: [] for name in ("mean", "p10", "p25", "p50", "p75", "p90")}
                for i in range(len(times)):
                    vals = [s["values"][i] for s in series if s["values"][i] is not None]
                    stats["mean"].append(mean(vals) if vals else None)
                    for q in (10, 25, 50, 75, 90): stats[f"p{q}"].append(percentile(vals, q))
                counts = [sum(s["values"][i] is not None for s in series) for i in range(len(times))]
                variables[variable] = {"unit": UNITS[variable], "control_available": control_key is not None, "perturbed_members": len(perturbed), "members_total": len(series), "series": series, "statistics": stats, "valid_members_per_hour": counts, "hours_with_all_members": sum(n == config["total"] for n in counts), "hours_with_no_values": sum(n == 0 for n in counts)}
            return {"status": "ok", "name": config["name"], "api_id": config["api_id"], "retrieved_at": datetime.now(timezone.utc).isoformat(), "metadata": {k: payload.get(k) for k in ("latitude", "longitude", "elevation", "timezone", "utc_offset_seconds")}, "expected_total_members": config["total"], "expected_perturbed_members": config["perturbed"], "time": times, "time_steps": len(times), "variables": variables}
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            print(f"[{key.upper()}] intento {attempt}/3: {last_error}", flush=True)
            if attempt < 3: time.sleep(attempt * 5)
    return {"status": "error", "name": config["name"], "api_id": config["api_id"], "error": last_error}

def main():
    previous = {}
    if OUTPUT.exists():
        try: previous = json.loads(OUTPUT.read_text(encoding="utf-8")).get("models", {})
        except (OSError, json.JSONDecodeError): pass
    result = {"project": "Meteo Radar Sanse · Ensemble", "generated_at": datetime.now(timezone.utc).isoformat(), "location": LOCATION, "forecast_hours_requested": FORECAST_HOURS, "variables_requested": VARIABLES, "models": {}}
    for key, config in MODELS.items():
        print(f"Consultando {config['name']} ({config['api_id']})...", flush=True)
        model = request_model(key, config)
        if model["status"] == "error" and previous.get(key, {}).get("status") in ("ok", "stale"):
            old = previous[key]
            model = {**old, "status": "stale", "error": model.get("error"), "last_successful_at": old.get("retrieved_at") or old.get("last_successful_at")}
            print(f"[{key.upper()}] se conserva el último conjunto válido.", flush=True)
        result["models"][key] = model
        if model["status"] in ("ok", "stale"):
            print(f"[{key.upper()}] {model['time_steps']} horas · {model['expected_total_members']} series por variable · {model['status']}", flush=True)
    usable = [m for m in result["models"].values() if m.get("status") in ("ok", "stale")]
    if not usable: raise RuntimeError("Ningún ensemble está disponible; no se modifica el archivo anterior.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary = OUTPUT.with_suffix(".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, OUTPUT)
    finally:
        if temporary.exists(): temporary.unlink()
    print(f"Archivo actualizado: {OUTPUT}\nModelos utilizables: {len(usable)}/3")

if __name__ == "__main__": main()
