"""Actualiza las cifras de un libro de Excel YA FORMATEADO a partir de los
pasos calculados (`main.py --solo <paso>`), celda por celda, sin reconstruir
la hoja.

Por qué existe (2026-12-10): `main.py --ensamblar` reconstruye el libro desde
la plantilla, y eso deshace los ajustes de formato hechos después sobre los
libros (títulos, anchos, fuentes, bordes). Este script solo cambia VALORES:

- ubica cada fila por su clave territorial (fila "Total Nacional", código de
  departamento sin municipio, código de municipio de 5 dígitos), no por su
  número de fila;
- escribe desde `columna_inicio` del paso, en el orden de `value_cols`;
- nunca toca celdas con texto ("n.d."/"o.c." de municipios excluidos), ni
  formato, ni combinaciones.

Por defecto corre en modo de prueba (solo informa cuántas celdas cambiarían).
Con `--escribir` guarda una copia de respaldo junto al libro y luego lo
actualiza. Cerrar el libro en Excel antes de escribir.

Uso:
    python -m scripts.cuadros_ganaderia.actualizar_libro inventario cuadro3 cuadro3_c2
    python -m scripts.cuadros_ganaderia.actualizar_libro inventario cuadro3 --destino ambos --escribir

`libro`: inventario | ganadero | predio_ganadero.
`--destino`: output (libro `_generado` de `output/`, por defecto),
publicacion (libro de `Cuadros para publicación/`) o ambos.
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import date
from pathlib import Path

import openpyxl
import pandas as pd

from . import config, ensamblador, main


def _rutas(libro: str, destino: str) -> list[Path]:
    salida, plantilla, _ = main.LIBROS[libro]
    return {"output": [salida], "publicacion": [plantilla], "ambos": [salida, plantilla]}[destino]


def _ubicar_filas(ws) -> dict[str, int]:
    filas: dict[str, int] = {}
    for r in range(1, ws.max_row + 1):
        a, b, c = (ws.cell(r, k).value for k in (1, 2, 3))
        if str(b or "").strip().lower() == "total nacional":
            filas["NAC"] = r
        elif c and str(c).strip().isdigit() and len(str(c).strip()) == 5:
            filas["M" + str(c).strip()] = r
        elif a and str(a).strip().isdigit() and len(str(a).strip()) == 2 and not c and b:
            filas["D" + str(a).strip()] = r
    return filas


def _clave(fila: pd.Series) -> str:
    if fila["NIVEL"] == "Nacional":
        return "NAC"
    if fila["NIVEL"] == "Departamento":
        return "D" + str(fila["COD_DEPARTAMENTO"])
    return "M" + str(fila["CODIGO_MUNICIPIO"])


def actualizar(ruta: Path, pasos: list[str], escribir: bool) -> int:
    wb = openpyxl.load_workbook(ruta)
    total = 0
    for paso in pasos:
        specs = json.loads((ensamblador.RUTA_PENDIENTES / f"{paso}.json").read_text(encoding="utf-8"))
        if specs.get("tipo") != "cuadro":
            print(f"  {paso}: tipo {specs.get('tipo')!r}, no se actualiza con este script (ver aplicar_codigos_cuadro2)")
            continue
        tabla = pd.read_parquet(ensamblador.RUTA_PENDIENTES / f"{paso}.parquet")
        ws = wb[specs["hoja"]]
        c0 = specs.get("columna_inicio") or 5
        filas = _ubicar_filas(ws)
        cambios = sin_ubicar = texto = 0
        for _, t in tabla.iterrows():
            k = _clave(t)
            if k not in filas:
                sin_ubicar += 1
                continue
            for i, col in enumerate(specs["value_cols"]):
                celda = ws.cell(filas[k], c0 + i)
                if isinstance(celda.value, str):
                    texto += 1
                    continue
                nuevo = int(round(float(t[col])))
                if celda.value != nuevo:
                    cambios += 1
                    if escribir:
                        celda.value = nuevo
        print(f"  {paso} ({specs['hoja']}): {cambios} celdas por cambiar, "
              f"{sin_ubicar} filas sin ubicar, {texto} celdas con texto omitidas")
        total += cambios
    if escribir and total:
        respaldo = ruta.parent / f"_respaldo_antes_actualizar_{date.today().isoformat()}"
        respaldo.mkdir(exist_ok=True)
        shutil.copy2(ruta, respaldo / ruta.name)
        wb.save(ruta)
        print(f"  guardado (respaldo en {respaldo.name})")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("libro", choices=list(main.LIBROS))
    parser.add_argument("pasos", nargs="+")
    parser.add_argument("--destino", choices=["output", "publicacion", "ambos"], default="output")
    parser.add_argument("--escribir", action="store_true", help="guardar los cambios (sin esto, solo informa)")
    args = parser.parse_args()
    for ruta in _rutas(args.libro, args.destino):
        print(f"== {ruta.relative_to(config.BASE_DIR)}")
        actualizar(ruta, args.pasos, args.escribir)
