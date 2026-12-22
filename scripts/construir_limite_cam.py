#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Construye el contorno continuo CAM a partir de polígonos oficiales IDEM."""
import json
from pathlib import Path

from shapely import make_valid, union_all
from shapely.geometry import shape, mapping, Polygon, MultiPolygon
from shapely.validation import explain_validity

SOURCE = Path("data/wfs_cam_geometrias/IDEM_CM_UNID_ADMIN.geojson")
OUT = Path("data/wfs_cam_geometrias")
OUT.mkdir(parents=True, exist_ok=True)
OUTPUT_GEOJSON = Path("data/mapas_cam_limite_oficial.geojson")
OUTPUT_REPORT = Path("data/mapas_cam_limite_oficial_informe.json")
LA_CEPEDA_NAME = "Santa María de la Alameda - La Cepeda"


def polygon_parts(geometry):
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    if hasattr(geometry, "geoms"):
        result = []
        for part in geometry.geoms:
            result.extend(polygon_parts(part))
        return result
    return []


def main():
    if not SOURCE.exists():
        raise FileNotFoundError(f"No existe la descarga WFS: {SOURCE}")
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    features = source.get("features") or []
    if len(features) != 194:
        raise RuntimeError(f"Se esperaban 194 entidades administrativas; recibidas: {len(features)}")

    geometries = []
    repaired = []
    la_cepeda_geometry = None
    for feature in features:
        props = feature.get("properties") or {}
        geom_data = feature.get("geometry")
        if not geom_data:
            raise RuntimeError(f"Entidad sin geometría: {feature.get('id')}")
        geom = shape(geom_data)
        if not geom.is_valid:
            repaired.append({
                "id": feature.get("id"),
                "name": props.get("DS_NOMBRE"),
                "description": props.get("DS_DESCRIPCION"),
                "reason": explain_validity(geom),
            })
            geom = make_valid(geom)
        parts = polygon_parts(geom)
        if not parts:
            raise RuntimeError(f"La reparación no produjo polígonos: {feature.get('id')}")
        geometries.extend(parts)
        if props.get("DS_ENCLAVE") == LA_CEPEDA_NAME:
            la_cepeda_geometry = geom

    if la_cepeda_geometry is None:
        raise RuntimeError("No se encontró el enclave oficial La Cepeda; no se filtrará ninguna geometría.")

    dissolved = union_all(geometries)
    components = polygon_parts(dissolved)
    if len(components) != 2:
        raise RuntimeError(
            f"Se esperaban dos componentes (territorio continuo y enclave La Cepeda); "
            f"se encontraron {len(components)}. No se generará un límite ambiguo."
        )

    cepeda_matches = [
        component for component in components
        if component.intersection(la_cepeda_geometry).area / la_cepeda_geometry.area > 0.99
    ]
    if len(cepeda_matches) != 1:
        raise RuntimeError("No se pudo identificar inequívocamente La Cepeda como componente separado.")
    cepeda_component = cepeda_matches[0]
    region_components = [component for component in components if component is not cepeda_component]
    if len(region_components) != 1:
        raise RuntimeError("No se pudo aislar el territorio continuo de la Comunidad de Madrid.")

    region = region_components[0]
    if not region.is_valid or region.geom_type != "Polygon":
        raise RuntimeError(f"El contorno final no es un Polygon válido: {region.geom_type}, {explain_validity(region)}")
    if len(repaired) != 29:
        raise RuntimeError(f"El número de geometrías reparadas cambió: {len(repaired)}; revisar antes de aceptar.")

    feature = {
        "type": "Feature",
        "properties": {
            "name": "Comunidad de Madrid",
            "source": "IDEM Comunidad de Madrid — IDEM_CM_UNID_ADMIN",
            "source_service": "https://idem.comunidad.madrid/geoidem/UnidadesAdministrativas/wfs",
            "wfs_version": "1.1.0",
            "source_crs": "EPSG:4326",
            "license": "CC BY 4.0 Comunidad de Madrid",
            "method": "Disolución de los polígonos administrativos oficiales; reparación topológica make_valid de geometrías inválidas.",
            "source_features": len(features),
            "repaired_invalid_geometries": len(repaired),
            "excluded_external_enclave": LA_CEPEDA_NAME,
        },
        "geometry": mapping(region),
    }
    collection = {"type": "FeatureCollection", "features": [feature]}
    OUTPUT_GEOJSON.write_text(
        json.dumps(collection, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    report = {
        "status": "ok",
        "source_feature_count": len(features),
        "source_description_counts": {
            "termino_municipal": sum((f.get("properties") or {}).get("DS_DESCRIPCION") == "Término Municipal" for f in features),
            "enclave": sum((f.get("properties") or {}).get("DS_DESCRIPCION") == "Enclave" for f in features),
            "jurisdiccion_compartida": sum("Comunidad Jurisdiccional" in str((f.get("properties") or {}).get("DS_DESCRIPCION")) for f in features),
        },
        "repaired_invalid_geometries": repaired,
        "dissolved_components_before_exclusion": [
            {"area_degrees2": component.area, "bounds": list(component.bounds)}
            for component in sorted(components, key=lambda item: item.area, reverse=True)
        ],
        "excluded_component": {
            "name": LA_CEPEDA_NAME,
            "area_degrees2": cepeda_component.area,
            "bounds": list(cepeda_component.bounds),
            "reason": "Enclave separado fuera del territorio continuo de la Comunidad de Madrid.",
        },
        "final_geometry": {
            "type": region.geom_type,
            "valid": region.is_valid,
            "bounds": list(region.bounds),
            "area_degrees2": region.area,
            "perimeter_degrees": region.length,
            "vertices": len(region.exterior.coords),
            "holes": len(region.interiors),
        },
        "output": str(OUTPUT_GEOJSON),
        "license": "CC BY 4.0 Comunidad de Madrid",
    }
    OUTPUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
