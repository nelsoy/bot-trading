"""Indicadores, estrategias, límites de riesgo y pruebas con datos pasados.
Vela = [inicio_unix, apertura, maximo, minimo, cierre, volumen]"""
import random

MARCOS = {"1h": 3600, "6h": 21600, "1d": 86400}
CALENTAMIENTO = 210  # velas que necesitan los indicadores antes de operar

ESTRATEGIAS = {
    "tendencia": ("Ruptura de tendencia", "Compra al superar el máximo de 48 velas con el precio sobre la media de 200. Vende al perder el mínimo de 24 velas."),
    "cruce": ("Cruce de medias 9/21", "Compra cuando la media de 9 cruza sobre la de 21. Vende cuando cruza por debajo."),
    "rebote": ("Rebote", "Compra una caída fuerte (RSI menor de 30) dentro de una subida larga. Vende cuando el RSI pasa de 55."),
}


def ema(v, n):
    k, out, e = 2 / (n + 1), [], None
    for x in v:
        e = x if e is None else x * k + e * (1 - k)
        out.append(e)
    return out


def sma(v, n):
    out, s = [], 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n:
            s -= v[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def rsi(c, n=14):
    out, g, p = [None] * len(c), 0.0, 0.0
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        up, dn = max(d, 0), max(-d, 0)
        if i <= n:
            g += up / n
            p += dn / n
        else:
            g = (g * (n - 1) + up) / n
            p = (p * (n - 1) + dn) / n
        if i >= n:
            out[i] = 50.0 if g + p == 0 else 100 * g / (g + p)
    return out


def atr(velas, n=14):
    out, a = [], None
    for i, v in enumerate(velas):
        pc = velas[i - 1][4] if i else v[1]
        tr = max(v[2] - v[3], abs(v[2] - pc), abs(v[3] - pc))
        a = tr if a is None else (a * (n - 1) + tr) / n
        out.append(a)
    return out


def agrupar(velas, seg):
    """Une velas de 1 h en velas más largas (alineadas a UTC)."""
    if seg == 3600:
        return velas
    out = []
    for v in velas:
        b = v[0] - v[0] % seg
        if out and out[-1][0] == b:
            u = out[-1]
            u[2], u[3], u[4], u[5] = max(u[2], v[2]), min(u[3], v[3]), v[4], u[5] + v[5]
        else:
            out.append([b] + list(v[1:]))
    return out


def senales(nombre, velas):
    """Listas (comprar, vender, atr). La posición i solo usa velas hasta i."""
    c = [v[4] for v in velas]
    n = len(c)
    comprar, vender = [False] * n, [False] * n
    if nombre == "tendencia":
        m = ema(c, 200)
        for i in range(48, n):
            comprar[i] = c[i] > max(v[2] for v in velas[i - 48:i]) and c[i] > m[i]
            vender[i] = c[i] < min(v[3] for v in velas[i - 24:i])
    elif nombre == "cruce":
        a, b = sma(c, 9), sma(c, 21)
        for i in range(21, n):
            comprar[i] = a[i] > b[i] and a[i - 1] <= b[i - 1]
            vender[i] = a[i] < b[i]
    elif nombre == "rebote":
        r, m = rsi(c), ema(c, 200)
        for i in range(15, n):
            comprar[i] = r[i] < 30 and c[i] > m[i]
            vender[i] = r[i] > 55
    else:
        raise ValueError("estrategia desconocida")
    return comprar, vender, atr(velas)


def lineas(nombre, velas):
    """Líneas para el gráfico y explicación de lo que falta para comprar."""
    c = [v[4] for v in velas]
    n, x = len(c), c[-1]
    def falta(nivel):
        return f"falta {(nivel / x - 1) * 100:.1f} %" if nivel >= x else "cumplido"
    if nombre == "tendencia":
        alto = [max(v[2] for v in velas[i - 48:i]) if i >= 48 else None for i in range(n)]
        bajo = [min(v[3] for v in velas[i - 24:i]) if i >= 24 else None for i in range(n)]
        m = ema(c, 200)
        a = max(v[2] for v in velas[-48:])
        return [["Media 200", m], ["Nivel de compra", alto], ["Nivel de venta", bajo]], [
            f"Cerrar sobre {a:,.2f}: {falta(a)}", f"Cerrar sobre la media de 200 ({m[-1]:,.2f}): {falta(m[-1])}"]
    if nombre == "cruce":
        a, b = sma(c, 9), sma(c, 21)
        est = "la media de 9 ya está arriba; debe bajar y volver a cruzar" if a[-1] > b[-1] else \
            f"la media de 9 está {(b[-1] / a[-1] - 1) * 100:.1f} % por debajo de la de 21"
        return [["Media 9", a], ["Media 21", b]], ["Cruce hacia arriba: " + est]
    m, q = ema(c, 200), rsi(c)[-1]
    return [["Media 200", m]], [f"RSI menor de 30: ahora está en {q:.0f}",
                                f"Precio sobre la media de 200 ({m[-1]:,.2f}): {'cumplido' if x > m[-1] else 'no cumplido'}"]


MINIMO = 5.0  # dólares: compra más pequeña que se simula


def tamano(capital, efectivo, precio, stop, cfg):
    """Dólares a comprar: arriesga riesgo_pct del capital hasta el stop, con tope por posición."""
    dist = (precio - stop) / precio
    if dist <= 0:
        return 0.0
    usd = capital * cfg["riesgo_pct"] / 100 / dist
    return max(0.0, min(usd, capital * cfg["max_posicion_pct"] / 100,
                        efectivo / (1 + cfg["comision_pct"] / 100)))


def probar(velas, sen, cfg, ini, fin):
    """Señal al cierre de una vela; compra o venta en la apertura de la siguiente."""
    comprar, vender, at = sen
    com, des = cfg["comision_pct"] / 100, cfg["deslizamiento_pct"] / 100
    efectivo, pos, ops = cfg["capital"], None, []
    curva, pico, caida, comis = [], efectivo, 0.0, 0.0

    def cerrar(precio, t, motivo):
        nonlocal efectivo, pos, comis
        bruto = pos["cant"] * precio
        f = bruto * com
        efectivo += bruto - f
        comis += f
        ops.append({"neto": bruto - f - pos["costo"], "entrada": pos["t"], "salida": t, "motivo": motivo})
        pos = None

    for i in range(max(ini, 1), fin):
        t, o, h, l, c, _ = velas[i]
        if i > ini:
            if pos and vender[i - 1]:
                cerrar(o * (1 - des), t, "señal")
            elif not pos and comprar[i - 1] and not vender[i - 1]:
                p = o * (1 + des)
                stop = p - cfg["stop_atr"] * at[i - 1]
                usd = tamano(efectivo, efectivo, p, stop, cfg) if stop > 0 else 0
                if usd >= MINIMO:
                    f = usd * com
                    efectivo -= usd + f
                    comis += f
                    pos = {"cant": usd / p, "costo": usd + f, "stop": stop, "t": t}
        if pos and l <= pos["stop"]:
            cerrar(min(o, pos["stop"]) * (1 - des), t, "stop")
        val = efectivo + (pos["cant"] * c if pos else 0)
        pico = max(pico, val)
        caida = max(caida, (pico - val) / pico * 100)
        curva.append((t, val))
    if pos:
        cerrar(velas[fin - 1][4] * (1 - des), velas[fin - 1][0], "fin de la prueba")
        curva[-1] = (curva[-1][0], efectivo)
        caida = max(caida, (pico - efectivo) / pico * 100)
    return {"final": efectivo, "ops": ops, "curva": curva, "caida": caida, "comisiones": comis}


def _resumen(partes, cfg):
    """Une los pares: cada uno arranca con el mismo capital."""
    ops = [o for p in partes for o in p["ops"]]
    gan = sum(o["neto"] for o in ops if o["neto"] > 0)
    per = -sum(o["neto"] for o in ops if o["neto"] < 0)
    k = cfg["capital"]
    # caída de la cartera conjunta
    por_t = {}
    for j, p in enumerate(partes):
        for t, v in p["curva"]:
            por_t.setdefault(t, {})[j] = v
    ult, pico, caida, curva = [k] * len(partes), k, 0.0, []
    for t in sorted(por_t):
        for j, v in por_t[t].items():
            ult[j] = v
        m = sum(ult) / len(ult)
        pico = max(pico, m)
        caida = max(caida, (pico - m) / pico * 100)
        curva.append([t, round(m, 2)])
    return {
        "neto_pct": (sum(p["final"] for p in partes) / len(partes) / k - 1) * 100,
        "ops": len(ops),
        "aciertos_pct": 100 * sum(o["neto"] > 0 for o in ops) / len(ops) if ops else None,
        "factor": gan / per if per else None,
        "caida_pct": caida,
        "comisiones_pct": sum(p["comisiones"] for p in partes) / len(partes) / k * 100,
        "curva": curva[::max(1, len(curva) // 150)],
        "_netos": [o["neto"] for o in ops],
    }


def azar(netos, veces=2000):
    """Remuestrea las operaciones: % de veces que el conjunto termina perdiendo."""
    if len(netos) < 5:
        return None
    r = random.Random(7)
    return 100 * sum(sum(r.choices(netos, k=len(netos))) <= 0 for _ in range(veces)) / veces


def laboratorio(series, cfg, marcos=("1h", "6h")):
    """series: {par: velas de 1 h}. 70 % para explorar y 30 % final como examen."""
    filas = []
    for marco in marcos:
        datos = {p: agrupar(v, MARCOS[marco]) for p, v in series.items()}
        datos = {p: v for p, v in datos.items() if len(v) > CALENTAMIENTO + 100}
        if not datos:
            continue
        for nombre in ESTRATEGIAS:
            ex, fi = [], []
            for v in datos.values():
                s = senales(nombre, v)
                corte = CALENTAMIENTO + int((len(v) - CALENTAMIENTO) * 0.7)
                ex.append(probar(v, s, cfg, CALENTAMIENTO, corte))
                fi.append(probar(v, s, cfg, corte, len(v)))
            a, b = _resumen(ex, cfg), _resumen(fi, cfg)
            mc = azar(b.pop("_netos"))
            a.pop("_netos")
            hold = []
            for v in datos.values():
                corte = CALENTAMIENTO + int((len(v) - CALENTAMIENTO) * 0.7)
                hold.append((v[-1][4] / v[corte][1] - 1) * 100)
            if b["ops"] < 20:
                ver, por = "pocos", "Menos de 20 operaciones en el examen: no alcanza para concluir."
            elif b["neto_pct"] > 0 and a["neto_pct"] > 0 and (mc is None or mc < 20):
                ver, por = "pasa", "Ganó en las dos partes y no parece solo suerte. Aun así, falta verla en vivo simulado."
            else:
                m = []
                if a["neto_pct"] <= 0:
                    m.append("perdió en la exploración")
                if b["neto_pct"] <= 0:
                    m.append("perdió en el examen")
                if not m:
                    m.append("la ganancia puede ser suerte")
                ver, por = "no", (" y ".join(m)).capitalize() + "."
            filas.append({"estrategia": nombre, "marco": marco, "exploracion": a, "examen": b,
                          "azar_pct": mc, "mantener_pct": sum(hold) / len(hold), "veredicto": ver, "razon": por})
    return filas
