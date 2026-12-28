"""Torneo de estrategias conocidas, con datos pasados. Solo mide: el bot no opera con esto.

Las reglas están escritas desde cero a partir de ideas publicadas, con los valores que ya proponían sus autores (sin ajustarlos):
tendencia combinada y tamaño por volatilidad (pysystemtrade, R. Carver); Tortugas, Donchian y RSI de 2 días (ejemplos de Jesse);
Supertrend (freqtrade-strategies); cruce MACD (quant-trading). La ganadora se elige con el 70 % antiguo y se examina con el 30 % reciente."""
import math, random

DIAS = 2900
CRIPTO = ["BTC-USD", "ETH-USD", "SOL-USD", "LTC-USD", "LINK-USD", "ADA-USD", "DOGE-USD", "AVAX-USD"]
BOLSA = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "GLD", "XLE", "XLF", "XLK", "XLV"]  # fondos amplios: elegir hoy a las empresas ganadoras sería trampa
CALOR = 260


def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v - (x[i - n] if i >= n else 0)
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(x, n):
    out, e, k = [], None, 2 / (n + 1)
    for v in x:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def atr(v, n):
    out, a = [], None
    for i, b in enumerate(v):
        pc = v[i - 1][4] if i else b[1]
        r = max(b[2] - b[3], abs(b[2] - pc), abs(b[3] - pc))
        a = r if a is None else (a * (n - 1) + r) / n
        out.append(a)
    return out


def canal(v, n, col, f):
    """Máximo o mínimo de las n velas anteriores (sin contar la actual)."""
    return [f(b[col] for b in v[i - n:i]) if i >= n else None for i in range(len(v))]


def estados(n, entra, sale):
    out, dentro = [], False
    for i in range(n):
        dentro = not sale(i) if dentro else bool(entra(i)) and not sale(i)
        out.append(1.0 if dentro else 0.0)
    return out


def ruptura(v, ent, sal, media, n_atr=0, k_atr=0):
    c, hi, lo = [b[4] for b in v], canal(v, ent, 2, max), canal(v, sal, 3, min)
    m, a = sma(c, media) if media else None, atr(v, n_atr) if n_atr else None
    out, stop, dentro = [], 0, False
    for i in range(len(v)):
        if dentro and (c[i] < lo[i] or c[i] <= stop):
            dentro = False
        elif not dentro and hi[i] is not None and lo[i] is not None and c[i] > hi[i] and (not m or m[i] is not None and c[i] > m[i]):
            dentro, stop = True, c[i] - k_atr * a[i] if a else 0
        out.append(1.0 if dentro else 0.0)
    return out


def tendencia_combinada(v, anual, objetivo):
    """Tres medias y tres rupturas a distintas velocidades; pesa más cuanto más coinciden y menos cuando el precio se agita."""
    c = [b[4] for b in v]
    dif = [0.0] + [c[i] - c[i - 1] for i in range(1, len(c))]
    var, sig = None, []
    for i, x in enumerate(dif):
        var = x * x if var is None else var + 2 / 36 * (x * x - var)
        sig.append(math.sqrt(var) or 1e-12)
    pron = []
    for r, l, esc in ((16, 64, 3.75), (32, 128, 2.65), (64, 256, 1.91)):
        a, b = ema(c, r), ema(c, l)
        pron.append([(a[i] - b[i]) / sig[i] * esc for i in range(len(c))])
    for n, esc in ((40, 0.70), (80, 0.73), (160, 0.74)):
        x = []
        for i in range(len(c)):
            w = c[max(0, i - n + 1):i + 1]
            mx, mn = max(w), min(w)
            x.append(40 * (c[i] - (mx + mn) / 2) / (mx - mn) if mx > mn else 0)
        pron.append([y * esc for y in ema(x, n // 4)])
    out, w = [], 0.0
    for i in range(len(c)):
        f = sum(max(-20, min(20, p[i])) for p in pron) / len(pron) * 1.25
        f = max(0, min(20, f))
        meta = min(1.0, f / 10 * objetivo / (sig[i] / c[i] * math.sqrt(anual)))
        if abs(meta - w) > 0.10 or meta == 0:  # no mover por cambios pequeños: ahorra comisiones
            w = meta
        out.append(w)
    return out


def supertrend(v, n=10, k=3):
    a, out, sube, inf, sup = atr(v, n), [], True, None, None
    for i, b in enumerate(v):
        m, c = (b[2] + b[3]) / 2, b[4]
        ni, ns = m - k * a[i], m + k * a[i]
        if i:
            pc = v[i - 1][4]
            ni, ns = (max(ni, inf) if pc > inf else ni), (min(ns, sup) if pc < sup else ns)
            sube = c > sup if not sube else c >= inf
        inf, sup = ni, ns
        out.append(1.0 if sube else 0.0)
    return out


def rsi2(v):
    c = [b[4] for b in v]
    g = p = 0.0
    r = []
    for i in range(len(c)):
        d = c[i] - c[i - 1] if i else 0
        g, p = (g + max(d, 0)) / 2, (p + max(-d, 0)) / 2
        r.append(100 * g / (g + p) if g + p else 50)
    larga, corta = sma(c, 200), sma(c, 5)
    return estados(len(c), lambda i: larga[i] is not None and c[i] > larga[i] and r[i] <= 10, lambda i: corta[i] is not None and c[i] > corta[i])


def macd(v):
    c = [b[4] for b in v]
    a, b = ema(c, 12), ema(c, 26)
    m = [x - y for x, y in zip(a, b)]
    s = ema(m, 9)
    return [1.0 if m[i] > s[i] else 0.0 for i in range(len(c))]


def reglas(anual, objetivo):
    def filtro200(v):
        c = [b[4] for b in v]
        m = sma(c, 200)
        return [1.0 if m[i] is not None and c[i] > m[i] else 0.0 for i in range(len(c))]

    def impulso(v):
        c = [b[4] for b in v]
        n = 365 if anual == 365 else 252
        return [1.0 if i >= n and c[i] > c[i - n] else 0.0 for i in range(len(c))]
    return {
        "combinada": ("Tendencia combinada con tamaño por volatilidad", "pysystemtrade", lambda v: tendencia_combinada(v, anual, objetivo)),
        "tortugas": ("Tortugas 55/20", "Jesse", lambda v: ruptura(v, 55, 20, 0, 20, 2)),
        "donchian": ("Donchian 20 con media de 200", "Jesse", lambda v: ruptura(v, 20, 20, 200)),
        "filtro200": ("Dentro solo sobre la media de 200", "awesome-systematic-trading", filtro200),
        "impulso": ("Impulso de 12 meses", "awesome-systematic-trading", impulso),
        "supertrend": ("Supertrend 10/3", "freqtrade-strategies", supertrend),
        "macd": ("Cruce MACD 12/26/9", "quant-trading", macd),
        "rsi2": ("Rebote RSI de 2 días", "Jesse", rsi2),
    }


def rendir(v, w, costo):
    """{día: rendimiento}. El peso decidido al cierre se aplica en la apertura siguiente; paga costo por lo que cambia."""
    out, cambios = {}, 0
    for i in range(1, len(v)):
        viejo, nuevo = w[i - 2] if i >= 2 else 0.0, w[i - 1]
        g = 1 + viejo * (v[i][1] / v[i - 1][4] - 1)
        g *= 1 - costo * abs(nuevo - viejo)
        g *= 1 + nuevo * (v[i][4] / v[i][1] - 1)
        cambios += viejo == 0 and nuevo > 0
        d = v[i][0] // 86400
        out[d] = (1 + out.get(d, 0.0)) * g - 1
    return out, cambios


def diarias(v6):
    dias = {}
    for b in v6:
        dias.setdefault(b[0] // 86400, []).append(b)
    return [[d * 86400, x[0][1], max(b[2] for b in x), min(b[3] for b in x), x[-1][4]] for d, x in sorted(dias.items()) if len(x) == 4]


def medir(r, anual):
    k = pico = 1.0
    caida = 0.0
    for x in r:
        k *= 1 + x
        pico = max(pico, k)
        caida = max(caida, 1 - k / pico)
    m = sum(r) / len(r)
    s = math.sqrt(sum((x - m) ** 2 for x in r) / len(r))
    return {"anual_pct": (k ** (anual / len(r)) - 1) * 100 if k > 0 else -100.0, "caida_pct": caida * 100, "sharpe": m / s * math.sqrt(anual) if s else 0.0}


def suerte(r, n=1000, bloque=20):
    """% de historias barajadas por bloques en que la ventaja media no pasa de cero."""
    z, L, malos = random.Random(7), len(r), 0
    ac = [0.0]
    for x in r + r[:bloque]:
        ac.append(ac[-1] + x)
    for _ in range(n):
        s = 0.0
        for _ in range(L // bloque):
            j = z.randrange(L)
            s += ac[j + bloque] - ac[j]
        malos += s <= 0
    return 100 * malos / n


def grupo(nombre, series, actual, anual, objetivo, costo):
    """series: {símbolo: velas diarias}; actual: {símbolo: rendimientos diarios de la regla que usa hoy el bot}."""
    todas = {k: (n, o, {s: rendir(v, f(v), costo) for s, v in series.items()}) for k, (n, o, f) in reglas(anual, objetivo).items()}
    todas["actual"] = ("La que usa hoy el bot", "", actual)
    todas["mantener"] = ("Comprar y no vender", "", {s: rendir(v, [1.0] * len(v), costo) for s, v in series.items()})
    vale = {s: {b[0] // 86400 for b in v[CALOR:]} for s, v in series.items()}
    fechas = sorted(set().union(*vale.values()))
    if len(fechas) < 700:
        raise ValueError(f"hay pocos datos de {nombre}")
    corte, filas, serie = int(len(fechas) * 0.7), [], {}
    for k, (n, o, r) in todas.items():
        x = []
        for d in fechas:  # reparto igual entre lo que ya cotizaba ese día
            y = [r[s][0].get(d, 0.0) for s in series if d in vale[s]]
            x.append(sum(y) / len(y))
        serie[k] = x
        filas.append({"id": k, "nombre": n, "origen": o, "exploracion": medir(x[:corte], anual), "examen": medir(x[corte:], anual),
                      "compras": sum(z[1] for z in r.values())})
    gana = max((f for f in filas if f["id"] not in ("actual", "mantener")), key=lambda f: f["exploracion"]["sharpe"])
    act = next(f for f in filas if f["id"] == "actual")
    a, b = serie[gana["id"]][corte:], serie["actual"][corte:]
    s1 = suerte(a)
    # misma volatilidad para las dos: así no gana solo por arriesgar más
    va, vb = [math.sqrt(sum(q * q for q in y) / len(y)) or 1 for y in (a, b)]
    s2 = suerte([p / va - q / vb for p, q in zip(a, b)])
    ok = gana["examen"]["anual_pct"] > 0 and gana["examen"]["sharpe"] > act["examen"]["sharpe"] and s1 < 5
    return {"nombre": nombre, "filas": sorted(filas, key=lambda f: -f["exploracion"]["sharpe"]), "elegida": gana["id"], "pasa": ok, "suerte": s1, "mejor_que_actual": 100 - s2,
            "desde": fechas[0] * 86400, "corte": fechas[corte] * 86400, "hasta": fechas[-1] * 86400, "simbolos": list(series)}
