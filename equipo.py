"""Equipo de trading: las reglas de las skills «trader» del usuario, seguidas solas y en simulado. No envía órdenes.

1. Escáner: antes de abrir busca, entre las empresas de la lista, cierres que rompen el máximo de 20 días, banderas, vueltas sobre la media de 20 y rebotes.
2. Entrada: la primera vela de 5 minutos que cierra sobre el máximo de los primeros 15 minutos, de 9:45 a 15:30. Solo compra.
3. Salida: stop en la mitad de ese rango, meta de dos veces el riesgo y todo cerrado a las 15:55.
4. Tamaño: pierde como mucho 1 % en el stop, no pone más del 75 % en una empresa y guarda 10 % en efectivo.
5. Límites: tres operaciones al día y 3 % de riesgo diario. Si coinciden varias, va primero la más negociada.
Las skills compran acciones enteras; con $100 no se podría, así que aquí usa fracciones."""
import time
from datetime import datetime, timedelta, timezone

import intradia
from agresivo import LISTA
from apertura import resumen

TITULO, MARCO, ANOS, DESDE = "Equipo de trading: tus skills, en automático", "5Min", 3, 570
COSTO, MAX_PERDIDA, MAX_DIA, MAX_OPS, MAX_POSICION, EFECTIVO, MINIMO, META = 0.0003, 0.01, 0.03, 3, 0.75, 0.10, 0.05, 2.0
CIERRES = 31  # los que mira el escáner


def senal(c):
    """Lo que ve el escáner en los cierres diarios anteriores, o None."""
    if len(c) < CIERRES:
        return None
    c = c[-CIERRES:]

    def rsi(x):
        d = [b - a for a, b in zip(x, x[1:])]
        g, p = sum(max(q, 0) for q in d[:14]) / 14, sum(max(-q, 0) for q in d[:14]) / 14
        for q in d[14:]:
            g, p = (g * 13 + max(q, 0)) / 14, (p * 13 + max(-q, 0)) / 14
        return 100 * g / (g + p) if g + p else 50
    if c[-1] > max(c[-21:-1]):
        return "máximo de 20 días"
    if c[-6] > c[-16] * 1.10 and max(c[-5:]) <= min(c[-5:]) * 1.05:
        return "bandera"
    if c[-2] < sum(c[-21:-1]) / 20 and c[-1] > sum(c[-20:]) / 20:
        return "vuelve sobre su media"
    if rsi(c) < 30:
        return "muy vendida"
    if rsi(c[:-1]) < 30 and c[-1] > c[-2]:
        return "rebote"
    return None


def entrada(v, costo=COSTO):
    """La compra de un día en una empresa. v: (minuto, a, m, n, c, volumen)."""
    if [b[0] for b in v[:3]] != [570, 575, 580] or sum(b[5] for b in v if b[0] >= 780) < 0.05 * sum(b[5] for b in v):
        return None  # falta el rango, o la bolsa cerró a la 1
    alto, bajo = max(b[2] for b in v[:3]), min(b[3] for b in v[:3])
    i = next((k for k in range(3, len(v) - 1) if v[k][4] > alto), None)
    if i is None or v[i][0] > 925:
        return None
    c, stop, p = v[i][4], (alto + bajo) / 2, v[i + 1][1]  # compra en la apertura de la vela siguiente
    meta, riesgo = c + META * (c - stop), p - stop
    if riesgo < 0.0005 * p or meta - p < riesgo:  # stop demasiado corto, o el precio ya corrió
        return None
    for m, o, h, l, x in (b[:5] for b in v[i + 1:]):
        if l <= stop:  # si la misma vela toca los dos, cuenta el stop
            x = min(o, stop)
            break
        if h >= meta:
            x = meta
            break
        if m >= 950:
            break
    return {"r": (x - p - costo * (x + p)) / riesgo, "riesgo": riesgo / p, "lado": 1, "entra": v[i + 1][0], "sale": m + 5, "p": p, "x": x, "orden": sum(b[4] * b[5] for b in v[:i + 1])}


def candidatas(sim, filas, costo=COSTO, desde=""):
    """{día: compra posible}; solo usa cierres de días anteriores."""
    ses, cierres, out = intradia.sesiones(filas, DESDE, True), [], {}
    for f in sorted(ses):
        s = senal(cierres) if f > desde else None
        x = s and entrada(ses[f], costo)
        if x:
            out[f] = {**x, "sim": sim, "senal": s}
        cierres.append(ses[f][-1][4])
    return out


def cartera(cand):
    """Las operaciones del día tras pasar por el tamaño y los límites. f: parte de la cuenta que pone en cada una."""
    ops, gastado = [], 0.0
    for x in sorted(cand, key=lambda x: (x["entra"], -x["orden"])):
        if len(ops) == MAX_OPS:
            break
        libre = 1 - EFECTIVO - sum(o["f"] for o in ops if o["sale"] > x["entra"])
        f = min(MAX_PERDIDA / x["riesgo"], MAX_POSICION, libre)
        if f < MINIMO or gastado + f * x["riesgo"] > MAX_DIA + 1e-9:
            continue
        gastado += f * x["riesgo"]
        ops.append({**x, "f": f})
    return ops


def dia(cands, f):
    return cartera([c[f] for c in cands if f in c])


def practica(api, desde, hasta, fin):
    """[(día, operaciones)] de los días ya cerrados después de desde."""
    ini = datetime.fromisoformat(desde).replace(tzinfo=timezone.utc) - timedelta(days=55)
    cands, fechas = [], set()
    for s in LISTA:
        filas = intradia.descargar(api, s, MARCO, ini, fin)
        cands.append(candidatas(s, filas, desde=desde))
        fechas |= {b[0][:10] for b in filas if desde < b[0][:10] <= hasta}
    return [(f, dia(cands, f)) for f in sorted(fechas)]


def _medida(d):
    """d: operaciones de cada día. La cuenta usa el tamaño real de cada una, no 1 % fijo."""
    m, k, pico, caida = resumen([x["r"] for ops in d for x in ops]), 1.0, 1.0, 0.0
    for ops in d:
        k *= 1 + sum(x["f"] * x["riesgo"] * x["r"] for x in ops)
        pico = max(pico, k)
        caida = max(caida, 1 - k / pico)
    return {**m, "cuenta_pct": (k - 1) * 100, "caida_pct": caida * 100} if m["n"] else m


def probar(api, avance):
    fin = datetime.now(timezone.utc) - timedelta(minutes=20)
    ini, con, sin, fechas = fin - timedelta(days=365 * ANOS), [], [], set()
    for k, s in enumerate(LISTA):
        filas = intradia.descargar(api, s, MARCO, ini, fin, lambda f: avance((k + f) / len(LISTA)))
        con.append(candidatas(s, filas))
        sin.append(candidatas(s, filas, 0))
        fechas |= {b[0][:10] for b in filas}
    fechas = sorted(fechas)[CIERRES:]
    corte, out = fechas[int(len(fechas) * 0.7)], []
    for nom, c in (("con costos", con), ("sin costos", sin)):
        d = {f: dia(c, f) for f in fechas}
        out.append({"sim": f"{len(LISTA)} empresas", "caso": nom, "dias": len(fechas), "todo": _medida(list(d.values())), "antes": _medida([d[f] for f in fechas if f < corte]), "reciente": _medida([d[f] for f in fechas if f >= corte])})
    return {"t": time.time(), "filas": out, "desde": fechas[0], "corte": corte, "hasta": fechas[-1]}
