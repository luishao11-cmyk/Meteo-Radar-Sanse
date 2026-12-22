#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inspecciona el WFS oficial de Unidades Administrativas de la Comunidad de Madrid."""\n# La geometría final se descargará solo tras verificar capas y campos del servicio.
import json
import xml.etree.ElementTree as ET
from pathlib import Path
import requests

BASE="https://idem.comunidad.madrid/geoidem/UnidadesAdministrativas/ows"
OUT=Path("data/wfs_cam_inspeccion")
OUT.mkdir(parents=True,exist_ok=True)
session=requests.Session()
session.headers.update({"User-Agent":"MeteoRadar-MAPAS-METEO-CAM/1.0 (validacion cartografica)"})

def get(params):
    r=session.get(BASE,params=params,timeout=(15,120))
    r.raise_for_status()
    if not r.content:
        raise RuntimeError("Respuesta WFS vacía")
    return r.content

caps=get({"service":"WFS","version":"1.0.0","request":"GetCapabilities"})
(OUT/"GetCapabilities.xml").write_bytes(caps)
root=ET.fromstring(caps)
names=[]
for el in root.iter():
    if el.tag.split("}")[-1]=="FeatureType":
        name=next((c.text for c in el if c.tag.split("}")[-1]=="Name"),None)
        title=next((c.text for c in el if c.tag.split("}")[-1]=="Title"),None)
        if name:
            names.append({"name":name,"title":title})

schemas={}
for item in names:
    if any(token in item["name"] for token in ("IDEM_CM_UNID_ADMIN","IDEM_CM_LIMITES_UNID_ADMIN","IDEM_ES_PROVINCIAS")):
        schema=get({"service":"WFS","version":"1.0.0","request":"DescribeFeatureType","typeName":item["name"]})
        filename=item["name"].replace(":","_")+".xsd"
        (OUT/filename).write_bytes(schema)
        try:
            xroot=ET.fromstring(schema)
            fields=[]
            for e in xroot.iter():
                if e.tag.split("}")[-1]=="element":
                    n=e.attrib.get("name")
                    t=e.attrib.get("type")
                    if n: fields.append({"name":n,"type":t})
            schemas[item["name"]]=fields
        except ET.ParseError:
            schemas[item["name"]]=[]
report={"service":BASE,"feature_types":names,"schemas":schemas}
(OUT/"wfs_cam_inspeccion.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps(report,ensure_ascii=False,indent=2))
