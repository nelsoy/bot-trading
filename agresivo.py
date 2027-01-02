"""Reglas agresivas de Acciones y Opciones, y su medición con años pasados. Solo cuentas simuladas."""
import math, time
from datetime import date
from statistics import NormalDist

import motor, opciones, repetido, torneo, trader

# 40 empresas grandes y muy negociadas. Se eligieron hoy: en años pasados eso infla los resultados.
LISTA = ("AAPL MSFT NVDA AMZN GOOGL META AVGO TSLA AMD NFLX ORCL CRM ADBE QCOM MU INTC PLTR UBER JPM BAC GS V MA C WMT COST HD MCD NKE DIS "
         "LLY UNH JNJ PFE MRK XOM CVX CAT BA GE").split()
MESES = 63  # sesiones: unos tres meses
AJUSTES = {
    "opciones": {"prudente": {"prima_pct": 20.0, "max_abiertas": 3.0, "stop_pct": 50.0, "meta_pct": 100.0, "salir_dias": 21.0, "caida_max_pct": 25.0},
                 "agresivo": {"prima_pct": 20.0, "max_abiertas": 5.0, "stop_pct": 50.0, "meta_pct": 150.0, "salir_dias": 10.0, "caida_max_pct": 50.0},
                 "trader": {"prima_pct": 20.0, "max_abiertas": 5.0, "stop_pct": 50.0, "meta_pct": 100.0, "salir_dias": 14.0, "caida_max_pct": 35.0}},
    "acciones": {"prudente": {"riesgo_pct": 1.0, "max_posicion_pct": 25.0, "max_abiertas": 4.0, "stop_atr": 3.0, "caida_max_pct": 15.0},
                 "agresivo": {"max_posicion_pct": 25.0, "max_abiertas": 4.0, "stop_atr": 3.0, "caida_max_pct": 30.0}}}
# ruptura, media, giro, días de vencimiento (mínimo, máximo, ideal) y delta (mínima, máxima, ideal)
REGLA = {"prudente": {"n": 20, "m": 50, "giro": 10, "dias": (32, 60, 45), "delta": (0.25, 0.70, 0.5)},
         "agresivo": {"n": 10, "m": 20, "giro": 5, "dias": (18, 45, 30), "delta": (0.25, 0.60, 0.4)},
         "trader": {"n": 20, "m": 50, "giro": 7, "dias": (25, 50, 38), "delta": (0.35, 0.65, 0.5)}}
NOMBRE = {"prudente": "prudente", "agresivo": "agresiva", "trader": "Trader"}
DESC_OPC = ("Agresiva. Vigila 40 empresas grandes. Compra una call cuando el cierre supera su máximo de 10 días y su media de 20, y una put cuando "
            "pierde su mínimo de 10 días y su media de 20. Elige las señales más fuertes y contratos de unos 30 días, más baratos y con más riesgo. "
            "Puede tener toda la cuenta invertida. Vende al llegar al stop o a la meta, si la acción gira o cuando quedan 10 días.")
DESC_TRA = ("Trader. Vigila 40 empresas grandes y mira la vela del último día. La vela decide el plan: una vela de fuerza busca una ruptura; un martillo, una envolvente "
            "o una estrella buscan un rebote; la salida de una vela interior busca que siga la tendencia. Solo compra si se cumplen al menos 4 de 5 confirmaciones: "
            "tendencia, nivel, volumen, RSI y mercado, según el plan. Con 5 usa el máximo por operación y con 4 usa la mitad, o un solo contrato si la mitad no alcanza. Cada plan tiene su propia meta. "
            "Vende al llegar al stop o a la meta, si la acción gira o cuando quedan 14 días.")
DESC_ACC = ("Agresiva. Cada semana ordena 40 empresas grandes por lo que subieron en tres meses y compra las más fuertes que estén sobre su media de 50, "
            "con toda la cuenta repartida entre ellas. Vende la que sale de los primeros puestos o toca el stop. Lo que compras a mano sigue la regla anterior: "
            "vende en el stop o bajo su mínimo de 10 días. No cuenta dividendos.")


LIMITE = 4.0  # % de la cuenta que se acepta perder por operación en la comparación


def parte_maxima(c):
    """% de la cuenta que puede costar una compra de opciones. Con límite de pérdida, tocar el stop no debe costar más que ese límite (0 = sin límite)."""
    p = c.get("perder_pct") or 0
    return min(c["prima_pct"], p / c["stop_pct"] * 100) if p else c["prima_pct"]


def fuerza(v):
    """Lo que subió en tres meses, o None si no tiene datos, baja o está bajo su media de 50."""
    if len(v) <= MESES:
        return None
    c = v[-1][4]
    r = c / v[-1 - MESES][4] - 1
    return r if r > 0 and c > sum(b[4] for b in v[-50:]) / 50 else None


def orden(velas):
    """Empresas de más a menos fuerte."""
    f = {s: fuerza(v) for s, v in velas.items()}
    return sorted((s for s in f if f[s] is not None), key=lambda s: -f[s])


def senal(v, r):
    """(call/put, fuerza de la ruptura en ATR) de la última vela cerrada."""
    if len(v) < 60:
        return None, 0
    c, a, b = v[-1][4], max(x[2] for x in v[-1 - r["n"]:-1]), min(x[3] for x in v[-1 - r["n"]:-1])
    m = sum(x[4] for x in v[-r["m"]:]) / r["m"]
    t = sum(max(v[i][2], v[i - 1][4]) - min(v[i][3], v[i - 1][4]) for i in range(-14, 0)) / 14 or 1
    return ("call", (c - a) / t) if c > a and c > m else ("put", (b - c) / t) if c < b and c < m else (None, 0)


# ---- medición con años pasados ----
def examen(fechas, etf, lista):
    """La regla de Acciones en las ventanas del examen repetido, con las empresas que vigila y con fondos amplios."""
    dia = lambda f: date.fromisoformat(f).toordinal() - 719163  # días desde 1970, como las fechas de Pruebas
    solo = lambda v: {dia(b[5]): b[4] / a[4] - 1 for a, b in zip(v, v[1:])}
    out, spy = {"t": time.time()}, solo(etf["SPY"])
    for k, ser in (("lista", lista), ("fondos", etf)):
        ser, base = {s: v for s, v in ser.items() if len(v) > 300}, {}
        for v in ser.values():
            for d, x in solo(v).items():
                base.setdefault(d, []).append(x)
        out[k] = {**repetido.fija(fechas, {dia(d): x for d, x in rotacion(ser)}, {d: sum(x) / len(x) for d, x in base.items()}, spy, 252), "n": len(ser)}
    return out


def rotacion(series, plazas=4, k=3.0, costo=0.0005):
    """Rendimiento diario. Decide con el cierre del último día de la semana y compra en la apertura siguiente."""
    fechas = sorted({b[5] for v in series.values() for b in v})
    idx = {s: {b[5]: i for i, b in enumerate(v)} for s, v in series.items()}
    at = {s: motor.atr(v) for s, v in series.items()}
    efe, pos, out, val0, sem = 1.0, {}, [], 1.0, None
    for d in fechas:
        s2 = date.fromisoformat(d).isocalendar()[:2]
        if s2 != sem:
            sem = s2
            vel = {s: v[max(0, idx[s][d] - 70):idx[s][d]] for s, v in series.items() if d in idx[s]}
            o = orden(vel)
            for s in [s for s in pos if d in idx[s] and s not in o[:plazas * 2]]:
                efe += pos.pop(s)[0] * series[s][idx[s][d]][1] * (1 - costo)
            val = efe + sum(p[0] * p[2] for p in pos.values())
            for s in [s for s in o if s not in pos][:max(0, plazas - len(pos))]:
                i = idx[s][d]
                a, usd = series[s][i][1], min(val / plazas, efe)
                if usd > 0 and at[s][i - 1]:
                    pos[s] = [usd * (1 - costo) / a, a - k * at[s][i - 1], a]
                    efe -= usd
        for s in list(pos):
            if d in idx[s]:
                b, p = series[s][idx[s][d]], pos[s]
                p[2] = b[4]
                if b[3] <= p[1]:
                    efe += p[0] * min(b[1], p[1]) * (1 - costo)
                    del pos[s]
        val = efe + sum(p[0] * p[2] for p in pos.values())
        out.append((d, val / val0 - 1))
        val0 = val
    return out


def con_opciones(series, perfil, mitad=0.015, prima=1.1, spy=None, perder=0, cabe=None, capital=5000):
    """Estimación: no hay precios viejos de opciones gratis, así que se calculan con Black-Scholes y la volatilidad de la acción más un 10 %, y 1.5 % de margen por lado."""
    r, c = REGLA[perfil], {**AJUSTES["opciones"][perfil], "perder_pct": perder}
    fechas = sorted({b[5] for v in series.values() for b in v})
    idx = {s: {b[5]: i for i, b in enumerate(v)} for s, v in series.items()}
    efe, pos, out, val0, ops, pend = 1.0, {}, [], 1.0, [], []
    alza = {b[5]: trader.alcista(spy[max(0, i - 49):i + 1]) for i, b in enumerate(spy or [])}
    for d in fechas:
        hoy = date.fromisoformat(d).toordinal()
        val = efe + sum(p["q"] * p["v"] * (1 - mitad) for p in pos.values())
        for f, s, t, ev in sorted(pend, key=lambda x: (-x[0], x[1])):
            if len(pos) >= c["max_abiertas"] or s in pos or d not in idx[s]:
                continue
            i = idx[s][d]
            S, x = series[s][i][1], [series[s][j][4] for j in range(i - 61, i)]
            ret = [math.log(b / a) for a, b in zip(x, x[1:])]
            iv = max(0.08, prima * math.sqrt(252 * max(sum(q * q for q in ret) / 60, sum(q * q for q in ret[-20:]) / 20)))
            T = r["dias"][2] / 365
            z = NormalDist().inv_cdf(r["delta"][2]) * (1 if t == "call" else -1)
            K = S * math.exp((0.04 + iv * iv / 2) * T - z * iv * math.sqrt(T))
            v, usd = opciones._bs(S, K, T, iv, t)[0], min(val * parte_maxima(c) / 100 * ev.get("parte", 1), efe)
            if cabe is not None and d >= fechas[-min(500, len(fechas))]:  # en la cuenta no se compran fracciones de contrato
                cabe.append(v * (1 + mitad) * 100 + 0.65 <= capital * parte_maxima(c) / 100)
            if v > 0.05 and usd > 0:
                pos[s] = {"q": usd / (v * (1 + mitad) + 0.0065), "e": v * (1 + mitad), "v": v, "K": K, "iv": iv, "vence": hoy + r["dias"][2], "t": t, "usd": usd, "vela": ev.get("vela"), "meta": ev.get("meta", c["meta_pct"]), "giro": ev.get("giro", r["giro"])}
                efe -= usd
        pend = []
        for s, v in series.items():
            if d not in idx[s] or idx[s][d] < 70:
                continue
            i = idx[s][d]
            w = v[i - 69:i + 1]
            if s in pos:
                p, q = pos[s], pos[s]["vence"] - hoy
                p["v"] = opciones._bs(v[i][4], p["K"], max(q, 0.5) / 365, p["iv"], p["t"])[0]
                g = p["v"] * (1 - mitad) / p["e"] - 1
                if q <= c["salir_dias"] or g <= -c["stop_pct"] / 100 or g >= p["meta"] / 100 or opciones.giro(w, p["t"], p["giro"]):
                    efe += p["q"] * max(0, p["v"] * (1 - mitad) - 0.0065)
                    ops.append((d, p["vela"], p["q"] * max(0, p["v"] * (1 - mitad) - 0.0065) / p["usd"] - 1))
                    del pos[s]
            elif perfil == "trader":
                ev = trader.evaluar(w, alza.get(d))
                if ev and ev["vale"]:
                    pend.append((ev["fuerza"], s, ev["tipo"], ev))
            else:
                t, f = senal(w, r)
                if t:
                    pend.append((f, s, t, {}))
        val = efe + sum(p["q"] * p["v"] * (1 - mitad) for p in pos.values())
        out.append((d, val / val0 - 1 if val0 > 0 else 0))
        val0 = val
    return out, ops


def medir(etf, lista):
    """Filas para el panel: 70 % antiguo y 30 % reciente."""
    filas, velas, spy, cabe = [], [], etf.get("SPY"), {}
    for nom, ser in (("11 fondos de bolsa", etf), ("40 empresas de hoy (inflado)", lista)):
        ser = {s: v for s, v in ser.items() if len(v) > 300}
        base = {}
        for v in ser.values():
            for a, b in zip(v, v[1:]):
                base.setdefault(b[5], []).append(b[4] / a[4] - 1)
        tra, ops = con_opciones(ser, "trader", spy=spy)
        cabe = {"agresivo": [], "trader": []}  # queda el de las 40 empresas, que son las que vigila el bot
        lim = f", límite de {LIMITE:g} % (estimado)"
        casos = [("Acciones, rotación agresiva", rotacion(ser)),
                 ("Opciones agresivas (estimado)", con_opciones(ser, "agresivo")[0]), ("Opciones agresivas" + lim, con_opciones(ser, "agresivo", perder=LIMITE, cabe=cabe["agresivo"])[0]),
                 ("Opciones Trader (estimado)", tra), ("Opciones Trader" + lim, con_opciones(ser, "trader", spy=spy, perder=LIMITE, cabe=cabe["trader"])[0]), ("Opciones prudentes (estimado)", con_opciones(ser, "prudente")[0]),
                 ("Comprar y mantener", [(d, sum(x) / len(x)) for d, x in sorted(base.items())])]
        for t, r in casos:
            r = r[70:]
            k = int(len(r) * 0.7)
            f = lambda q: {a: round(b, 2) for a, b in torneo.medir([x for _, x in q], 252).items()}
            filas.append({"grupo": nom, "nombre": t, "antes": f(r[:k]), "reciente": f(r[k:]), "desde": r[0][0], "corte": r[k][0], "hasta": r[-1][0]})
    for k in sorted({o[1] for o in ops}):  # las de las 40 empresas
        x = [o[2] for o in ops if o[1] == k]
        m = sum(x) / len(x)
        velas.append({"vela": k, "n": len(x), "aciertos": 100 * sum(q > 0 for q in x) / len(x), "media": 100 * m,
                      "error": 100 * math.sqrt(sum((q - m) ** 2 for q in x)) / len(x)})
    return filas, sorted(velas, key=lambda q: -q["media"]), {k: 100 * sum(x) / len(x) for k, x in cabe.items() if x}
