"""Examen repetido: elige una estrategia solo con el pasado, la usa los seis meses siguientes y vuelve a elegir, hasta hoy.

La idea de avanzar por ventanas viene de intelligent-trading-bot (A. Savinov); aquí está escrita desde cero y sin modelos entrenados.
Compiten solo reglas ya publicadas y la que usa hoy el bot, no las que encontró la búsqueda: esas ya vieron parte de estos años."""
import math, time

import torneo

PASADO, VENTANA, CORTA, COMPRAS = 730, 182, 60, 10  # días para la primera elección, días de cada examen, el más corto que cuenta y compras mínimas para competir


def ventanas(fechas):
    """[(primer día del examen, primer día que ya no entra)]."""
    out, d, fin = [], fechas[0] + PASADO, fechas[-1] + 1
    while fin - d >= CORTA:
        out.append((d, min(d + VENTANA, fin)))
        d += VENTANA
    return out


def pct(r):
    g = 1.0
    for x in r:
        g *= 1 + x
    return (g - 1) * 100


def elegir(cand, fechas, hasta, anual):
    """La de mejor ganancia por riesgo con los días anteriores a hasta; None si ninguna ganaba."""
    n = sum(d < hasta for d in fechas)
    mejor = None
    for k, (_, r, compras) in cand.items():
        if sum(d < hasta for d in compras) < COMPRAS:
            continue
        m = torneo.medir(r[:n], anual)
        if m["sharpe"] > 0 and m["anual_pct"] > 0 and (mejor is None or m["sharpe"] > mejor[1]["sharpe"]):
            mejor = (k, m)
    return mejor


def correr(fechas, cand, actual, mantener, anual, costo):
    """cand: {id: (nombre, rendimiento de cada día, días de compra)}; actual y mantener: rendimiento de cada día."""
    V = ventanas(fechas)
    if len(V) < 4:
        raise ValueError("todavía hay pocos años de precios para repetir el examen")
    r, act, man, dias, filas, antes = [], [], [], [], [], None
    for ini, fin in V:
        i = [j for j, d in enumerate(fechas) if ini <= d < fin]
        e = elegir(cand, fechas, ini, anual)
        x = [cand[e[0]][1][j] for j in i] if e else [0.0] * len(i)
        if (e and e[0]) != antes and x:
            x[0] = (1 + x[0]) * (1 - 2 * costo) - 1  # cambiar de estrategia también cuesta: vender lo viejo y comprar lo nuevo
        antes = e and e[0]
        a, m = [actual[j] for j in i], [mantener[j] for j in i]
        filas.append({"desde": ini * 86400, "hasta": (fin - 1) * 86400, "nombre": cand[e[0]][0] if e else None, "prometia": e and round(e[1]["anual_pct"], 2),
                      "pct": round(pct(x), 2), "actual": round(pct(a), 2), "mantener": round(pct(m), 2)})
        r, act, man, dias = r + x, act + a, man + m, dias + [fechas[j] for j in i]
    medida = {k: {q: round(z, 3) for q, z in torneo.medir(y, anual).items()} for k, y in (("repetido", r), ("actual", act), ("mantener", man))}
    gana, suerte = sum(f["pct"] > 0 for f in filas), torneo.suerte(r)
    # cada condición por separado, para poder explicar en cuál falla
    prueba = {"gana": medida["repetido"]["anual_pct"] > 0, "mejor": medida["repetido"]["sharpe"] > medida["actual"]["sharpe"],
              "parejo": gana >= math.ceil(len(filas) * 0.6), "suerte": suerte < 5}
    paso, lin = max(1, len(r) // 200), {}
    for k, y in (("repetido", r), ("actual", act), ("mantener", man)):
        g, lin[k] = 100.0, [[dias[0] * 86400, 100.0]]
        for j, x in enumerate(y):
            g *= 1 + x
            if j % paso == 0 and j or j == len(y) - 1:
                lin[k].append([dias[j] * 86400, round(g, 2)])
    pro = [f["prometia"] for f in filas if f["prometia"] is not None]
    return {"t": time.time(), "filas": filas, "medida": medida, "ganadas": gana, "suerte": round(suerte, 1), "prueba": prueba, "pasa": all(prueba.values()),
            "lineas": lin, "prometia": round(sum(pro) / len(pro), 2) if pro else None, "compiten": len(cand)}
