#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprueba datos, enlaces y sintaxis JavaScript de MAPAS METEO CAM."""
import json
import re
import subprocess
import tempfile
from pathlib import Path


def check_inline_scripts(path: Path):
    html = path.read_text(encoding="utf-8")
    blocks = re.findall(r"<script\b[^>]*>([\s\S]*?)</script\s*>", html, flags=re.IGNORECASE)
    checked = 0
    for index, source in enumerate(blocks, 1):
        if not source.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as handle:
            handle.write(source)
            temp_path = handle.name
        try:
            subprocess.run(["node", "--check", temp_path], check=True)
        finally:
            Path(temp_path).unlink(missing_ok=True)
        checked += 1
        print(f"OK: {path} · bloque JavaScript {index}")
    return checked


def main():
    total = 0
    for name in ("index.html", "mapas-cam.html"):
        total += check_inline_scripts(Path(name))
    subprocess.run(["node", "--check", "service-worker.js"], check=True)
    print("OK: service-worker.js")

    forecast = json.loads(Path("data/mapas_cam.json").read_text(encoding="utf-8"))
    locations = forecast.get("locations") or {}
    if len(locations) != 9:
        raise RuntimeError(f"Se esperaban 9 localidades; hay {len(locations)}.")
    for location_id, location in locations.items():
        for model, minimum_hours in (("ecmwf", 72), ("gfs", 72), ("arome", 48)):
            block = (location.get("models") or {}).get(model) or {}
            hours = len((block.get("hourly") or {}).get("time") or [])
            if block.get("status") not in ("ok", "stale") or hours < minimum_hours:
                raise RuntimeError(f"{location_id}/{model}: estado={block.get('status')}, horas={hours}; mínimo={minimum_hours}.")
        snow = location.get("arome_snow") or {}
        snow_hours = len((snow.get("hourly") or {}).get("time") or [])
        if snow.get("status") not in ("ok", "stale") or snow_hours < 48:
            raise RuntimeError(f"{location_id}/ARPEGE nieve: estado={snow.get('status')}, horas={snow_hours}.")
    print("OK: 9 localidades · ECMWF/GFS ≥72 h · AROME HD ≥48 h · ARPEGE nieve ≥48 h")

    boundary = json.loads(Path("data/mapas_cam_limite_oficial.geojson").read_text(encoding="utf-8"))
    features = boundary.get("features") or []
    if len(features) != 1 or (features[0].get("geometry") or {}).get("type") != "Polygon":
        raise RuntimeError("El límite oficial no contiene exactamente un polígono.")
    print("OK: GeoJSON oficial · un polígono")

    alerts = json.loads(Path("data/avisos_aemet_cam.json").read_text(encoding="utf-8"))
    if alerts.get("status") not in ("ok", "not_configured", "error"):
        raise RuntimeError("Estado inesperado del fichero de avisos AEMET.")
    print(f"OK: avisos AEMET · estado {alerts.get('status')}")

    index = Path("index.html").read_text(encoding="utf-8")
    if 'href="./mapas-cam.html"' not in index:
        raise RuntimeError("Falta el acceso MAPAS METEO CAM en index.html.")
    print("OK: acceso independiente desde Radar Sanse")
    print(f"Validación completada: {total} bloques JavaScript inline y datos de MAPAS METEO CAM.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
