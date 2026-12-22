#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inspecciona el WFS oficial de Unidades Administrativas de la Comunidad de Madrid."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

BASE = "https://idem.comunidad.madrid/geoidem/UnidadesAdministrativas/wfs"
VERSION = "1.1.0"
OUT = Path("data/wfs_cam_inspeccion")
OUT.mkdir(parents=True, exist_ok=True)
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MeteoRadar-MAPAS-METEO-CAM/1.0 (validacion cartografica)"})


def request_wfs(params):
    response = SESSION.get(BASE, params=params, timeout=(15, 120))
    response.raise_for_status()
    if not response.content:
        raise RuntimeError("Respuesta WFS vacía")
    if b"ExceptionReport" in response.content or b"ServiceException" in response.content:
        raise RuntimeError(response.text[:2000])
    return response.content


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def main():
    capabilities = request_wfs({
        "service": "WFS",
        "version": VERSION,
        "request": "GetCapabilities",
    })
    (OUT / "GetCapabilities.xml").write_bytes(capabilities)
    root = ET.fromstring(capabilities)

    feature_types = []
    for element in root.iter():
        if local_name(element.tag) != "FeatureType":
            continue
        values = {local_name(child.tag): child.text for child in element}
        if values.get("Name"):
            feature_types.append({
                "name": values["Name"],
                "title": values.get("Title"),
                "default_crs": values.get("DefaultSRS") or values.get("DefaultCRS"),
            })

    schemas = {}
    for feature in feature_types:
        schema = request_wfs({
            "service": "WFS",
            "version": VERSION,
            "request": "DescribeFeatureType",
            "typeName": feature["name"],
        })
        safe_name = feature["name"].replace(":", "_").replace("/", "_")
        (OUT / f"{safe_name}.xsd").write_bytes(schema)
        schema_root = ET.fromstring(schema)
        fields = []
        for element in schema_root.iter():
            if local_name(element.tag) == "element" and element.attrib.get("name"):
                fields.append({
                    "name": element.attrib["name"],
                    "type": element.attrib.get("type"),
                })
        schemas[feature["name"]] = fields

    report = {
        "service": BASE,
        "version": VERSION,
        "feature_types": feature_types,
        "schemas": schemas,
        "feature_type_count": len(feature_types),
        "license": "CC BY 4.0 Comunidad de Madrid",
    }
    (OUT / "wfs_cam_inspeccion.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not feature_types:
        raise RuntimeError("El WFS no devolvió capas FeatureType")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
