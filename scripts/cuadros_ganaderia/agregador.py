"""Motor genérico de agregación territorial (municipio -> departamento -> nacional).

Traducción a Python de la macro SAS `%generar_cuadro_custom3`, presente e
idéntica en los 3 programas de "Programas Carolina":

1. Agrega a nivel municipal.
2. Cruza (join COMPLETO, no inner) contra el catálogo DIVIPOLA de municipios,
   para que aparezcan todos los municipios aunque no tengan datos (quedan en 0,
   no se pierden filas).
3. Redondea a entero el nivel municipal (ver "REDONDEO" abajo).
4. Reagrega el nivel municipal YA REDONDEADO a nivel departamental, y lo cruza
   contra el catálogo completo de departamentos.
5. Reagrega a nivel nacional (una sola fila, o una fila por categoría extra si
   el cuadro desagrega por una variable adicional como `orientacionhato`) -
   también a partir del nivel municipal ya redondeado.
6. Apila nacional + departamental + municipal, en ese orden, y dentro de cada
   departamento deja primero su fila de subtotal y luego sus municipios
   (equivalente al orden que produce SAS al ordenar por COD_DEPARTAMENTO /
   COD_MUNICIPIO, donde los valores missing del subtotal departamental ordenan
   primero).

REDONDEO: los cuadros publicados muestran cantidades enteras (predios,
ganaderos, animales), pero los pesos de calibración (`peso_ganadero`,
`peso_predio_ganadero`, F_AJUSTA_BOVINOS/BUFALINOS, etc.) producen decimales.
Si cada nivel territorial (Nacional/Departamento/Municipio) se redondeara por
separado a partir de su propia agregación (como se hacía antes), el "Total
Nacional" mostrado terminaba sin coincidir con la suma de los municipios que
aparecen en la misma hoja (round(a)+round(b) != round(a+b) en general) -
confirmado con datos reales: hasta 19 unidades de diferencia en columnas de
Cuadro 3 (ganaderos). Por eso el redondeo se hace UNA sola vez, al nivel más
fino (municipio), y Departamento/Nacional se calculan como suma de esos
enteros ya redondeados - así "Total Nacional" y cada subtotal departamental
coinciden EXACTOS con la suma de sus municipios, por construcción.

Esto NO garantiza consistencia horizontal (ej. que "mujeres + hombres +
persona jurídica" sume exacto la columna "Total ganaderos" en la misma fila,
si esas 4 columnas se calcularon como agregaciones independientes) - eso
puede seguir teniendo una diferencia de ±1 unidad por fila, aceptado en
publicaciones estadísticas oficiales (redondeo independiente por columna).
"""
from __future__ import annotations

import pandas as pd

from . import catalogo_territorial

NIVEL_NACIONAL = "Nacional"
NIVEL_DEPARTAMENTO = "Departamento"
NIVEL_MUNICIPIO = "Municipio"


def generar_cuadro(
    df: pd.DataFrame,
    value_cols: list[str],
    group_extra: list[str] | None = None,
    catalogo_mun: pd.DataFrame | None = None,
    catalogo_dep: pd.DataFrame | None = None,
    columnas_totales: dict[str, list[str]] | None = None,
    grupos_redondeo_conjunto: list[list[str]] | None = None,
) -> pd.DataFrame:
    """Genera un cuadro con jerarquía Nacional -> Departamento -> Municipio.

    `grupos_redondeo_conjunto`: opcional, listas de columnas que forman una
    partición de un total (ej. los 13 tramos sexo/edad de bovinos). Cada
    grupo se redondea por municipio con `redondear_conservando_suma`, de modo
    que la suma de sus enteros sea round(suma real) - ver esa función.

    Parameters
    ----------
    df: base ya preparada (filtrada, recodificada), con columnas
        CODIGO_MUNICIPIO + `value_cols` + `group_extra`.
    value_cols: columnas numéricas a sumar.
    group_extra: columnas de categoría adicionales que se convierten en
        dimensión de fila extra (ej. ["ohOrden", "orientacionhato"]). El orden
        de la lista determina el orden de clasificación final (poner primero
        la columna *Orden numérica). Si es None, no hay desagregación extra.
    columnas_totales: opcional, `{columna_total: [columna_componente, ...]}`
        para columnas que deben sumar exacto el total de sus componentes EN
        LA MISMA FILA (ej. `{"total_ganaderos": ["natural_total", "juridica"],
        "natural_total": ["mujeres", "hombres"]}`) - ver "REDONDEO" en el
        docstring del módulo: sin esto, cada columna se redondea por separado
        y puede quedar un residuo de ±1-2 unidades entre una columna "total"
        y la suma real de sus componentes YA redondeados. Si una columna total
        depende de otra columna total (como acá), declarar la más básica
        PRIMERO - se aplican en el orden del diccionario.

    Returns
    -------
    DataFrame con columnas: NIVEL, COD_DEPARTAMENTO, DEPARTAMENTO,
    CODIGO_MUNICIPIO, MUNICIPIO, [group_extra...], [value_cols...], ya
    ordenado Nacional -> (Departamento, sus Municipios) por cada departamento.
    """
    group_extra = list(group_extra or [])
    catalogo_mun = catalogo_mun if catalogo_mun is not None else catalogo_territorial.cargar_catalogo_municipios()
    catalogo_dep = catalogo_dep if catalogo_dep is not None else catalogo_territorial.cargar_catalogo_departamentos()

    group_cols_mun = ["CODIGO_MUNICIPIO"] + group_extra
    mun_agg = df.groupby(group_cols_mun, as_index=False, dropna=False)[value_cols].sum()

    if group_extra:
        categorias = df[group_extra].drop_duplicates()
        universo_mun = catalogo_mun.merge(categorias, how="cross")
    else:
        categorias = None
        universo_mun = catalogo_mun.copy()

    mun_full = universo_mun.merge(mun_agg, on=group_cols_mun, how="left")
    mun_full[value_cols] = mun_full[value_cols].fillna(0)
    # Redondeo único, al nivel más fino - ver "REDONDEO" en el docstring del
    # módulo. Departamento/Nacional se calculan DESPUÉS de esto, como suma de
    # estos enteros, para que sean consistentes por construcción.
    redondeadas = set()
    for grupo in grupos_redondeo_conjunto or []:
        mun_full[grupo] = redondear_conservando_suma(mun_full[grupo])
        redondeadas.update(grupo)
    resto = [c for c in value_cols if c not in redondeadas]
    mun_full[resto] = mun_full[resto].round(0)

    # Consistencia horizontal: columnas "total" se recalculan como la suma de
    # sus componentes YA redondeados (en vez de quedarse con su propio valor
    # redondeado de forma independiente) - ver `columnas_totales` arriba.
    for col_total, componentes in (columnas_totales or {}).items():
        mun_full[col_total] = mun_full[componentes].sum(axis=1)

    dep_group_cols = ["COD_DEPARTAMENTO"] + group_extra
    dep_agg = mun_full.groupby(dep_group_cols, as_index=False, dropna=False)[value_cols].sum()
    universo_dep = catalogo_dep.merge(categorias, how="cross") if group_extra else catalogo_dep.copy()
    dep_full = universo_dep.merge(dep_agg, on=dep_group_cols, how="left")
    dep_full[value_cols] = dep_full[value_cols].fillna(0)

    if group_extra:
        nac_agg = mun_full.groupby(group_extra, as_index=False, dropna=False)[value_cols].sum()
        nac_full = categorias.merge(nac_agg, on=group_extra, how="left")
        nac_full[value_cols] = nac_full[value_cols].fillna(0)
    else:
        nac_full = pd.DataFrame([mun_full[value_cols].sum()])

    mun_full = mun_full.copy()
    mun_full["NIVEL"] = NIVEL_MUNICIPIO

    dep_full = dep_full.merge(catalogo_dep, on="COD_DEPARTAMENTO", how="left", suffixes=("", "_cat"))
    dep_full["NIVEL"] = NIVEL_DEPARTAMENTO
    dep_full["CODIGO_MUNICIPIO"] = ""
    dep_full["MUNICIPIO"] = ""

    nac_full["NIVEL"] = NIVEL_NACIONAL
    nac_full["COD_DEPARTAMENTO"] = "00"
    nac_full["DEPARTAMENTO"] = "Total Nacional"
    nac_full["CODIGO_MUNICIPIO"] = ""
    nac_full["MUNICIPIO"] = ""

    cols_orden = ["NIVEL", "COD_DEPARTAMENTO", "DEPARTAMENTO", "CODIGO_MUNICIPIO", "MUNICIPIO"] + group_extra + value_cols

    depmun = pd.concat([dep_full[cols_orden], mun_full[cols_orden]], ignore_index=True)
    depmun["_nivel_rank"] = (depmun["NIVEL"] == NIVEL_MUNICIPIO).astype(int)
    orden_cols = ["COD_DEPARTAMENTO", "_nivel_rank", "CODIGO_MUNICIPIO"] + group_extra
    depmun = depmun.sort_values(orden_cols).drop(columns="_nivel_rank")

    nac_full = nac_full[cols_orden]
    if group_extra:
        nac_full = nac_full.sort_values(group_extra)

    resultado = pd.concat([nac_full, depmun], ignore_index=True)
    return resultado.reset_index(drop=True)


def generar_cuadro_dedup_geografico(
    agg_nacional: pd.DataFrame,
    agg_departamento: pd.DataFrame,
    agg_municipio: pd.DataFrame,
    value_cols: list[str],
    group_extra: list[str] | None = None,
    catalogo_mun: pd.DataFrame | None = None,
    catalogo_dep: pd.DataFrame | None = None,
    columnas_totales: dict[str, list[str]] | None = None,
) -> pd.DataFrame:
    """Variante de `generar_cuadro` para columnas que cuentan GANADEROS
    (personas, que pueden tener predios en más de un municipio/departamento)
    bajo la lógica de negocio definida por el equipo temático (2026-10-27):

    - Nacional: sin cambios (sigue siendo la cifra ya validada).
    - Departamento: un ganadero con predios en varios municipios de ESE
      departamento cuenta 1 sola vez en el departamento (repartido entre
      sus municipios ahí).
    - Municipio: un ganadero cuenta 1 vez en CADA municipio donde tiene
      predio (no se reparte, aunque tenga predios en otros municipios).

    Por diseño, esto rompe las 2 invariantes verticales que garantiza
    `generar_cuadro` (depto = suma de sus municipios; nacional = suma de
    departamentos) para estas columnas específicas: un ganadero que cruza
    varios departamentos se cuenta más de una vez en la suma de
    departamentos, pero 1 sola vez a nivel nacional. Es el resultado
    esperado, no un error - ver discusión 2026-10-27.

    `agg_nacional`/`agg_departamento`/`agg_municipio`: 3 tablas YA agregadas
    a nivel municipio (mismas columnas `CODIGO_MUNICIPIO` + `group_extra` +
    `value_cols`), cada una construida sumando el peso que corresponde a su
    nivel (`peso_ganadero`/`peso_ganadero_departamento`/
    `peso_ganadero_municipio`, ver `base_maestra_c1.py`). Se le aplica
    `generar_cuadro` a cada una por separado y de cada resultado se toma
    SOLO la fila del nivel que le corresponde."""
    t_nac = generar_cuadro(agg_nacional, value_cols, group_extra, catalogo_mun, catalogo_dep, columnas_totales)
    t_dep = generar_cuadro(agg_departamento, value_cols, group_extra, catalogo_mun, catalogo_dep, columnas_totales)
    t_mun = generar_cuadro(agg_municipio, value_cols, group_extra, catalogo_mun, catalogo_dep, columnas_totales)

    filas_nac = t_nac[t_nac["NIVEL"] == NIVEL_NACIONAL]
    filas_dep = t_dep[t_dep["NIVEL"] == NIVEL_DEPARTAMENTO]
    filas_mun = t_mun[t_mun["NIVEL"] == NIVEL_MUNICIPIO]

    group_extra = list(group_extra or [])
    depmun = pd.concat([filas_dep, filas_mun], ignore_index=True)
    depmun["_nivel_rank"] = (depmun["NIVEL"] == NIVEL_MUNICIPIO).astype(int)
    orden_cols_sort = ["COD_DEPARTAMENTO", "_nivel_rank", "CODIGO_MUNICIPIO"] + group_extra
    depmun = depmun.sort_values(orden_cols_sort).drop(columns="_nivel_rank")

    resultado = pd.concat([filas_nac, depmun], ignore_index=True)
    return resultado[list(t_nac.columns)].reset_index(drop=True)


def redondear_conservando_suma(partes: pd.DataFrame) -> pd.DataFrame:
    """Redondea cada fila de `partes` a enteros cuya suma es round(suma real
    de la fila) - método del mayor residuo: se trunca cada valor y las
    unidades que faltan se asignan a los valores con mayor parte decimal.
    Ningún valor se aleja más de 1 de su valor real, y no hay negativos si la
    entrada no los tiene.

    Por qué (2026-12-10): el total calibrado de bovinos/búfalos de cada
    municipio coincide exacto con Fedegán ANTES de redondear, pero redondear
    los 13 tramos por separado dejaba el total del municipio a 1-3 animales
    de Fedegán. Con este redondeo el total queda igual a Fedegán."""
    import numpy as np

    x = partes.to_numpy(dtype=float)
    piso = np.floor(x + 1e-9)
    faltan = (np.round(x.sum(axis=1)) - piso.sum(axis=1)).astype(int)
    resto = x - piso
    # posición de cada columna en el orden descendente de su parte decimal
    orden = np.argsort(-resto, axis=1, kind="stable")
    rango = np.empty_like(orden)
    filas = np.arange(x.shape[0])[:, None]
    rango[filas, orden] = np.arange(x.shape[1])[None, :]
    piso += rango < faltan[:, None]
    return pd.DataFrame(piso, index=partes.index, columns=partes.columns)


def forzar_suma_exacta_por_nivel(tabla: pd.DataFrame, col_total: str, cols_partes: list[str]) -> None:
    """Como `forzar_suma_exacta`, pero para tablas construidas con
    `generar_cuadro_dedup_geografico`: ahí Nacional/Departamento/Municipio
    son 3 agregaciones INDEPENDIENTES (no se espera que depto = suma de sus
    municipios ni nacional = suma de departamentos, ver docstring de esa
    función), así que el ajuste de consistencia horizontal
    (`col_total` = suma de `cols_partes`) se hace POR SEPARADO dentro de
    cada nivel - nunca derivando un nivel a partir de otro."""
    for nivel in (NIVEL_NACIONAL, NIVEL_DEPARTAMENTO, NIVEL_MUNICIPIO):
        es_nivel = tabla["NIVEL"] == nivel
        sub = tabla.loc[es_nivel, [col_total] + cols_partes]
        suma = sub[cols_partes].sum(axis=1)
        idx_max = sub[cols_partes].to_numpy().argmax(axis=1)
        ajustado = sub[cols_partes].copy()
        for i, col in enumerate(cols_partes):
            filtro = idx_max == i
            ajustado.loc[filtro, col] = sub.loc[filtro, col_total] - (suma[filtro] - sub.loc[filtro, col])
        tabla.loc[es_nivel, cols_partes] = ajustado


def forzar_suma_exacta(tabla: pd.DataFrame, col_total: str, cols_partes: list[str]) -> None:
    """Ajusta IN-PLACE las columnas en `cols_partes` (de una `tabla` que ya
    pasó por `generar_cuadro`) para que su suma sea EXACTA a `tabla[col_total]`
    en cada fila (Nacional, cada Departamento, cada Municipio) - sin tocar
    `col_total` ni introducir valores negativos.

    Para cuándo usar esto: cuando `cols_partes` es una partición MUTUAMENTE
    EXCLUYENTE y EXHAUSTIVA del universo de `col_total` (todo caso cae en
    exactamente una categoría), pero `col_total` necesita quedar como un
    valor INDEPENDIENTE (ej. porque coincide con el mismo dato ya reportado,
    redondeado por separado, en otro cuadro - ver `columnas_totales` en
    `generar_cuadro` para el caso contrario, cuando SÍ conviene derivar
    `col_total` de sus componentes). Sin este ajuste, cada columna de
    `cols_partes` se redondeó de forma independiente y su suma puede quedar a
    unas pocas unidades de `col_total` (residuo de redondeo, no un error de
    datos - confirmado repetidas veces con datos reales de este proyecto,
    hasta ~0.4% en casos con muchas categorías pequeñas).

    Mecanismo: el residuo se absorbe en la categoría MÁS GRANDE DE CADA FILA
    (no siempre la misma columna a nivel nacional - en universos pequeños,
    como un municipio chico, puede dominar localmente una categoría distinta
    a la que domina a nivel nacional; fijar siempre la misma columna puede
    dar valores negativos ahí, ver docstring de
    `cuadros/inventario.generar_sistema_productivo`, donde se detectó este
    caso con datos reales). El ajuste se hace a nivel Municipio (el nivel más
    fino, mismo principio de "REDONDEO" de este módulo) y Departamento/
    Nacional se recalculan DESPUÉS como suma de esos municipios ya
    ajustados - como `col_total` y cada `cols_partes` YA eran, cada uno por
    separado, verticalmente consistentes (nacional = suma deptos = suma
    municipios, garantizado por `generar_cuadro`), el resultado del ajuste
    también lo es automáticamente (es una combinación lineal de 2 cantidades
    que ya lo son), sin necesidad de ningún paso adicional."""
    es_municipio = tabla["NIVEL"] == NIVEL_MUNICIPIO
    muni = tabla.loc[es_municipio, ["COD_DEPARTAMENTO", col_total] + cols_partes].copy()
    suma = muni[cols_partes].sum(axis=1)
    idx_max = muni[cols_partes].to_numpy().argmax(axis=1)
    for i, col in enumerate(cols_partes):
        filtro = idx_max == i
        muni.loc[filtro, col] = muni.loc[filtro, col_total] - (suma[filtro] - muni.loc[filtro, col])
    tabla.loc[es_municipio, cols_partes] = muni[cols_partes]

    dep_agg = muni.groupby("COD_DEPARTAMENTO")[cols_partes].sum()
    es_depto = tabla["NIVEL"] == NIVEL_DEPARTAMENTO
    for col in cols_partes:
        tabla.loc[es_depto, col] = tabla.loc[es_depto, "COD_DEPARTAMENTO"].map(dep_agg[col])
        tabla.loc[tabla["NIVEL"] == NIVEL_NACIONAL, col] = muni[col].sum()


def _ajustar_matriz(reales, filas: list[int], columnas: list[int]) -> list[list[int]]:
    """Matriz de enteros >= 0 lo más cercana posible (mínimos cuadrados) a
    `reales`, cuyas filas suman `filas` y cuyas columnas suman `columnas`.
    Parte del redondeo simple y corrige de a una unidad por el camino de menor
    costo (flujo de costo mínimo). Evita poner unidades donde el valor real es
    0 (combinación que no existe en los datos), salvo que no haya otra opción."""
    n, m = len(filas), len(columnas)
    if sum(filas) != sum(columnas):
        raise ValueError(f"Márgenes incompatibles: {sum(filas)} != {sum(columnas)}")
    x = [[int(round(float(v))) for v in fila] for fila in reales]
    while True:
        falta = [filas[i] - sum(x[i]) for i in range(n)]
        falta += [-(columnas[j] - sum(x[i][j] for i in range(n))) for j in range(m)]
        # Nodos 0..n-1 = filas, n..n+m-1 = columnas. Positivo = origen del
        # camino, negativo = destino. Fila->columna suma 1 en la celda;
        # columna->fila resta 1.
        if not any(falta):
            return x
        costo = [0.0 if f > 0 else float("inf") for f in falta]
        previo: list[int | None] = [None] * (n + m)
        for _ in range(n + m):
            for i in range(n):
                for j in range(m):
                    d = x[i][j] - float(reales[i][j])
                    mas = 1 + 2 * d + (1000 if float(reales[i][j]) == 0 else 0)
                    if costo[i] + mas < costo[n + j] - 1e-9:
                        costo[n + j], previo[n + j] = costo[i] + mas, i
                    if x[i][j] > 0 and costo[n + j] + 1 - 2 * d < costo[i] - 1e-9:
                        costo[i], previo[i] = costo[n + j] + 1 - 2 * d, n + j
        destino = min((k for k in range(n + m) if falta[k] < 0), key=lambda k: costo[k])
        if costo[destino] == float("inf"):
            raise ValueError("No existe un ajuste no negativo para esos márgenes")
        while previo[destino] is not None:
            origen = previo[destino]
            if origen < n:
                x[origen][destino - n] += 1
            else:
                x[destino][origen - n] -= 1
            destino = origen


def forzar_doble_margen(
    tabla: pd.DataFrame, reales: pd.DataFrame, celdas: list[list[str]], margen_filas: list[str], margen_columnas: list[str]
) -> None:
    """Ajusta IN-PLACE un cruce de 2 variables para que sume exacto en AMBOS
    sentidos: `celdas[i][j]` (nombres de columna) suma `margen_filas[i]` a lo
    largo de j y `margen_columnas[j]` a lo largo de i. Los márgenes no se
    tocan (deben sumar ya el mismo total en cada municipio).

    Complementa a `forzar_suma_exacta`, que solo garantiza un sentido.
    `reales`: tabla por CODIGO_MUNICIPIO con los valores SIN redondear.
    Se ajusta por municipio; departamento y nacional se recalculan sumando."""
    planas = [c for fila in celdas for c in fila]
    base = reales.set_index("CODIGO_MUNICIPIO")[planas]
    es_municipio = tabla["NIVEL"] == NIVEL_MUNICIPIO
    ancho = len(margen_columnas)
    nuevos = []
    for _, fila in tabla[es_municipio].iterrows():
        cod = fila["CODIGO_MUNICIPIO"]
        v = base.loc[cod].tolist() if cod in base.index else [0.0] * len(planas)
        matriz = [v[k:k + ancho] for k in range(0, len(v), ancho)]
        x = _ajustar_matriz(matriz, [int(fila[c]) for c in margen_filas], [int(fila[c]) for c in margen_columnas])
        nuevos.append([float(u) for r in x for u in r])
    muni = pd.DataFrame(nuevos, columns=planas, index=tabla.index[es_municipio])
    tabla.loc[es_municipio, planas] = muni
    por_depto = muni.groupby(tabla.loc[es_municipio, "COD_DEPARTAMENTO"]).sum()
    es_depto = tabla["NIVEL"] == NIVEL_DEPARTAMENTO
    for c in planas:
        tabla.loc[es_depto, c] = tabla.loc[es_depto, "COD_DEPARTAMENTO"].map(por_depto[c])
        tabla.loc[tabla["NIVEL"] == NIVEL_NACIONAL, c] = muni[c].sum()


def forzar_doble_margen_por_nivel(
    tabla: pd.DataFrame,
    reales_por_nivel: dict[str, pd.DataFrame],
    celdas: list[list[str]],
    margen_filas: list[str],
    margen_columnas: list[str],
) -> None:
    """Como `forzar_doble_margen`, pero para tablas de
    `generar_cuadro_dedup_geografico`, donde Nacional/Departamento/Municipio
    son 3 agregaciones INDEPENDIENTES: el cruce se ajusta por separado en
    cada fila de cada nivel (nunca se deriva un nivel sumando otro).
    `reales_por_nivel`: {"nacional"|"departamento"|"municipio": tabla por
    CODIGO_MUNICIPIO con los valores SIN redondear, sumados con el peso de
    ese nivel}. Los márgenes no se tocan (deben sumar lo mismo en cada fila)."""
    planas = [c for fila in celdas for c in fila]
    ancho = len(margen_columnas)
    base = {nivel: df.set_index("CODIGO_MUNICIPIO")[planas] for nivel, df in reales_por_nivel.items()}
    por_depto = base["departamento"].groupby(base["departamento"].index.str[:2]).sum()
    nacional = base["nacional"].sum()
    nuevos = {}
    for idx, fila in tabla.iterrows():
        nivel = fila["NIVEL"]
        if nivel == NIVEL_NACIONAL:
            v = nacional
        elif nivel == NIVEL_DEPARTAMENTO:
            cod = fila["COD_DEPARTAMENTO"]
            v = por_depto.loc[cod] if cod in por_depto.index else None
        else:
            cod = fila["CODIGO_MUNICIPIO"]
            v = base["municipio"].loc[cod] if cod in base["municipio"].index else None
        v = [0.0] * len(planas) if v is None else [float(x) for x in v.tolist()]
        matriz = [v[k:k + ancho] for k in range(0, len(v), ancho)]
        x = _ajustar_matriz(matriz, [int(fila[c]) for c in margen_filas], [int(fila[c]) for c in margen_columnas])
        nuevos[idx] = [float(u) for r in x for u in r]
    tabla.loc[list(nuevos), planas] = pd.DataFrame.from_dict(nuevos, orient="index", columns=planas)
