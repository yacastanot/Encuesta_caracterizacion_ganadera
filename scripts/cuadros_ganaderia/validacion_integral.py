"""Validación integral e independiente de los cuadros de caracterización.

Lee los Excel finales (no el código que los genera) y verifica, con reglas
explícitas tomadas de los encabezados:
  A. Totales por fila (total - suma de partes = 0), en todos los niveles.
  B. Cruces: la misma cifra publicada en varios cuadros/libros coincide.
  C. Sumas verticales (exactas en inventario/predio-ganadero; desigualdades
     de la regla de conteo en el libro del ganadero).
  D. Códigos n.d./o.c.: mismos municipios y código que el Cuadro 2, bloques
     completos (sin mezclar texto y número dentro de un ciclo).
  E. Universo: mismos municipios/departamentos y nombres en todas las hojas.
  F. Valores: enteros, no negativos.
  G. Publicación == output (inventario y predio-ganadero).
Uso (desde la raíz del proyecto):
    python -X utf8 -m scripts.cuadros_ganaderia.validacion_integral [salida.json]
Por defecto guarda `Bases Calibradas/validacion_integral.json`.

Complementa a `validacion_estructura_cuadros.py` (que valida con las mismas
definiciones del código): acá las reglas se escriben a mano desde los
encabezados de cada hoja, para detectar también errores de diseño
(columnas corridas, márgenes que no cuadran entre cuadros, etc.).
Categoría "H_informativo": identidades que no se esperan exactas por
diseño (pesos distintos entre ciclos); se reportan para seguimiento.
"""
import json, re, sys
from collections import defaultdict
import openpyxl
from openpyxl.utils import column_index_from_string as ci, get_column_letter as gl

LIBROS = {
    "INV": ("output/Cuadros caracterización inventario Ciclos 1 y 2_2025_generado.xlsx",
            "Cuadros para publicación/Cuadros caracterización inventario Ciclos 1 y 2_2025.xlsx"),
    "PG": ("output/Cuadros Caracterización predio-ganadero Ciclos 1 y 2_2025_generado.xlsx",
           "Cuadros para publicación/Cuadros Caracterización predio-ganadero Ciclos 1 y 2_2025.xlsx"),
    "GAN": ("output/Cuadros caracterización del ganadero Ciclos 1 y 2_2025_generado.xlsx", None),
}
CODIGOS = {"n.d.", "o.c."}


def leer_libro(ruta):
    wb = openpyxl.load_workbook(ruta, data_only=True)
    hojas = {}
    for ws in wb.worksheets:
        if not ws.title.startswith("Cuadro"):
            continue
        if ws.title == "Cuadro 2":
            excl = {"C1": {}, "C2": {}}
            for r in range(1, ws.max_row + 1):
                c = str(ws.cell(r, 3).value or "").strip()
                if re.fullmatch(r"\d{5}", c):
                    for col, ciclo in ((5, "C1"), (6, "C2")):
                        v = ws.cell(r, col).value
                        if isinstance(v, str) and v.strip() in CODIGOS:
                            excl[ciclo][c] = v.strip()
            hojas["Cuadro 2"] = excl
            continue
        filas, nombres, dups = {}, {}, []
        for r in range(1, ws.max_row + 1):
            a, b, c, d = (ws.cell(r, k).value for k in (1, 2, 3, 4))
            sa, sc = str(a or "").strip(), str(c or "").strip()
            if isinstance(b, str) and b.strip().lower() == "total nacional":
                k = "NAC"
            elif re.fullmatch(r"\d{5}", sc):
                k = "M" + sc
            elif re.fullmatch(r"\d{2}", sa) and not sc and b:
                k = "D" + sa
            else:
                continue
            if k in filas:
                dups.append(k)
            filas[k] = {j: ws.cell(r, j).value for j in range(5, ws.max_column + 1)}
            nombres[k] = (str(b or "").strip(), str(d or "").strip())
        hojas[ws.title] = {"filas": filas, "nombres": nombres, "dups": dups}
    return hojas


def cols(spec):
    """'E:K' -> [5..11]; 'E' -> [5]; listas se concatenan."""
    if isinstance(spec, (list, tuple)):
        return [c for s in spec for c in cols(s)]
    if isinstance(spec, int):
        return [spec]
    if ":" in spec:
        a, b = spec.split(":")
        return list(range(ci(a), ci(b) + 1))
    return [ci(spec)]


R = defaultdict(list)          # resultados por categoría
RESUMEN = defaultdict(lambda: [0, 0])  # categoría -> [reglas, reglas con fallas]


def valor(fila, j):
    x = fila.get(j)
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def suma(fila, cs):
    vs = [valor(fila, j) for j in cs]
    return None if any(v is None for v in vs) else sum(vs)


def regla(cat, nombre, libA, hojaA, colsA, libB, hojaB, colsB, niveles="todos", tolerancia=0):
    """Compara suma(colsA) en hojaA con suma(colsB) en hojaB, fila a fila."""
    A = D[libA][hojaA]["filas"]
    B = D[libB][hojaB]["filas"]
    cA, cB = cols(colsA), cols(colsB)
    n = fallas = 0
    peor, ejemplos = 0, []
    for k, fa in A.items():
        if k not in B:
            continue
        if niveles == "nacional" and k != "NAC":
            continue
        a, b = suma(fa, cA), suma(B[k], cB)
        if a is None or b is None:
            continue
        n += 1
        if abs(a - b) > tolerancia:
            fallas += 1
            if abs(a - b) > abs(peor):
                peor = a - b
            if len(ejemplos) < 4:
                ejemplos.append(f"{k}: {a:g} vs {b:g}")
    RESUMEN[cat][0] += 1
    if n == 0:
        R["reglas_sin_datos"].append(f"[{cat}] {nombre}")
        return
    if fallas:
        RESUMEN[cat][1] += 1
        R[cat].append({"regla": nombre, "filas_comparadas": n, "filas_con_diferencia": fallas,
                       "mayor_diferencia": peor, "ejemplos": ejemplos})


def interna(cat, lib, hoja, total, partes, nombre=None):
    regla(cat, nombre or f"{lib} {hoja}: {total} = {partes}", lib, hoja, total, lib, hoja, partes)


def cruce(nombre, libA, hojaA, colsA, libB, hojaB, colsB, **kw):
    regla("B_cruces", nombre, libA, hojaA, colsA, libB, hojaB, colsB, **kw)


def L(i):
    return gl(i)


# ------------------------------------------------------------------ carga
D = {lib: leer_libro(rutas[0]) for lib, rutas in LIBROS.items()}
PUB = {lib: leer_libro(rutas[1]) for lib, rutas in LIBROS.items() if rutas[1]}

# ------------------------------------------------- A. totales por fila
A = "A_totales_fila"


def bloque_sexo_edad(lib, hoja, s, nombre):
    """Bloque total(7)+machos(7)+hembras(8) que empieza en la columna s."""
    T, M, H = s, s + 7, s + 14
    interna(A, lib, hoja, L(T), [L(M), L(H)], f"{lib} {hoja} {nombre}: Total = Machos + Hembras")
    interna(A, lib, hoja, L(T), [L(T + i) for i in range(1, 7)], f"{lib} {hoja} {nombre}: Total = suma de edades")
    interna(A, lib, hoja, L(M), [L(M + i) for i in range(1, 7)], f"{lib} {hoja} {nombre}: Machos = suma de edades")
    interna(A, lib, hoja, L(H), [L(H + i) for i in range(1, 8)], f"{lib} {hoja} {nombre}: Hembras = suma de edades")
    for i in range(1, 6):
        interna(A, lib, hoja, L(T + i), [L(M + i), L(H + i)], f"{lib} {hoja} {nombre}: edad {i} total = M + H")
    interna(A, lib, hoja, L(T + 6), [L(M + 6), L(H + 6), L(H + 7)],
            f"{lib} {hoja} {nombre}: >3 años total = M>3 + H 3-5 + H>5")


for hoja in ("Cuadro 3", "Cuadro 7"):
    bloque_sexo_edad("INV", hoja, ci("E"), "C1")
    bloque_sexo_edad("INV", hoja, ci("AA"), "C2")
ORIENT = ["Leche", "Cría", "Ceba", "Levante", "Doble propósito", "Genética"]
for hoja in ("Cuadro 4", "Cuadro 5"):
    inicios = [ci("L") + 22 * o for o in range(6)]
    for o, s in enumerate(inicios):
        bloque_sexo_edad("INV", hoja, s, ORIENT[o])
    for i in range(7):
        interna(A, "INV", hoja, L(ci("E") + i), [L(s + i) for s in inicios],
                f"INV {hoja}: bloque Total col {i} = suma de orientaciones")
interna(A, "INV", "Cuadro 6", "E", "F:I")
for s, ciclo in ((ci("E"), "C1"), (ci("T"), "C2")):
    for e in range(5):
        b = s + 3 * e
        interna(A, "INV", "Cuadro 8", L(b), [L(b + 1), L(b + 2)], f"INV Cuadro 8 {ciclo} especie {e+1}: Total = M + H")

# Predio-ganadero
interna(A, "PG", "Cuadro 3", "E", "F:H"); interna(A, "PG", "Cuadro 3", "I", "J:L")
interna(A, "PG", "Cuadro 4", "E", "F:K"); interna(A, "PG", "Cuadro 4", "L", "M:R")
interna(A, "PG", "Cuadro 5", "E", "F:M")
for b in ("F", "K", "P", "U"):
    j = ci(b)
    interna(A, "PG", "Cuadro 6", b, [L(j + 1), L(j + 4)], f"PG Cuadro 6 bloque {b}: Total = natural + jurídica")
    interna(A, "PG", "Cuadro 6", L(j + 1), [L(j + 2), L(j + 3)], f"PG Cuadro 6 bloque {b}: natural = H + M")
interna(A, "PG", "Cuadro 6", "E", ["F", "K", "P", "U"])
B7 = ["E", "J", "O", "T", "Y", "AD", "AI"]
for b in B7:
    interna(A, "PG", "Cuadro 7", b, [L(ci(b) + i) for i in range(1, 5)], f"PG Cuadro 7 bloque {b}: total = 4 sistemas")
interna(A, "PG", "Cuadro 7", "E", B7[1:])
for i in range(1, 5):
    interna(A, "PG", "Cuadro 7", L(ci("E") + i), [L(ci(b) + i) for b in B7[1:]], f"PG Cuadro 7 sistema {i}: total = suma orientaciones")
B8 = ["E", "J", "O", "T"]
for b in B8:
    interna(A, "PG", "Cuadro 8", b, [L(ci(b) + i) for i in range(1, 5)], f"PG Cuadro 8 bloque {b}: total = 4 sistemas")
interna(A, "PG", "Cuadro 8", "E", B8[1:])
for i in range(1, 5):
    interna(A, "PG", "Cuadro 8", L(ci("E") + i), [L(ci(b) + i) for b in B8[1:]], f"PG Cuadro 8 sistema {i}: total = suma sexos")
for tot, bl in (("E", ["F", "M", "T"]), ("AA", ["AB", "AI", "AP"])):
    interna(A, "PG", "Cuadro 9", tot, bl)
    for b in bl:
        interna(A, "PG", "Cuadro 9", b, [L(ci(b) + i) for i in range(1, 7)], f"PG Cuadro 9 bloque {b}: total = 6 orientaciones")
B10 = ["F", "K", "P", "U", "Z", "AE"]
interna(A, "PG", "Cuadro 10", "E", B10)
for b in B10:
    interna(A, "PG", "Cuadro 10", b, [L(ci(b) + i) for i in range(1, 5)], f"PG Cuadro 10 bloque {b}: total = 4 sistemas")
interna(A, "PG", "Cuadro 11", "E", "F:K"); interna(A, "PG", "Cuadro 11", "L", "M:R")
for tot, bl in (("E", ["F", "M", "T", "AA", "AH", "AO"]), ("AV", ["AW", "BD", "BK", "BR", "BY", "CF"])):
    interna(A, "PG", "Cuadro 12", tot, bl)
    for b in bl:
        interna(A, "PG", "Cuadro 12", b, [L(ci(b) + i) for i in range(1, 7)], f"PG Cuadro 12 bloque {b}: total = 6 orientaciones")
interna(A, "PG", "Cuadro 13", "E", "F:M")
interna(A, "PG", "Cuadro 14", "E", "G:L", "PG Cuadro 14: Total = suma de rangos de colmenas (0..NS/NR)")
interna(A, "PG", "Cuadro 17", "E", "F:H")

# Ganadero
G = "GAN"
interna(A, G, "Cuadro 3", "F", ["G", "H"]); interna(A, G, "Cuadro 3", "E", ["F", "I"])
interna(A, G, "Cuadro 3", "K", ["L", "M"]); interna(A, G, "Cuadro 3", "J", ["K", "N"])
for hoja, bloques in (("Cuadro 4", ["E", "I", "M", "Q"]), ("Cuadro 5", ["E", "I", "M", "Q"])):
    for b in bloques:
        j = ci(b)
        # Bloques 2024 (C4: E, I; C5: E, M): copiados del libro 2024 ya
        # publicado, que trae esta diferencia en sus municipios - se dejan
        # tal cual por decisión del usuario (2026-12-09): informativo.
        es_2024 = (hoja, b) in {("Cuadro 4", "E"), ("Cuadro 4", "I"), ("Cuadro 5", "E"), ("Cuadro 5", "M")}
        interna("H_informativo" if es_2024 else A, G, hoja, b, [L(j + 1), L(j + 3)],
                f"GAN {hoja} bloque {b}: Total = nuevos + se mantienen" + (" (2024 publicado)" if es_2024 else ""))
interna(A, G, "Cuadro 7", "E", ["F", "N", "V"])
for b in ("F", "N", "V"):
    interna(A, G, "Cuadro 7", b, [L(ci(b) + i) for i in range(1, 8)], f"GAN Cuadro 7 bloque {b}: total = 7 rangos de edad")
for tot, gen, sexos in (("E", "F", ["L", "S", "Z"]), ("AG", "AH", ["AN", "AU", "BB"])):
    interna(A, G, "Cuadro 8", tot, [L(ci(gen) + i) for i in range(6)], f"GAN Cuadro 8 {tot}: Total = 6 tenencias (bloque general)")
    interna(A, G, "Cuadro 8", tot, sexos, f"GAN Cuadro 8 {tot}: Total = suma de sexos")
    for b in sexos:
        interna(A, G, "Cuadro 8", b, [L(ci(b) + i) for i in range(1, 7)], f"GAN Cuadro 8 bloque {b}: total = 6 tenencias")
    for i in range(6):
        interna(A, G, "Cuadro 8", L(ci(gen) + i), [L(ci(b) + 1 + i) for b in sexos], f"GAN Cuadro 8 {tot} tenencia {i+1}: general = suma sexos")
for hoja in ("Cuadro 9", "Cuadro 11"):
    for tot in ("E", "N"):
        j = ci(tot)
        interna(A, G, hoja, tot, [L(j + 1), L(j + 2)], f"GAN {hoja} {tot}: Total = SI + NO")
        interna(A, G, hoja, L(j + 1), [L(j + 3), L(j + 5), L(j + 7)], f"GAN {hoja} {tot}: SI general = suma sexos")
        interna(A, G, hoja, L(j + 2), [L(j + 4), L(j + 6), L(j + 8)], f"GAN {hoja} {tot}: NO general = suma sexos")
for tot in ("E", "Q"):
    j = ci(tot)
    interna(A, G, "Cuadro 10", tot, [L(j + 1), L(j + 2)], f"GAN Cuadro 10 {tot}: Total = predio + otro")
    for b in (3, 6, 9):
        interna(A, G, "Cuadro 10", L(j + b), [L(j + b + 1), L(j + b + 2)], f"GAN Cuadro 10 {tot} bloque {L(j+b)}: total = predio + otro")
    interna(A, G, "Cuadro 10", tot, [L(j + 3), L(j + 6), L(j + 9)], f"GAN Cuadro 10 {tot}: Total = suma sexos")
    interna(A, G, "Cuadro 10", L(j + 1), [L(j + 4), L(j + 7), L(j + 10)], f"GAN Cuadro 10 {tot}: predio general = suma sexos")
    interna(A, G, "Cuadro 10", L(j + 2), [L(j + 5), L(j + 8), L(j + 11)], f"GAN Cuadro 10 {tot}: otro general = suma sexos")
for hoja in ("Cuadro 12", "Cuadro 13", "Cuadro 14", "Cuadro 15"):
    interna(A, G, hoja, "E", "F:H"); interna(A, G, hoja, "I", "J:L")
interna(A, G, "Cuadro 16", "E", "F:G"); interna(A, G, "Cuadro 16", "H", "I:J")

# ------------------------------------------------------------- B. cruces
# Cuadro 1 entre libros
for c in "EFGHIJKLMN":
    cruce(f"Cuadro 1 col {c}: inventario = predio-ganadero", "INV", "Cuadro 1", c, "PG", "Cuadro 1", c)
for c in "EGHJKLMN":
    cruce(f"Cuadro 1 col {c}: inventario = ganadero", "INV", "Cuadro 1", c, "GAN", "Cuadro 1", c)
for c in "FI":
    cruce(f"Cuadro 1 col {c} (Total ganaderos): inventario = ganadero, solo nacional", "INV", "Cuadro 1", c, "GAN", "Cuadro 1", c, niveles="nacional")

# Inventario
for hoja, s in (("Cuadro 4", ci("E")), ("Cuadro 5", ci("AA"))):
    ciclo = "C1" if hoja == "Cuadro 4" else "C2"
    for i in range(7):
        cruce(f"INV {hoja} bloque Total col {i} = INV Cuadro 3 {ciclo}", "INV", hoja, L(ci("E") + i), "INV", "Cuadro 3", L(s + i))
    inicios = [ci("L") + 22 * o for o in range(6)]
    for i in range(7):
        cruce(f"INV {hoja} machos col {i} (suma orientaciones) = INV Cuadro 3 {ciclo}", "INV", hoja,
              [L(x + 7 + i) for x in inicios], "INV", "Cuadro 3", L(s + 7 + i))
    for i in range(8):
        cruce(f"INV {hoja} hembras col {i} (suma orientaciones) = INV Cuadro 3 {ciclo}", "INV", hoja,
              [L(x + 14 + i) for x in inicios], "INV", "Cuadro 3", L(s + 14 + i))
cruce("INV Cuadro 6 total bovinos = INV Cuadro 3 C1", "INV", "Cuadro 6", "E", "INV", "Cuadro 3", "E")

# Predio-ganadero: total predios ganaderos
for hoja, c in (("Cuadro 3", "E"), ("Cuadro 4", "E"), ("Cuadro 5", "E"), ("Cuadro 6", "E"), ("Cuadro 7", "E"),
                ("Cuadro 8", "E"), ("Cuadro 9", "E"), ("Cuadro 10", "E"), ("Cuadro 11", "E"), ("Cuadro 12", "E"),
                ("Cuadro 13", "E"), ("Cuadro 14", "E")):
    cruce(f"PG {hoja} {c} = PG Cuadro 1 G (predios ganaderos C1)", "PG", hoja, c, "PG", "Cuadro 1", "G")
for hoja, c in (("Cuadro 3", "I"), ("Cuadro 4", "L"), ("Cuadro 9", "AA"), ("Cuadro 11", "L"), ("Cuadro 12", "AV"),
                ("Cuadro 17", "E"), ("Cuadro 18", "E"), ("Cuadro 19", "E")):
    cruce(f"PG {hoja} {c} = PG Cuadro 1 J (predios ganaderos C2)", "PG", hoja, c, "PG", "Cuadro 1", "J")
# orientación (C4) en C7, C9, C12
for o in range(6):
    cruce(f"PG orientación {ORIENT[o]} C1: Cuadro 7 = Cuadro 4", "PG", "Cuadro 7", B7[1 + o], "PG", "Cuadro 4", L(ci("F") + o))
    cruce(f"PG orientación {ORIENT[o]} C1: Cuadro 9 (suma sexos) = Cuadro 4", "PG", "Cuadro 9",
          [L(ci(b) + 1 + o) for b in ("F", "M", "T")], "PG", "Cuadro 4", L(ci("F") + o))
    cruce(f"PG orientación {ORIENT[o]} C2: Cuadro 9 (suma sexos) = Cuadro 4", "PG", "Cuadro 9",
          [L(ci(b) + 1 + o) for b in ("AB", "AI", "AP")], "PG", "Cuadro 4", L(ci("M") + o))
    cruce(f"PG orientación {ORIENT[o]} C1: Cuadro 12 (suma tenencias) = Cuadro 4", "PG", "Cuadro 12",
          [L(ci(b) + 1 + o) for b in ("F", "M", "T", "AA", "AH", "AO")], "PG", "Cuadro 4", L(ci("F") + o))
    cruce(f"PG orientación {ORIENT[o]} C2: Cuadro 12 (suma tenencias) = Cuadro 4", "PG", "Cuadro 12",
          [L(ci(b) + 1 + o) for b in ("AW", "BD", "BK", "BR", "BY", "CF")], "PG", "Cuadro 4", L(ci("M") + o))
# sistema productivo (C6 = C7 = C8 = C10)
SIS = ["Pastoreo mejorado", "Pastoreo extractivo", "Estabulado", "Silvopastoril"]
for i, b6 in enumerate(("F", "K", "P", "U")):
    cruce(f"PG sistema {SIS[i]}: Cuadro 6 = Cuadro 7", "PG", "Cuadro 6", b6, "PG", "Cuadro 7", L(ci("F") + i))
    cruce(f"PG sistema {SIS[i]}: Cuadro 6 = Cuadro 8", "PG", "Cuadro 6", b6, "PG", "Cuadro 8", L(ci("F") + i))
    cruce(f"PG sistema {SIS[i]}: Cuadro 10 (suma tenencias) = Cuadro 6", "PG", "Cuadro 10",
          [L(ci(b) + 1 + i) for b in B10], "PG", "Cuadro 6", b6)
    for k, (c6, c8) in enumerate(((ci(b6) + 2, "K"), (ci(b6) + 3, "P"), (ci(b6) + 4, "U"))):
        cruce(f"PG sistema {SIS[i]} x {['Hombre','Mujer','Jurídica'][k]}: Cuadro 6 = Cuadro 8", "PG", "Cuadro 6", L(c6),
              "PG", "Cuadro 8", L(ci(c8) + i))
# sexo (C6 = C8 = C9 C1)
cruce("PG Hombres: Cuadro 8 J = Cuadro 6 (suma sistemas)", "PG", "Cuadro 8", "J", "PG", "Cuadro 6", ["H", "M", "R", "W"])
cruce("PG Mujeres: Cuadro 8 O = Cuadro 6 (suma sistemas)", "PG", "Cuadro 8", "O", "PG", "Cuadro 6", ["I", "N", "S", "X"])
cruce("PG Jurídica: Cuadro 8 T = Cuadro 6 (suma sistemas)", "PG", "Cuadro 8", "T", "PG", "Cuadro 6", ["J", "O", "T", "Y"])
cruce("PG Mujeres: Cuadro 9 F = Cuadro 8 O", "PG", "Cuadro 9", "F", "PG", "Cuadro 8", "O")
cruce("PG Hombres: Cuadro 9 M = Cuadro 8 J", "PG", "Cuadro 9", "M", "PG", "Cuadro 8", "J")
cruce("PG Jurídica: Cuadro 9 T = Cuadro 8 T", "PG", "Cuadro 9", "T", "PG", "Cuadro 8", "T")
# tenencia (C11 = C10 = C12)
for i, b in enumerate(B10):
    cruce(f"PG tenencia {i+1} C1: Cuadro 10 = Cuadro 11", "PG", "Cuadro 10", b, "PG", "Cuadro 11", L(ci("F") + i))
for i, b in enumerate(("F", "M", "T", "AA", "AH", "AO")):
    cruce(f"PG tenencia {i+1} C1: Cuadro 12 = Cuadro 11", "PG", "Cuadro 12", b, "PG", "Cuadro 11", L(ci("F") + i))
for i, b in enumerate(("AW", "BD", "BK", "BR", "BY", "CF")):
    cruce(f"PG tenencia {i+1} C2: Cuadro 12 = Cuadro 11", "PG", "Cuadro 12", b, "PG", "Cuadro 11", L(ci("M") + i))

# Ganadero: total ganaderos
for hoja, c in (("Cuadro 3", "E"), ("Cuadro 6", "E"), ("Cuadro 7", "E"), ("Cuadro 8", "E"), ("Cuadro 9", "E"),
                ("Cuadro 10", "E"), ("Cuadro 11", "E"), ("Cuadro 12", "E"), ("Cuadro 13", "E"), ("Cuadro 14", "E"),
                ("Cuadro 15", "E"), ("Cuadro 16", "E"), ("Cuadro 16", "H"), ("Cuadro 4", "M"), ("Cuadro 5", "I")):
    cruce(f"GAN {hoja} {c} = GAN Cuadro 1 F (ganaderos C1)", G, hoja, c, G, "Cuadro 1", "F")
for hoja, c in (("Cuadro 3", "J"), ("Cuadro 6", "N"), ("Cuadro 8", "AG"), ("Cuadro 9", "N"), ("Cuadro 10", "Q"),
                ("Cuadro 11", "N"), ("Cuadro 12", "I"), ("Cuadro 13", "I"), ("Cuadro 14", "I"), ("Cuadro 15", "I"),
                ("Cuadro 4", "Q"), ("Cuadro 5", "Q")):
    cruce(f"GAN {hoja} {c} = GAN Cuadro 1 I (ganaderos C2)", G, hoja, c, G, "Cuadro 1", "I")
cruce("GAN 2024-C1 total: Cuadro 4 E = Cuadro 5 E", G, "Cuadro 4", "E", G, "Cuadro 5", "E")
cruce("GAN 2024-C2 total: Cuadro 4 I = Cuadro 5 M", G, "Cuadro 4", "I", G, "Cuadro 5", "M")
# sexo: Cuadro 3 vs 7/8/9/10/11
SEXO_C1 = {"Mujeres": ("G", ["F"], ["S"], ["J", "K"], ["K"], ["J", "K"]),
           "Hombres": ("H", ["N"], ["L"], ["H", "I"], ["H"], ["H", "I"]),
           "Jurídica": ("I", ["V"], ["Z"], ["L", "M"], ["N"], ["L", "M"])}
SEXO_C2 = {"Mujeres": ("L", ["AU"], ["S", "T"], ["W"], ["S", "T"]),
           "Hombres": ("M", ["AN"], ["Q", "R"], ["T"], ["Q", "R"]),
           "Jurídica": ("N", ["BB"], ["U", "V"], ["Z"], ["U", "V"])}
for sx, (c3, c7, c8, c9, c10, c11) in SEXO_C1.items():
    for hoja, cc in (("Cuadro 7", c7), ("Cuadro 8", c8), ("Cuadro 9", c9), ("Cuadro 10", c10), ("Cuadro 11", c11)):
        cruce(f"GAN {sx} C1: {hoja} = Cuadro 3", G, hoja, cc, G, "Cuadro 3", c3)
for sx, (c3, c8, c9, c10, c11) in SEXO_C2.items():
    for hoja, cc in (("Cuadro 8", c8), ("Cuadro 9", c9), ("Cuadro 10", c10), ("Cuadro 11", c11)):
        cruce(f"GAN {sx} C2: {hoja} = Cuadro 3", G, hoja, cc, G, "Cuadro 3", c3)

# Ganadero C4/C5: total del ciclo de referencia = salieron + se mantienen (informativo)
for hoja, actual, ref in (("Cuadro 4", "I", "E"), ("Cuadro 4", "M", "I"), ("Cuadro 4", "Q", "M"),
                          ("Cuadro 5", "I", "E"), ("Cuadro 5", "Q", "M")):
    j = ci(actual)
    regla("H_informativo", f"GAN {hoja}: total ciclo de referencia ({ref}) = salieron + se mantienen del bloque {actual}",
          G, hoja, ref, G, hoja, [L(j + 2), L(j + 3)], niveles="nacional")

# ------------------------------------------------- C. sumas verticales
for lib in D:
    for hoja, h in D[lib].items():
        if hoja == "Cuadro 2" or "NAC" not in h["filas"]:
            continue
        F = h["filas"]
        deptos = [k for k in F if k.startswith("D")]
        cols_num = [j for j, v in F["NAC"].items() if valor(F["NAC"], j) is not None]
        for j in cols_num:
            n = mal = 0
            ej = []
            sd = 0
            for d in deptos:
                dv = valor(F[d], j)
                if dv is None:
                    continue
                sd += dv
                munis = [valor(F[m], j) for m in F if m.startswith("M" + d[1:])]
                sm = sum(x for x in munis if x is not None)
                mx = max([x for x in munis if x is not None], default=0)
                n += 1
                if lib == "GAN":
                    ok = dv <= sm + 1e-9 and dv >= mx - 1e-9
                else:
                    ok = dv == sm
                if not ok:
                    mal += 1
                    if len(ej) < 3:
                        ej.append(f"{d}: {dv:g} vs suma municipios {sm:g} (máx {mx:g})")
            nv = valor(F["NAC"], j)
            ok_n = (nv <= sd + 1e-9) if lib == "GAN" else (nv == sd)
            # Ganadero: cada nivel se calcula y redondea por separado (regla de
            # conteo del equipo temático), así que las desigualdades pueden
            # romperse por 1-3 unidades - se reporta aparte, como informativo.
            cat_v = "C_vertical_ganadero_redondeo" if lib == "GAN" else "C_vertical"
            RESUMEN[cat_v][0] += 1
            if mal or not ok_n:
                RESUMEN[cat_v][1] += 1
                R[cat_v].append({"hoja": f"{lib} {hoja}", "col": L(j), "deptos_mal": mal,
                                        "nacional_ok": ok_n, "nacional": nv, "suma_deptos": sd, "ejemplos": ej})

# ------------------------------------------------- D. códigos de exclusión
RANGOS = {
    "INV": {"Cuadro 1": {"C1": "E:G", "C2": "H:N"}, "Cuadro 3": {"C1": "E:Z", "C2": "AA:AV"},
            "Cuadro 4": {"C1": "E:EM"}, "Cuadro 5": {"C2": "E:EM"}, "Cuadro 6": {"C1": "E:I"},
            "Cuadro 7": {"C1": "E:Z", "C2": "AA:AV"}, "Cuadro 8": {"C1": "E:S", "C2": "T:AH"}},
    "PG": {"Cuadro 1": {"C1": "E:G", "C2": "H:N"}, "Cuadro 3": {"C1": "E:H", "C2": "I:L"},
           "Cuadro 4": {"C1": "E:K", "C2": "L:R"}, "Cuadro 5": {"C1": "E:M"}, "Cuadro 6": {"C1": "E:Y"},
           "Cuadro 7": {"C1": "E:AM"}, "Cuadro 8": {"C1": "E:X"}, "Cuadro 9": {"C1": "E:Z", "C2": "AA:AV"},
           "Cuadro 10": {"C1": "E:AI"}, "Cuadro 11": {"C1": "E:K", "C2": "L:R"},
           "Cuadro 12": {"C1": "E:AU", "C2": "AV:CL"}, "Cuadro 13": {"C1": "E:M"}, "Cuadro 14": {"C1": "E:L"},
           "Cuadro 17": {"C2": "E:H"}, "Cuadro 18": {"C2": "E:G"}, "Cuadro 19": {"C2": "E:CG"}},
    "GAN": {"Cuadro 1": {"C1": "E:G", "C2": "H:N"}, "Cuadro 3": {"C1": "E:I", "C2": "J:N"},
            "Cuadro 4": {"C1": "M:P", "C2": "Q:T"}, "Cuadro 5": {"C1": "I:L", "C2": "Q:T"},
            "Cuadro 6": {"C1": "E:M", "C2": "N:V"}, "Cuadro 7": {"C1": "E:AC"}, "Cuadro 8": {"C1": "E:AF", "C2": "AG:BH"},
            "Cuadro 9": {"C1": "E:M", "C2": "N:V"}, "Cuadro 10": {"C1": "E:P", "C2": "Q:AB"},
            "Cuadro 11": {"C1": "E:M", "C2": "N:V"}, "Cuadro 12": {"C1": "E:H", "C2": "I:L"},
            "Cuadro 13": {"C1": "E:H", "C2": "I:L"}, "Cuadro 14": {"C1": "E:H", "C2": "I:L"},
            "Cuadro 15": {"C1": "E:H", "C2": "I:L"}, "Cuadro 16": {"C1": "E:J"}},
}
for lib in D:
    hojas_libro = {h for h in D[lib] if h != "Cuadro 2"}
    faltan = hojas_libro - set(RANGOS[lib])
    if faltan:
        R["D_codigos"].append(f"{lib}: hojas sin rango de ciclo definido: {sorted(faltan)}")
    excl = D[lib]["Cuadro 2"]
    for hoja, rangos in RANGOS[lib].items():
        if hoja not in D[lib]:
            R["D_codigos"].append(f"{lib}: falta la hoja {hoja}")
            continue
        F = D[lib][hoja]["filas"]
        for ciclo, rng in rangos.items():
            cs = cols(rng)
            RESUMEN["D_codigos"][0] += 1
            problemas = []
            for k, f in F.items():
                if not k.startswith("M"):
                    if any(isinstance(f.get(j), str) and f.get(j).strip() for j in cs):
                        problemas.append(f"{k}: texto en fila de nivel superior")
                    continue
                textos = {f.get(j).strip() for j in cs if isinstance(f.get(j), str) and f.get(j).strip()}
                nums = sum(1 for j in cs if valor(f, j) is not None)
                vacias = sum(1 for j in cs if f.get(j) in (None, ""))
                esperado = excl[ciclo].get(k[1:])
                if esperado:
                    if textos != {esperado} or nums or vacias:
                        problemas.append(f"{k}: esperado '{esperado}' en todo el bloque; textos={sorted(textos)} números={nums} vacías={vacias}")
                else:
                    if textos:
                        problemas.append(f"{k}: tiene {sorted(textos)} pero no está en el Cuadro 2 ({ciclo})")
                    if vacias:
                        problemas.append(f"{k}: {vacias} celdas vacías")
            if problemas:
                RESUMEN["D_codigos"][1] += 1
                R["D_codigos"].append({"hoja": f"{lib} {hoja} {ciclo} ({rng})", "n": len(problemas), "ejemplos": problemas[:4]})

# ------------------------------------------------- E. universo territorial
ref = D["INV"]["Cuadro 1"]
claves_ref = set(ref["filas"])
for lib in D:
    for hoja, h in D[lib].items():
        if hoja == "Cuadro 2":
            continue
        RESUMEN["E_universo"][0] += 1
        prob = []
        if h["dups"]:
            prob.append(f"claves duplicadas: {h['dups'][:5]}")
        if set(h["filas"]) != claves_ref:
            prob.append(f"faltan {sorted(claves_ref - set(h['filas']))[:5]} sobran {sorted(set(h['filas']) - claves_ref)[:5]}")
        dif_nombres = [k for k in h["nombres"] if k in ref["nombres"] and k.startswith("M") and h["nombres"][k] != ref["nombres"][k]]
        if dif_nombres:
            prob.append(f"{len(dif_nombres)} nombres distintos, ej. {[(k, h['nombres'][k], ref['nombres'][k]) for k in dif_nombres[:2]]}")
        if prob:
            RESUMEN["E_universo"][1] += 1
            R["E_universo"].append({"hoja": f"{lib} {hoja}", "problemas": prob})
N_MUN = sum(1 for k in claves_ref if k.startswith("M"))
N_DEP = sum(1 for k in claves_ref if k.startswith("D"))

# ------------------------------------------------- F. valores
for lib in D:
    for hoja, h in D[lib].items():
        if hoja == "Cuadro 2":
            continue
        RESUMEN["F_valores"][0] += 1
        malos = []
        for k, f in h["filas"].items():
            for j, x in f.items():
                if isinstance(x, (int, float)) and not isinstance(x, bool):
                    if x < 0 or abs(x - round(x)) > 1e-9:
                        malos.append(f"{k} {L(j)}={x}")
                elif isinstance(x, str) and x.strip() and x.strip() not in CODIGOS:
                    malos.append(f"{k} {L(j)}='{x[:30]}'")
        if malos:
            RESUMEN["F_valores"][1] += 1
            R["F_valores"].append({"hoja": f"{lib} {hoja}", "n": len(malos), "ejemplos": malos[:4]})

# ------------------------------------------------- G. publicación == output
for lib, P in PUB.items():
    for hoja in sorted(set(P) | set(D[lib])):
        RESUMEN["G_pub_vs_output"][0] += 1
        if hoja not in P or hoja not in D[lib]:
            RESUMEN["G_pub_vs_output"][1] += 1
            R["G_pub_vs_output"].append(f"{lib} {hoja}: solo en {'output' if hoja not in P else 'publicación'}")
            continue
        if hoja == "Cuadro 2":
            if P[hoja] != D[lib][hoja]:
                RESUMEN["G_pub_vs_output"][1] += 1
                R["G_pub_vs_output"].append(f"{lib} Cuadro 2 distinto")
            continue
        fp, fo = P[hoja]["filas"], D[lib][hoja]["filas"]
        dif = [(k, L(j), fp[k].get(j), fo[k].get(j)) for k in fo if k in fp
               for j in set(fp[k]) | set(fo[k])
               if not (fp[k].get(j) in (None, "") and fo[k].get(j) in (None, "")) and fp[k].get(j) != fo[k].get(j)]
        if dif or set(fp) != set(fo):
            RESUMEN["G_pub_vs_output"][1] += 1
            R["G_pub_vs_output"].append({"hoja": f"{lib} {hoja}", "celdas_distintas": len(dif), "ejemplos": dif[:4]})

salida = {"resumen": {k: {"reglas": v[0], "con_fallas": v[1]} for k, v in sorted(RESUMEN.items())},
          "universo": {"municipios": N_MUN, "departamentos": N_DEP,
                       "excluidos_C1": len(D["INV"]["Cuadro 2"]["C1"]), "excluidos_C2": len(D["INV"]["Cuadro 2"]["C2"])},
          "detalle": R}
ruta = sys.argv[1] if len(sys.argv) > 1 else "Bases Calibradas/validacion_integral.json"
json.dump(salida, open(ruta, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
print(json.dumps(salida["resumen"], ensure_ascii=False, indent=1))
print(salida["universo"])
