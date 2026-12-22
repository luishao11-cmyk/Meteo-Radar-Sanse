#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Obtiene los avisos oficiales CAP de AEMET para la Comunidad de Madrid (área 72)."""
from __future__ import annotations

import io
import json
import os
import tarfile
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://opendata.aemet.es/opendata/api/avisos_cap/ultimoelaborado/area/72"
OUT = Path("data/avisos_aemet_cam.json")
NS = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MeteoRadar-MAPAS-METEO-CAM/1.0"})


def text_of(parent, name):
    node = parent.find(f"cap:{name}", NS) if parent is not None else None
    return (node.text or "").strip() if node is not None else None


def xml_documents(content: bytes):
    if zipfile.is_zipfile(io.BytesIO(content)):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                if name.lower().endswith(".xml"):
                    yield name, archive.read(name)
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:*") as archive:
            for member in archive.getmembers():
                if member.isfile() and member.name.lower().endswith(".xml"):
                    stream = archive.extractfile(member)
                    if stream:
                        yield member.name, stream.read()
        return
    except tarfile.TarError:
        pass
    if content.lstrip().startswith(b"<"):
        yield "respuesta.xml", content
        return
    raise RuntimeError("El recurso temporal de AEMET no contiene XML/CAP, ZIP ni TAR reconocible.")


def parse_cap(name: str, content: bytes):
    root = ET.fromstring(content)
    identifier = text_of(root, "identifier")
    sender = text_of(root, "senderName")
    sent = text_of(root, "sent")
    status = text_of(root, "status")
    message_type = text_of(root, "msgType")
    alerts = []
    for info in root.findall("cap:info", NS):
        language = text_of(info, "language")
        if language and not language.lower().startswith("es"):
            continue
        severity = text_of(info, "severity")
        # CAP Minor representa información sin aviso amarillo/naranja/rojo.
        if severity not in ("Moderate", "Severe", "Extreme"):
            continue
        event = text_of(info, "event")
        headline = text_of(info, "headline")
        description = text_of(info, "description")
        instruction = text_of(info, "instruction")
        effective = text_of(info, "effective")
        onset = text_of(info, "onset")
        expires = text_of(info, "expires")
        for area in info.findall("cap:area", NS):
            area_desc = text_of(area, "areaDesc")
            geocodes = []
            for code in area.findall("cap:geocode", NS):
                geocodes.append({
                    "name": text_of(code, "valueName"),
                    "value": text_of(code, "value"),
                })
            polygons = []
            for polygon in area.findall("cap:polygon", NS):
                points = (polygon.text or "").strip()
                if points:
                    polygons.append(points)
            alerts.append({
                "event": event,
                "headline": headline or (f"{event} · {area_desc}" if event else area_desc),
                "description": description,
                "instruction": instruction,
                "severity": severity,
                "urgency": text_of(info, "urgency"),
                "certainty": text_of(info, "certainty"),
                "effective": effective,
                "onset": onset,
                "expires": expires,
                "area": area_desc,
                "geocodes": geocodes,
                "polygons": polygons,
                "identifier": identifier,
                "sent": sent,
                "source_file": name,
            })
    return {
        "identifier": identifier,
        "sender": sender,
        "sent": sent,
        "status": status,
        "message_type": message_type,
        "alerts": alerts,
    }


def main():
    generated = datetime.now(timezone.utc).isoformat()
    key = os.getenv("AEMET_API_KEY", "").strip()
    if not key:
        result = {
            "status": "not_configured",
            "source": "AEMET OpenData · avisos CAP · Comunidad de Madrid (área 72)",
            "generated_at": generated,
            "alerts": [],
            "message": "No está configurada la variable AEMET_API_KEY como secreto de este repositorio.",
        }
    else:
        try:
            response = SESSION.get(API, headers={"api_key": key}, timeout=(15, 60))
            response.raise_for_status()
            metadata = response.json()
            if metadata.get("estado") != 200 or not metadata.get("datos"):
                raise RuntimeError(f"AEMET no devolvió un enlace de datos válido: {metadata}")
            data_response = SESSION.get(metadata["datos"], timeout=(15, 120))
            data_response.raise_for_status()
            messages = []
            for name, content in xml_documents(data_response.content):
                try:
                    messages.append(parse_cap(name, content))
                except ET.ParseError as exc:
                    print(f"AVISO: CAP XML no interpretable ({name}): {exc}")
            now = datetime.now(timezone.utc)
            alerts = []
            for message in messages:
                for alert in message["alerts"]:
                    expires = alert.get("expires")
                    if expires:
                        try:
                            expiry = datetime.fromisoformat(expires.replace("Z", "+00:00"))
                            if expiry <= now:
                                continue
                        except ValueError:
                            pass
                    alerts.append(alert)
            result = {
                "status": "ok",
                "source": "AEMET OpenData · avisos CAP · Comunidad de Madrid (área 72)",
                "generated_at": generated,
                "message_count": len(messages),
                "alerts": alerts,
            }
        except (requests.RequestException, ValueError, RuntimeError, OSError) as exc:
            result = {
                "status": "error",
                "source": "AEMET OpenData · avisos CAP · Comunidad de Madrid (área 72)",
                "generated_at": generated,
                "alerts": [],
                "message": str(exc),
            }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "message_count": result.get("message_count", 0),
        "active_alerts": len(result["alerts"]),
        "generated_at": generated,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
