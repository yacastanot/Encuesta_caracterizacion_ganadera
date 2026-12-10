"""Compara los libros de inventario YA PUBLICADOS (output y publicación)
contra Fedegán, municipio por municipio y en el total nacional, para los dos
ciclos de 2025:

- Cuadro 1 "Total predios" (E = Ciclo 1, H = Ciclo 2) vs "Total Predios PM";
- Cuadro 3 "Total bovinos" (E / AA) vs "Total Bovinos PM";
- Cuadro 7 "Total de búfalos" (E / AA) vs "Total Bufalinos PM".

Fedegán se compara sobre el MISMO universo que los cuadros: se quitan los
municipios excluidos de cada ciclo (n.d./o.c., `config.MUNICIPIOS_EXCLUIDOS_*`),
que en los cuadros no tienen cifra.

Resultado esperado (2026-12-10): diferencia 0 en predios y bovinos, en todos
los municipios. En búfalos solo quedan los municipios donde Fedegán reporta
búfalos y el RUV no tiene ninguno (Sibaté en Ciclo 1; 5 municipios en
Ciclo 2): no hay registros que calibrar, así que el cuadro queda en 0.

A diferencia de `validacion_totales_inventario_c1.py` (que compara la base
calibrada, solo Ciclo 1), esta lee el Excel final.

Uso: `python -m scripts.cuadros_ganaderia.validacion_fedegan`
"""
from __future__ import annotations

import openpyxl
import pandas as pd
from openpyxl.utils import column_index_from_string

from . import calibracion_c1, calibracion_c2, config, main

COMPARACIONES = [
    ("Cuadro 1", "E", "C1", "Total Predios PM"),
    ("Cuadro 1", "H", "C2", "Total Predios PM"),
    ("Cuadro 3", "E", "C1", "Total Bovinos PM"),
    ("Cuadro 3", "AA", "C2", "Total Bovinos PM"),
    ("Cuadro 7", "E", "C1", "Total Bufalinos PM"),
    ("Cuadro 7", "AA", "C2", "Total Bufalinos PM"),
]


def _numero(serie: pd.Series) -> pd.Series:
    if serie.dtype != object:
        return serie.fillna(0)
    limpio = serie.astype(str).str.replace(".", "", regex=False).replace({"-": "0", "nan": "0"})
    return pd.to_numeric(limpio, errors="coerce").fillna(0)


def _fedegan() -> dict[str, pd.DataFrame]:
    salida = {}
    for ciclo, cargar in (("C1", calibracion_c1._fedegan_ciclo1_con_codigo_municipio),
                          ("C2", calibracion_c2._fedegan_ciclo2_con_codigo_municipio)):
        df = cargar()
        cols = ["Total Predios PM", "Total Bovinos PM", "Total Bufalinos PM"]
        for c in cols:
            df[c] = _numero(df[c])
        salida[ciclo] = df.groupby(df["COD_MPIO"].astype(str))[cols].sum()
    return salida


def _leer_columna(ws, columna: str) -> tuple[float | None, dict[str, object]]:
    ci = column_index_from_string(columna)
    nacional, municipios = None, {}
    for fila in ws.iter_rows(min_row=5, values_only=True):
        if len(fila) < ci:
            continue
        if str(fila[1] or "").strip().lower() == "total nacional":
            nacional = fila[ci - 1]
        elif fila[2] not in (None, ""):
            municipios[str(fila[2]).strip()] = fila[ci - 1]
    return nacional, municipios


def validar() -> bool:
    fed = _fedegan()
    excluidos = {"C1": set(map(str, config.MUNICIPIOS_EXCLUIDOS_C1)),
                 "C2": set(map(str, config.MUNICIPIOS_EXCLUIDOS_C2))}
    salida, plantilla, _ = main.LIBROS["inventario"]
    todo_ok = True
    for ruta in (salida, plantilla):
        print(f"\n== {ruta.relative_to(config.BASE_DIR)}")
        wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
        for hoja, columna, ciclo, col_fed in COMPARACIONES:
            nacional, municipios = _leer_columna(wb[hoja], columna)
            ref = fed[ciclo][col_fed]
            ref_universo = ref[~ref.index.isin(excluidos[ciclo])]
            diferencias, sin_ruv = [], []
            for cod, fv in ref_universo.items():
                v = municipios.get(cod, 0)
                v = v if isinstance(v, (int, float)) else 0
                if abs(v - fv) > 0.5:
                    (sin_ruv if v == 0 else diferencias).append((cod, v, int(fv)))
            dif_nac = (nacional or 0) - ref_universo.sum()
            print(f"  {hoja} {columna} ({ciclo}, {col_fed}): cuadro {nacional:,.0f} | "
                  f"Fedegán mismo universo {ref_universo.sum():,.0f} | diferencia {dif_nac:+,.0f}")
            if diferencias:
                todo_ok = False
                print(f"    {len(diferencias)} municipios con diferencia: {diferencias[:10]}")
            if sin_ruv:
                print(f"    {len(sin_ruv)} municipios con dato en Fedegán y sin registros en el RUV "
                      f"(el cuadro queda en 0): {sin_ruv}")
    print("\nResultado:", "sin diferencias salvo municipios sin registros en el RUV" if todo_ok
          else "HAY diferencias por revisar")
    return todo_ok


if __name__ == "__main__":
    validar()
