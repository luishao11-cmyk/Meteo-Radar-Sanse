#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Comprueba la sintaxis JavaScript de las páginas y el service worker MAPAS CAM."""
import re
import subprocess
import tempfile
from pathlib import Path


def check_inline_scripts(path: Path):
    html = path.read_text(encoding="utf-8")
    blocks = re.findall(r"<script\\b[^>]*>([\\s\\S]*?)</script\\s*>", html, flags=re.IGNORECASE)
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
    print(f"Validación completada: {total} bloques JavaScript inline y service worker.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
