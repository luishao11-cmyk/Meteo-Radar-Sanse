#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descarga las geometrías administrativas oficiales de la Comunidad de Madrid desde IDEM."""
import json
from pathlib import Path

import requests

BASE = "https://idem.comunidad.madrid/geoidem/UnidadesAdministrativas/wfs"
VERSION = "1.1.0"
OUT = Path("data/wfs_cam_geometrias")
OUT.mkdir(parents=True, exist_ok=True)
LAYERS = {
    "IDEM_CM_UNID_ADMIN": "UnidadesAdministrativas:IDEM_CM_UNID_ADMIN",
    "IDEM_CM_LIMITES_UNID_ADMIN": "UnidadesAdministrativas:IDEM_CM_LIMITES_UNID_ADMIN",
}
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MeteoRadar-MAPAS-METEO-CAM/1.0 (descarga cartografica)"})


def get_geojson(type_name):
    params = {
        "service": "WFS",
        "version": VERSION,
        "request": "GetFeature",
        "typeName": type_name,
        "outputFormat": "application/json",
        "srsName": "EPSG:4326",
        "maxFeatures": 5000,
    }
    response = SESSION.get(BASE, params=params, timeout=(20, 180))
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"El WFS no devolvió GeoJSON para {type_name}: {response.text[:1200]}"
        ) from exc
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise RuntimeError(f"Respuesta GeoJSON inesperada para {type_name}: {str(data)[:1200]}")
    if not isinstance(data.get("features"), list) or not data["features"]:
        raise RuntimeError(f"La capa {type_name} no contiene entidades.")
    return data


def main():
    report = {
        "source": BASE,
        "wfs_version": VERSION,
        "license": "CC BY 4.0 Comunidad de Madrid",
        "requested_crs": "EPSG:4326",
        "layers": {},
    }
    for short_name, type_name in LAYERS.items():
        data = get_geojson(type_name)
        path = OUT / f"{short_name}.geojson"
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        candidates = []
        geometry_types = {}
        for feature in data["features"]:
            props = feature.get("properties") or {}
            geom = feature.get("geometry") or {}
            geom_type = geom.get("type", "SIN_GEOMETRIA")
            geometry_types[geom_type] = geometry_types.get(geom_type, 0) + 1
            searchable = " | ".join(str(v) for v in props.values() if v is not None).lower()
            if "madrid" in searchable or "comunidad" in searchable:
                candidates.append({
                    "id": feature.get("id"),
                    "properties": props,
                    "geometry_type": geom_type,
                    "has_coordinates": bool(geom.get("coordinates")),
                })
        report["layers"][short_name] = {
            "type_name": type_name,
            "feature_count": len(data["features"]),
            "geometry_types": geometry_types,
            "geojson_file": str(path),
            "candidate_features": candidates,
        }
        print(f"{short_name}: {len(data['features'])} entidades; geometrías {geometry_types}; candidatos {len(candidates)}")
    (OUT / "resumen_geometrias_wfs.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["layers"].get("IDEM_CM_UNID_ADMIN", {}).get("feature_count"):
        raise RuntimeError("No se pudo obtener la capa de unidades administrativas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
