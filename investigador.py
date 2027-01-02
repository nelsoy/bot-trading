"""Pruebas con datos históricos, aparte de las cuentas simuladas. Prueba variantes sin parar y descarta las que solo tuvieron suerte.

Cada mercado se parte por fechas: búsqueda (60 %), validación (20 %) y examen (20 %). El examen se abre solo para unas pocas
finalistas y, cuantas más se abren, más difícil es aprobar. Después, cada finalista queda congelada y se sigue con precios nuevos."""
import csv, hashlib, json, math, os, random, threading, time, traceback
from datetime import datetime

import agresivo, apertura, datos, dosvelas, equipo, intradia, motor, noche, orb, oro, rango_ny, repetido, ruido, salidas, torneo, vela, volumen

RONDA, SEMANA = 250, 7 * 86400
CALOR = 260  # días de precios que cada activo necesita antes de contar
ESPACIO = {
    "ruptura": {"ent": [20, 30, 40, 48, 55, 80, 120, 160, 200], "sal": [10, 15, 20, 24, 40, 60, 80], "media": [0, 50, 100, 200, 400], "k": [0, 2, 3, 4, 6]},
    "cruce": {"r": [5, 10, 20, 30, 50], "x": [2, 3, 4, 6]},
    "supertrend": {"n": [7, 10, 14, 20, 30], "k": [2, 3, 4, 5, 6]},
    "impulso": {"n": [20, 40, 60, 90, 120, 180, 250]},
    "bandas": {"n": [20, 35, 50, 100], "k": [1, 1.5, 2, 2.5]},
    "rebote": {"n": [2, 3, 5, 14], "bajo": [5, 10, 20, 30], "sale": [5, 10, 20], "media": [100, 200]},
    "maxayer": {"n": [2, 3, 4], "bajo": [5, 10, 15, 20], "media": [0, 100, 200]},
    "triple": {"n": [4, 5, 7], "bajo": [25, 30, 35, 40], "sale": [50, 60], "media": [100, 200]},
    "apreton": {"n": [15, 20, 30, 50], "kc": [1, 1.5, 2], "sale": [10, 20, 30]},
    "hueco": {"k": [0.8, 1.2, 1.6, 2], "meta": [1.5, 2, 3], "media": [0, 50, 200]},
    "triangulo": {"n": [15, 24, 36, 60], "sale": [10, 20, 30]},
    "macd": {"r": [8, 12, 19], "l": [21, 26, 39], "media": [50, 100, 200]},
    "bloque": {"k": [1.5, 2, 3, 4], "meta": [1.5, 2, 3], "media": [0, 50, 200]},
    "meridian": {"n": [4, 6, 8, 12, 20], "ent": [0.5, 1, 1.5], "media": [0, 50, 100, 200], "stop": [0, 8, 12]},
    "retroceso": {"n": [10, 20, 50], "k": [1, 2, 3], "media": [100, 200]},
    "contraccion": {"n": [5, 10, 15], "ancho": [2.5, 3.5, 4.5], "cerca": [5, 10, 20], "k": [2, 3, 4]},
    "rotacion": {"n": [60, 90, 120, 180, 250], "top": [1, 2, 3, 4]},
}
INTRADIA = {"vela": vela, "oro": oro, "volumen": volumen, "orb": orb, "dosvelas": dosvelas, "noche": noche.TODAS, "noche_roja": noche.ROJAS, "equipo": equipo}  # estrategias de un día sacadas de videos
SOLO = {"rotacion": "Bolsa"}  # familias que solo se prueban en un mercado
COMUN = {"vol": [0, 15, 25, 40], "reg": [0, 1]}
ACTUAL = {"Cripto": {"fam": "ruptura", "marco": "6h", "ent": 48, "sal": 24, "media": 200, "k": 3, "vol": 0, "reg": 0},
          "Bolsa": {"fam": "ruptura", "marco": "1d", "ent": 20, "sal": 10, "media": 50, "k": 3, "vol": 0, "reg": 0}}
# reglas conocidas de los repositorios de GitHub revisados: la búsqueda arranca por ellas y las va variando
SEMILLAS = [{"fam": "ruptura", "ent": 20, "sal": 10, "media": 0, "k": 2}, {"fam": "ruptura", "ent": 55, "sal": 20, "media": 0, "k": 2},
            {"fam": "cruce", "r": 50, "x": 4}, {"fam": "cruce", "r": 20, "x": 4}, {"fam": "supertrend", "n": 10, "k": 3}, {"fam": "impulso", "n": 250},
            {"fam": "impulso", "n": 90}, {"fam": "bandas", "n": 20, "k": 2}, {"fam": "rebote", "n": 2, "bajo": 10, "sale": 5, "media": 200},
            {"fam": "apreton", "n": 20, "kc": 1.5, "sale": 20}, {"fam": "bloque", "k": 2, "meta": 2, "media": 0},
            {"fam": "hueco", "k": 1.2, "meta": 2, "media": 0}, {"fam": "triangulo", "n": 24, "sale": 20}, {"fam": "macd", "r": 12, "l": 26, "media": 200},
            {"fam": "meridian", "n": 6, "ent": 1, "media": 50, "stop": 8}, {"fam": "rotacion", "n": 90, "top": 3}, {"fam": "rotacion", "n": 250, "top": 3},
            {"fam": "retroceso", "n": 20, "k": 2, "media": 200}, {"fam": "contraccion", "n": 10, "ancho": 3.5, "cerca": 10, "k": 3},
            {"fam": "maxayer", "n": 2, "bajo": 15, "media": 0}, {"fam": "triple", "n": 5, "bajo": 30, "sale": 50, "media": 200}]
GUIA = {"Cripto": "BTC-USD", "Bolsa": "SPY"}


def clave(p):
    return hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:10]


def nombre(p):
    t = {"ruptura": lambda: f"Ruptura {p['ent']}/{p['sal']}" + (f", media {p['media']}" if p["media"] else "") + (f", stop {p['k']} ATR" if p["k"] else ""),
         "cruce": lambda: f"Cruce de medias {p['r']}/{p['r'] * p['x']}", "supertrend": lambda: f"Supertrend {p['n']}/{p['k']}",
         "impulso": lambda: f"Impulso de {p['n']} velas", "bandas": lambda: f"Bandas {p['n']}/{p['k']}",
         "rebote": lambda: f"Rebote RSI {p['n']} bajo {p['bajo']}, sale en media {p['sale']}, filtro {p['media']}",
         "apreton": lambda: f"Apretón de Bollinger {p['n']}/{p['kc']}, sale en media {p['sale']}",
         "hueco": lambda: f"Fair Value Gap de {p['k']} ATR, meta {p['meta']} veces" + (f", media {p['media']}" if p["media"] else ""),
         "triangulo": lambda: f"Triángulo de {p['n']} velas, sale en media {p['sale']}", "macd": lambda: f"MACD {p['r']}/{p['l']} sobre media {p['media']}",
         "meridian": lambda: f"Meridian de {p['n']} velas, entra en {p['ent']}" + (f", media {p['media']}" if p["media"] else "") + (f", stop {p['stop']} %" if p["stop"] else ""),
         "retroceso": lambda: f"Retroceso a la media {p['n']}, sale a {p['k']} ATR, filtro {p['media']}",
         "maxayer": lambda: f"RSI {p['n']} bajo {p['bajo']}, vende al superar el máximo de ayer" + (f", media {p['media']}" if p["media"] else ""),
         "triple": lambda: f"Triple RSI {p['n']} bajo {p['bajo']}, vende sobre {p['sale']}, media {p['media']}",
         "contraccion": lambda: f"Contracción de {p['n']} velas bajo {p['ancho']} ATR, a {p['cerca']} % del máximo, sale a {p['k']} ATR",
         "rotacion": lambda: f"Rotación mensual, los {p['top']} más fuertes en {p['n']} días" if p["top"] > 1 else f"Rotación mensual, el más fuerte en {p['n']} días",
         "bloque": lambda: f"Order block de {p['k']} ATR, meta {p['meta']} veces" + (f", media {p['media']}" if p["media"] else "")}[p["fam"]]()
    return t + (", velas de 6 h" if p["marco"] == "6h" else ", velas de 1 día") + (f", riesgo {p['vol']} %" if p["vol"] else "") + (", solo con mercado al alza" if p["reg"] else "")


def al_azar(z, mercado):
    f = z.choice([x for x in ESPACIO if SOLO.get(x, mercado) == mercado])
    p = {"fam": f, "marco": z.choice(["6h", "1d"]) if mercado == "Cripto" else "1d"}
    p.update({k: z.choice(v) for k, v in {**ESPACIO[f], **COMUN}.items()})
    return p


def vecina(z, p, mercado):
    """Cambia un solo valor al de al lado."""
    q, esp = dict(p), {**ESPACIO[p["fam"]], **COMUN}
    if mercado == "Cripto" and z.random() < 0.1:
        q["marco"] = "1d" if p["marco"] == "6h" else "6h"
        return q
    k = z.choice(list(esp))
    v = esp[k]
    i = v.index(p[k]) if p[k] in v else 0
    q[k] = v[max(0, min(len(v) - 1, i + z.choice([-1, 1])))]
    return q


def valida(p):
    return p["fam"] != "ruptura" or p["sal"] <= p["ent"]


def apreton(v, n, kc, sale):
    """Las bandas de Bollinger se meten dentro del canal de Keltner y, al salir, el precio rompe hacia arriba."""
    c = [b[4] for b in v]
    m, s2, a, x = torneo.sma(c, n), torneo.sma([q * q for q in c], n), motor.atr(v, n), torneo.sma(c, sale)
    ap = [m[i] is not None and 2 * math.sqrt(max(0, s2[i] - m[i] ** 2)) < kc * a[i] for i in range(len(c))]
    return torneo.estados(len(c), lambda i: i >= n + 10 and not ap[i] and any(ap[i - 5:i]) and c[i] > max(c[i - 10:i]), lambda i: x[i] is None or c[i] < x[i])


def triangulo(v, n, sale):
    """Máximos que bajan y mínimos que suben en tres tramos; compra si cierra sobre el último tramo."""
    c, t = [b[4] for b in v], n // 3
    x = torneo.sma(c, sale)

    def entra(i):
        if i < n + 1:
            return False
        h = [max(b[2] for b in v[i - n + q * t:i - n + (q + 1) * t]) for q in range(3)]
        l = [min(b[3] for b in v[i - n + q * t:i - n + (q + 1) * t]) for q in range(3)]
        return h[0] > h[1] > h[2] and l[0] < l[1] < l[2] and c[i] > h[2]
    return torneo.estados(len(c), entra, lambda i: x[i] is None or c[i] < x[i])


def _bloque(v, i, k, a):
    """Última vela roja antes de un impulso fuerte."""
    cl = v[i][4]
    if cl > max(q[2] for q in v[i - 10:i]):
        j = next((j for j in range(i - 1, i - 6, -1) if v[j][4] < v[j][1]), None)
        if j is not None and cl - v[j][3] >= k * a[i]:
            return v[j][3], v[j][1]


def _hueco(v, i, k, a):
    """Fair Value Gap: una vela fuerte deja un hueco entre la anterior y la siguiente."""
    if v[i][3] > v[i - 2][2] and v[i - 1][4] - v[i - 1][1] >= k * a[i]:
        return v[i - 2][2], v[i][3]


def zonas(v, k, meta, media, busca):
    """Marca una zona y compra si el precio vuelve a ella y rebota."""
    c, a = [b[4] for b in v], motor.atr(v)
    l = torneo.sma(c, media) if media else None
    w, zona, pos = [], None, None
    for i, (_, o, h, b, cl) in enumerate(x[:5] for x in v):
        if pos:
            if cl < pos[1] or cl >= pos[2] or i - pos[0] >= 40:
                pos = None
        elif zona and cl < zona[0]:
            zona = None  # la zona se rompió
        elif zona and b <= zona[1] and cl > o and cl > zona[1] and (not l or l[i] is not None and cl > l[i]):
            pos, zona = (i, zona[0], cl + meta * (cl - zona[0])), None
        if not pos and i >= 20:
            zona = busca(v, i, k, a) or zona
        w.append(1.0 if pos else 0.0)
    return w


def retroceso(v, n, k, media):
    """Con tendencia al alza, compra cuando el precio baja a tocar su media corta y cierra otra vez por encima. Idea: Market Lab."""
    c, a = [b[4] for b in v], motor.atr(v)
    m, l = torneo.ema(c, n), torneo.sma(c, media)
    return torneo.estados(len(c), lambda i: l[i] is not None and c[i] > l[i] and m[i] > l[i] and v[i][3] <= m[i] < c[i] and c[i] > v[i][1], lambda i: c[i] < m[i] - k * a[i])


def contraccion(v, n, ancho, cerca, k):
    """Cerca de su máximo de un año el precio se aprieta unos días; compra si sale hacia arriba. Idea: el VCP de Market Lab."""
    a, hi, lo, ano = motor.atr(v), torneo.canal(v, n, 2, max), torneo.canal(v, n, 3, min), torneo.canal(v, 250, 2, max)
    w, techo = [], None
    for i, b in enumerate(v):
        c = b[4]
        if techo is not None:
            techo = max(techo, c)
            if c < techo - k * a[i]:
                techo = None
        elif ano[i] is not None and hi[i] - lo[i] < ancho * a[i - 1] and c > hi[i] and c >= ano[i] * (1 - cerca / 100):
            techo = c
        w.append(0.0 if techo is None else 1.0)
    return w


def rsi(c, n):
    g = q = 0.0
    r = []
    for i in range(len(c)):
        d = c[i] - c[i - 1] if i else 0
        g, q = (g * (n - 1) + max(d, 0)) / n, (q * (n - 1) + max(-d, 0)) / n
        r.append(100 * g / (g + q) if g + q else 50)
    return r


def maxayer(v, n, bajo, media):
    """RSI corto muy bajo; vende cuando cierra sobre el máximo del día anterior."""
    c = [b[4] for b in v]
    r, l = rsi(c, n), torneo.sma(c, media) if media else None
    return torneo.estados(len(c), lambda i: i > 20 and r[i] < bajo and (l is None or l[i] is not None and c[i] > l[i]), lambda i: c[i] > v[i - 1][2])


def triple(v, n, bajo, sale, media):
    """RSI bajo, tres días seguidos cayendo y que hace tres días no estaba alto, con el precio sobre su media larga."""
    c = [b[4] for b in v]
    r, l = rsi(c, n), torneo.sma(c, media)
    return torneo.estados(len(c), lambda i: i > 20 and l[i] is not None and c[i] > l[i] and r[i] < bajo and r[i] < r[i - 1] < r[i - 2] < r[i - 3] < 60, lambda i: r[i] > sale)


def meridian(v, n, ent, media, stop):
    """Impulso medido contra lo que suele moverse el activo (OpenTape, nekt0). Entra si es fuerte y sale cuando se acaba o pierde la media."""
    c, out, dentro = [b[4] for b in v], [], None
    l, x = torneo.sma(c, media) if media else None, [0.0] + [math.log(b / a) for a, b in zip(c, c[1:])]
    m, m2 = torneo.sma(x, 24), torneo.sma([q * q for q in x], 24)
    for i in range(len(c)):
        listo = i >= max(24, n) and (not l or l[i] is not None)
        d = math.sqrt(max(0, m2[i] - m[i] ** 2)) if listo else 0
        z = math.log(c[i] / c[i - n]) / (math.sqrt(n) * d) if d > 1e-9 else 0
        arriba = not l or listo and c[i] >= l[i]
        if dentro:
            if z <= 0 or not arriba or stop and c[i] <= dentro * (1 - stop / 100):
                dentro = None
        elif z > ent and arriba:
            dentro = c[i]
        out.append(1.0 if dentro else 0.0)
    return out


def rotacion(series, n, top):
    """Una vez al mes, al cierre de su primer día de bolsa, elige los que más subieron en n días. Solo cuentan los que subieron; lo que sobra queda en efectivo.
    {símbolo: pesos}. Cada elegido lleva 1/top del dinero; aquí se marca con 1 y quien suma divide entre top."""
    pos = {s: {b[0] // 86400: i for i, b in enumerate(v)} for s, v in series.items()}
    w, eleg, mes = {s: [0.0] * len(v) for s, v in series.items()}, set(), None
    for d in sorted(set().union(*pos.values())):
        t = time.gmtime(d * 86400)[:2]
        if t != mes:
            mes, f = t, []
            for s, v in series.items():
                i = pos[s].get(d)
                if i is not None and i >= n:
                    f.append((v[i][4] / v[i - n][4] - 1, s))
            eleg = {s for g, s in sorted(f, reverse=True)[:top] if g > 0}
        for s in eleg:
            if d in pos[s]:
                w[s][pos[s][d]] = 1.0
    return w


def pesos(p, v, anual, alza, w=None):
    """Parte del dinero invertida al cierre de cada vela, usando solo lo que ya se sabía."""
    c, f = [b[4] for b in v], p["fam"]
    if w is not None:
        pass  # la rotación compara unos activos con otros: llega ya calculada
    elif f == "meridian":
        w = meridian(v, p["n"], p["ent"], p["media"], p["stop"])
    elif f == "retroceso":
        w = retroceso(v, p["n"], p["k"], p["media"])
    elif f == "maxayer":
        w = maxayer(v, p["n"], p["bajo"], p["media"])
    elif f == "triple":
        w = triple(v, p["n"], p["bajo"], p["sale"], p["media"])
    elif f == "contraccion":
        w = contraccion(v, p["n"], p["ancho"], p["cerca"], p["k"])
    elif f == "ruptura":
        w = torneo.ruptura(v, p["ent"], p["sal"], p["media"], 14 if p["k"] else 0, p["k"])
    elif f == "cruce":
        a, b = torneo.ema(c, p["r"]), torneo.ema(c, p["r"] * p["x"])
        w = [1.0 if x > y else 0.0 for x, y in zip(a, b)]
    elif f == "supertrend":
        w = torneo.supertrend(v, p["n"], p["k"])
    elif f == "apreton":
        w = apreton(v, p["n"], p["kc"], p["sale"])
    elif f == "bloque":
        w = zonas(v, p["k"], p["meta"], p["media"], _bloque)
    elif f == "hueco":
        w = zonas(v, p["k"], p["meta"], p["media"], _hueco)
    elif f == "triangulo":
        w = triangulo(v, p["n"], p["sale"])
    elif f == "macd":
        d = [x - y for x, y in zip(torneo.ema(c, p["r"]), torneo.ema(c, p["l"]))]
        w = [1.0 if i >= p["media"] and x > y and c[i] > m else 0.0 for i, (x, y, m) in enumerate(zip(d, torneo.ema(d, 9), torneo.ema(c, p["media"])))]
    elif f == "impulso":
        w = [1.0 if i >= p["n"] and c[i] > c[i - p["n"]] else 0.0 for i in range(len(c))]
    elif f == "bandas":
        n, m, s2 = p["n"], torneo.sma(c, p["n"]), torneo.sma([x * x for x in c], p["n"])
        d = [math.sqrt(max(0, b - a * a)) if a is not None else 0 for a, b in zip(m, s2)]
        w = torneo.estados(len(c), lambda i: i >= n and c[i] > m[i] + p["k"] * d[i], lambda i: m[i] is None or c[i] < m[i])
    else:
        r = rsi(c, p["n"])
        l, s = torneo.sma(c, p["media"]), torneo.sma(c, p["sale"])
        w = torneo.estados(len(c), lambda i: l[i] is not None and c[i] > l[i] and r[i] <= p["bajo"], lambda i: s[i] is not None and c[i] > s[i] and r[i] > p["bajo"])
    if p["reg"]:
        w = [x if alza.get(b[0] // 86400 - (1 if p["marco"] == "6h" else 0), False) else 0.0 for x, b in zip(w, v)]
    if p["vol"]:
        por, var, w2, u = anual * (4 if p["marco"] == "6h" else 1), None, [], 0.0
        for i, x in enumerate(w):
            r = c[i] / c[i - 1] - 1 if i else 0
            var = r * r if var is None else var + 2 / 36 * (r * r - var)
            m = min(1.0, x * p["vol"] / 100 / (math.sqrt(var * por) or 1)) if x else 0.0
            if m == 0 or abs(m - u) > 0.10:
                u = m
            w2.append(u)
        w = w2
    return w


def medir(r, anual):
    return {k: round(v, 3) for k, v in torneo.medir(r, anual).items()} if len(r) > 5 else {"anual_pct": 0, "caida_pct": 0, "sharpe": 0}


class Mercado:
    """Precios de un mercado y la cuenta de cualquier variante sobre ellos."""

    def __init__(self, nom, por_marco, anual, costo):
        self.nom, self.v, self.anual, self.costo = nom, por_marco, anual, costo
        dia = por_marco["1d"]
        g = dia[GUIA[nom]]
        m = torneo.sma([b[4] for b in g], 200)
        self.alza = {b[0] // 86400: m[i] is not None and b[4] > m[i] for i, b in enumerate(g)}
        self.vale = {s: x[CALOR][0] // 86400 for s, x in dia.items() if len(x) > CALOR + 100}
        self.fechas = sorted({b[0] // 86400 for s, x in dia.items() if s in self.vale for b in x if b[0] // 86400 >= self.vale[s]})

    def _todos(self, p):
        """{activo: pesos ya calculados} para las reglas que comparan activos; vacío en las demás."""
        return rotacion({s: self.v["1d"][s] for s in self.vale}, p["n"], p["top"]) if p["fam"] == "rotacion" else {}

    def diario(self, p):
        """Rendimiento de cada día repartiendo igual entre los activos que ya contaban; y el día de cada compra."""
        suma, n, compras, todos, top = {}, {}, [], self._todos(p), p.get("top")
        for s, ini in self.vale.items():
            v = self.v[p["marco"]][s]
            w = pesos(p, v, self.anual, self.alza, todos.get(s))
            for d, x in torneo.rendir(v, w, self.costo)[0].items():
                if d >= ini:
                    suma[d], n[d] = suma.get(d, 0) + x, n.get(d, 0) + 1
            compras += [v[i][0] // 86400 for i in range(1, len(v)) if w[i] > 0 and w[i - 1] == 0 and v[i][0] // 86400 >= ini]
            time.sleep(0.01)  # deja respirar al panel y a la vigilancia de stops
        return [suma.get(d, 0) / (top or n.get(d, 1)) for d in self.fechas], compras

    def mantener(self):
        suma, n = {}, {}
        for s, ini in self.vale.items():
            for d, x in torneo.rendir(self.v["1d"][s], [1.0] * len(self.v["1d"][s]), self.costo)[0].items():
                if d >= ini:
                    suma[d], n[d] = suma.get(d, 0) + x, n.get(d, 0) + 1
        return [suma.get(d, 0) / n.get(d, 1) for d in self.fechas]

    def operaciones(self, p, hasta=10 ** 9, cuantas=25):
        """Compras y ventas simuladas, solo hasta el día que se puede enseñar."""
        out, todos = [], self._todos(p)
        for s, ini in self.vale.items():
            v = self.v[p["marco"]][s]
            w, ab = pesos(p, v, self.anual, self.alza, todos.get(s)), None
            for i in range(1, len(v)):
                if ab is None and w[i - 1] > 0:
                    ab = (v[i][0], v[i][1])
                elif ab and w[i - 1] == 0:
                    if ab[0] // 86400 >= ini:
                        out.append([s, ab[0], ab[1], v[i][0], v[i][1], ((v[i][1] / ab[1]) * (1 - self.costo) ** 2 - 1) * 100])
                    ab = None
            if ab:
                out.append([s, ab[0], ab[1], None, v[-1][4], ((v[-1][4] / ab[1]) * (1 - self.costo) ** 2 - 1) * 100])
        if hasta < 10 ** 9:
            out = [o for o in out if o[3] and o[3] // 86400 < hasta]
        cer = [o[5] for o in out if o[3]]
        out.sort(key=lambda o: -(o[3] or 1e12))
        return {"n": len(cer), "aciertos_pct": 100 * sum(x > 0 for x in cer) / len(cer) if cer else None,
                "media_pct": sum(cer) / len(cer) if cer else None, "ultimas": out[:cuantas]}


class Investigador:
    def __init__(self, carpeta, sim):
        self.carpeta, self.sim, self.archivo = carpeta, sim, os.path.join(carpeta, "pruebas.json")
        self.lock, self.m, self.error, self.estado_txt, self.cargado = threading.RLock(), {}, None, "Preparando", 0
        self.aper, self.rango, self.rui, self.sal, self.rep, self.dia, self.api = {}, {}, {}, {}, {}, {}, lambda: None
        self.z, self.base, self.despertar = random.Random(), {}, threading.Event()
        self.e = {"buscando": True, "mercados": {}}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e = json.load(f)
        except FileNotFoundError:
            pass
        except ValueError:
            os.replace(self.archivo, self.archivo + f".danado-{int(time.time())}")

    def guardar(self):
        with self.lock:
            txt = json.dumps(self.e, ensure_ascii=False)
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            f.write(txt)
        for _ in range(20):
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.2)

    # ---- precios ----
    def _cargar(self):
        self.estado_txt = "Descargando precios"
        c, m = self.sim.e["cfg"], {}
        esp = c.get("orden") == "espera"
        des = c["deslizamiento_pct"]
        # medido en tus precios: unas 7 de cada 10 órdenes se llenan esperando y el resto sale al instante
        costo = (0.7 * c["comision_espera_pct"] + 0.3 * (c["comision_pct"] + des) if esp else c["comision_pct"] + des) / 100
        velas = datos.Velas(os.path.join(self.carpeta, "precios"), 21600)
        seis, dia = {}, {}
        for p in torneo.CRIPTO:
            with self.sim.red6:
                x = [b[:5] for b in velas.obtener(p, torneo.DIAS)]
            d = torneo.diarias(x)
            if len(d) > CALOR + 400:
                seis[p], dia[p] = x, d
        m["Cripto"] = Mercado("Cripto", {"6h": seis, "1d": dia}, 365, costo)
        try:
            v = self.sim.bolsa(torneo.BOLSA, 3900) if self.sim.bolsa else None
            if v:
                v = {s: [b[:5] for b in x] for s, x in v.items() if len(x) > 1000}
                m["Bolsa"] = Mercado("Bolsa", {"1d": v}, 252, 0.0005)
        except Exception as x:
            traceback.print_exc()
            self.error = f"Bolsa: {x}"
        with self.lock:
            for k, a in m.items():
                if k not in self.e["mercados"]:
                    f = a.fechas  # las fechas se fijan una vez: así el examen no se mueve para acomodar a nadie
                    self.e["mercados"][k] = {"cortes": [f[0], f[int(len(f) * .6)], f[int(len(f) * .8)], f[-1]], "pruebas": {}, "ronda": 0,
                                             "en_ronda": 0, "fin_ronda": 0, "finalistas": [], "examenes": 0, "historia": []}
                if self.e["mercados"][k].get("semillas") != len(SEMILLAS):  # llegaron reglas nuevas: no espera una semana para probarlas
                    self.e["mercados"][k].update(semillas=len(SEMILLAS), fin_ronda=0)
            self.m, self.base = m, {}
            for k, a in m.items():
                r, _ = a.diario(ACTUAL[k])
                self.base[k] = {"actual": r, "mantener": a.mantener()}
            for k in m:
                for f in self.e["mercados"][k]["finalistas"]:
                    self._seguir(k, f)
        self.cargado = time.time()
        self.guardar()
        g = self.e.get("agresivas")
        if "Bolsa" in m and (not g or "cabe" not in g or time.time() - g["t"] > SEMANA):
            self.estado_txt = "Midiendo las reglas agresivas"
            h = self.sim.bolsa(torneo.BOLSA + agresivo.LISTA, 3900)
            filas, velas, cabe = agresivo.medir({s: h[s] for s in torneo.BOLSA}, {s: h[s] for s in agresivo.LISTA})
            self.e["agresivas"] = {"t": time.time(), "filas": filas, "velas": velas, "cabe": cabe, "limite": agresivo.LIMITE}
            self.guardar()

    def _tramo(self, k, r, i, j=None):
        a, c = self.m[k], self.e["mercados"][k]["cortes"]
        hasta = c[j] if j is not None else None
        return [x for d, x in zip(a.fechas, r) if d >= c[i] and (hasta is None or d < hasta)]

    # ---- búsqueda ----
    def _puntuar(self, k, p):
        """Solo mira la búsqueda, en cuatro tramos: premia a la que funciona en todos, no a la que tuvo un año bueno."""
        a = self.m[k]
        r, n = a.diario(p)
        b = self._tramo(k, r, 0, 1)
        t = [medir(b[len(b) * i // 4:len(b) * (i + 1) // 4], a.anual)["sharpe"] for i in range(4)]
        m = sum(t) / 4
        s = math.sqrt(sum((x - m) ** 2 for x in t) / 4)
        g = medir(b, a.anual)
        return {"p": p, "nota": round(m - 0.5 * s, 3), "buenos": sum(x > 0 for x in t), "busq": g, "compras": sum(d < self.e["mercados"][k]["cortes"][1] for d in n), "t": int(time.time())}, r

    def _probar(self, k):
        M = self.e["mercados"][k]
        top = sorted((x for x in M["pruebas"].values() if x["compras"] >= 40), key=lambda x: -x["nota"])[:15]
        semillas = [ACTUAL[k]] + [{**s, "marco": "1d", "vol": 0, "reg": 0} for s in SEMILLAS if SOLO.get(s["fam"], k) == k]
        nueva = next((s for s in semillas if clave(s) not in M["pruebas"]), None)
        for _ in range(200):
            p = nueva or vecina(self.z, self.z.choice(top)["p"], k) if len(top) >= 8 and self.z.random() < 0.55 else al_azar(self.z, k)
            if valida(p) and clave(p) not in M["pruebas"]:
                break
        else:
            return
        x, _ = self._puntuar(k, p)
        x["ronda"] = M["ronda"] + 1
        with self.lock:
            M["pruebas"][clave(p)] = x
            M["en_ronda"] += 1
        self._csv(k, x)
        if M["en_ronda"] >= RONDA:
            self._graduar(k)

    def _csv(self, k, x):
        ruta = os.path.join(self.carpeta, "pruebas.csv")
        try:
            nuevo = not os.path.exists(ruta)
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(["fecha", "mercado", "estrategia", "nota", "tramos_buenos", "ganancia_anual_pct", "caida_pct", "compras"])
                w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), k, nombre(x["p"]), x["nota"], x["buenos"], x["busq"]["anual_pct"], x["busq"]["caida_pct"], x["compras"]])
        except OSError:
            pass

    def _graduar(self, k):
        """Fin de la ronda: las tres mejores de familias distintas pasan por vecinas, validación y, si aguantan, el examen."""
        self.estado_txt = f"Revisando a las finalistas de {k}"
        M, a = self.e["mercados"][k], self.m[k]
        ya, fam, sel = {f["id"] for f in M["finalistas"]}, set(), []
        for x in sorted(M["pruebas"].values(), key=lambda x: -x["nota"]):
            if x["compras"] >= 40 and x["buenos"] >= 3 and x["nota"] > 0 and clave(x["p"]) not in ya and x["p"]["fam"] not in fam:
                sel.append(x)
                fam.add(x["p"]["fam"])
                if len(sel) == 3:
                    break
        base = medir(self._tramo(k, self.base[k]["actual"], 1, 2), a.anual)["sharpe"]
        rival = max(medir(self._tramo(k, self.base[k][q], 2, 3), a.anual)["sharpe"] for q in ("actual", "mantener"))
        res = []
        for x in sel:
            p, r = x["p"], a.diario(x["p"])[0]
            vec = {}
            for _ in range(60):
                q = vecina(self.z, p, k)
                if valida(q) and q != p:
                    vec[clave(q)] = q
                if len(vec) == 6:
                    break
            notas = sorted((M["pruebas"].get(c) or self._puntuar(k, q)[0])["nota"] for c, q in vec.items())
            f = {"id": clave(p), "p": p, "nota": x["nota"], "busq": x["busq"], "compras": x["compras"], "ronda": M["ronda"] + 1, "congelada": a.fechas[-1],
                 "vecinas": notas[len(notas) // 2], "val": medir(self._tramo(k, r, 1, 2), a.anual), "examen": None, "suerte": None}
            if f["vecinas"] < 0.5 * f["nota"]:
                f["etapa"], f["razon"] = "vecinas", "Con valores casi iguales deja de funcionar: probablemente fue casualidad."
            elif f["val"]["sharpe"] <= 0 or f["val"]["sharpe"] <= base:
                f["etapa"], f["razon"] = "validacion", "En los años de validación no superó a la regla que usa el bot."
            else:
                M["examenes"] += 1
                e = self._tramo(k, r, 2, 3)
                f["examen"], f["suerte"] = medir(e, a.anual), torneo.suerte(e, 4000)
                f["liston"] = round(5 / M["examenes"], 2)
                ok = f["examen"]["anual_pct"] > 0 and f["examen"]["sharpe"] > rival and f["suerte"] < f["liston"]
                f["etapa"] = "aprobada" if ok else "examen"
                f["razon"] = "Aprobó todas las etapas. Falta que lo confirme con precios nuevos." if ok else \
                    "Perdió dinero en el examen." if f["examen"]["anual_pct"] <= 0 else "Ganó en el examen, pero por el riesgo que tomó rindió menos que la regla actual o que solo mantener." if f["examen"]["sharpe"] <= rival else "Ganó en el examen, pero puede ser suerte."
            self._seguir(k, f, r)
            res.append(f)
        with self.lock:
            M["finalistas"] = (res + M["finalistas"])
            buenas = [f for f in M["finalistas"] if f["etapa"] == "aprobada"]
            M["finalistas"] = buenas + [f for f in M["finalistas"] if f["etapa"] != "aprobada"][:max(0, 15 - len(buenas))]
            M["ronda"] += 1
            M["en_ronda"], M["fin_ronda"] = 0, time.time()
            n = sum(f["etapa"] == "aprobada" for f in res)
            M["historia"] = ([[time.time(), f"Ronda {M['ronda']}: {RONDA} variantes probadas. Finalistas: {len(res)}. Aprobadas: {n}."]] + M["historia"])[:30]
            if len(M["pruebas"]) > 3000:  # conserva las mejores; el registro completo queda en pruebas.csv
                M["pruebas"] = dict(sorted(M["pruebas"].items(), key=lambda q: -q[1]["nota"])[:2500])
        if n:
            with self.sim.lock:
                self.sim.evento(f"Pruebas: una estrategia de {k} aprobó todas las etapas")
        self.guardar()

    def _seguir(self, k, f, r=None):
        """Con precios posteriores al día en que se congeló: nadie pudo ajustarla para esto."""
        a = self.m[k]
        if "ops" not in f:  # hasta donde se puede enseñar: el examen solo cuenta si lo hizo
            o = a.operaciones(f["p"], 10 ** 9 if f["examen"] else self.e["mercados"][k]["cortes"][2], 0)
            f["ops"] = {"n": o["n"], "aciertos": o["aciertos_pct"]}
        r = r or a.diario(f["p"])[0]
        z = [(x, b) for d, x, b in zip(a.fechas, r, self.base[k]["actual"]) if d > f["congelada"]]
        g = h = 1.0
        for x, b in z:
            g, h = g * (1 + x), h * (1 + b)
        f["seguimiento"] = {"dias": len(z), "pct": round((g - 1) * 100, 2), "actual_pct": round((h - 1) * 100, 2)}

    def ciclo(self):
        time.sleep(20)
        if (self.e.get("salidas") or {}).get("version") != self.sim.act["version"]:  # una vez por versión instalada
            self.accion("pr_salidas")
        while True:
            try:
                if not self.m or time.time() - self.cargado > 6 * 3600:
                    self.error = None
                    self._cargar()
                for k in self.m:
                    x = self.e["mercados"][k].get("repetido")
                    if self.rep.get(k, {}).get("pedido") or k not in self.rep and self.e["buscando"] and (not x or time.time() - x["t"] > SEMANA or k == "Bolsa" and not self.e["mercados"][k].get("agresiva")):
                        self._repetido(k)
                if self.e.pop("oro", None):  # la 1.31 la guardaba aparte; se repite con el cálculo común
                    self.guardar()
                if self.e["buscando"] and self.api() and not any("avance" in x for x in self.dia.values()):  # las nuevas corren solas, de una en una
                    q = next((q for q in INTRADIA if q not in self.e.get("intradia", {}) and q not in self.dia), None)
                    if q:
                        self.accion("pr_dia_" + q)
                toca = None
                for k in self.m:
                    M = self.e["mercados"][k]
                    if M["en_ronda"] or time.time() - M["fin_ronda"] > SEMANA:
                        toca = k
                        break
                if self.e["buscando"] and toca:
                    self.estado_txt = f"Probando variantes de {toca}"
                    self._probar(toca)
                    if self.e["mercados"][toca]["en_ronda"] % 10 == 0:
                        self.guardar()
                    time.sleep(0.05)
                    continue
                self.estado_txt = "En pausa" if not self.e["buscando"] else "Ronda terminada. La próxima empieza sola en una semana"
            except Exception as x:
                traceback.print_exc()
                self.error = f"{type(x).__name__}: {x}"
                self.despertar.wait(120)
            self.despertar.wait(30)
            self.despertar.clear()

    def _intradia(self, k):
        try:
            r = intradia.correr(self.api(), INTRADIA[k], lambda x: self.dia.update({k: {"avance": min(1, x)}}))
            with self.lock:
                self.e.setdefault("intradia", {})[k] = r
            self.guardar()
            self.dia.pop(k, None)
        except Exception as x:
            traceback.print_exc()
            self.dia[k] = {"error": str(x)}

    def _apertura(self):
        try:
            r = apertura.correr(self.api(), lambda x: self.aper.update(avance=min(1, x)))
            with self.lock:
                self.e["apertura"] = r
            self.guardar()
            self.aper = {}
        except Exception as x:
            traceback.print_exc()
            self.aper = {"error": str(x)}

    def _rango(self):
        try:
            r = rango_ny.correr(self.api(), lambda x: self.rango.update(avance=min(1, x)))
            with self.lock:
                self.e["rango"] = r
            self.guardar()
            self.rango = {}
        except Exception as x:
            traceback.print_exc()
            self.rango = {"error": str(x)}

    def _ruido(self):
        try:
            r = ruido.correr(self.api(), lambda x: self.rui.update(avance=min(1, x)))
            with self.lock:
                self.e["ruido"] = r
            self.guardar()
            self.rui = {}
        except Exception as x:
            traceback.print_exc()
            self.rui = {"error": str(x)}

    def _repetido(self, k):
        """Solo mide, con reglas ya conocidas: no toca la búsqueda ni a las finalistas."""
        self.estado_txt = f"Repitiendo el examen de {k}"
        try:
            a, marcos = self.m[k], ["1d", "6h"] if k == "Cripto" else ["1d"]
            P = [ACTUAL[k]] + [{**s, "marco": q, "vol": 0, "reg": 0} for s in SEMILLAS if SOLO.get(s["fam"], k) == k for q in marcos if s["fam"] != "rotacion" or q == "1d"]
            cand = {}
            for i, p in enumerate(P):
                self.rep[k] = {"avance": i / len(P)}
                cand[clave(p)] = (nombre(p), *a.diario(p))
            r = repetido.correr(a.fechas, cand, self.base[k]["actual"], self.base[k]["mantener"], a.anual, a.costo)
            with self.lock:
                self.e["mercados"][k]["repetido"] = r
            if k == "Bolsa":
                h = self.sim.bolsa(torneo.BOLSA + agresivo.LISTA, 3900)
                g = agresivo.examen(a.fechas, {s: h[s] for s in torneo.BOLSA}, {s: h[s] for s in agresivo.LISTA})
                with self.lock:
                    self.e["mercados"][k]["agresiva"] = g
            self.guardar()
            del self.rep[k]
        except Exception as x:
            traceback.print_exc()
            self.rep[k] = {"error": str(x)}

    def _salidas(self):
        try:
            r = salidas.correr()
            with self.lock:
                self.e["salidas"] = {**r, "version": self.sim.act["version"]}
            self.guardar()
            self.sal = {}
        except Exception as x:
            traceback.print_exc()
            self.sal = {"error": str(x)}

    # ---- panel ----
    def accion(self, a):
        if a in ("pr_repetir_Cripto", "pr_repetir_Bolsa"):
            k = a.split("_")[2]
            if k not in self.m:
                raise ValueError("los precios todavía se están cargando")
            if "avance" not in self.rep.get(k, {}):
                self.rep[k] = {"pedido": True, "avance": 0}
                self.despertar.set()
            return
        if a == "pr_salidas":
            if not self.sal.get("corre"):
                self.sal = {"corre": True}
                threading.Thread(target=self._salidas, daemon=True).start()
            return
        if a == "pr_ruido":
            if not self.api():
                raise ValueError("primero conecta Alpaca en Opciones")
            if "avance" not in self.rui:
                self.rui = {"avance": 0}
                threading.Thread(target=self._ruido, daemon=True).start()
            return
        if a == "pr_rango":
            if not self.api():
                raise ValueError("primero conecta Alpaca en Opciones")
            if "avance" not in self.rango:
                self.rango = {"avance": 0}
                threading.Thread(target=self._rango, daemon=True).start()
            return
        if a.startswith("pr_dia_") and a[7:] in INTRADIA:
            k = a[7:]
            if not self.api():
                raise ValueError("primero conecta Alpaca en Opciones")
            if "avance" not in self.dia.get(k, {}):
                self.dia[k] = {"avance": 0}
                threading.Thread(target=self._intradia, args=(k,), daemon=True).start()
            return
        if a == "pr_apertura":
            if not self.api():
                raise ValueError("primero conecta Alpaca en Opciones")
            if "avance" not in self.aper:
                self.aper = {"avance": 0}
                threading.Thread(target=self._apertura, daemon=True).start()
            return
        with self.lock:
            if a == "pr_buscar":
                self.e["buscando"] = True
            elif a == "pr_pausar":
                self.e["buscando"] = False
            elif a == "pr_ronda":
                self.e["buscando"] = True
                for M in self.e["mercados"].values():
                    if not M["en_ronda"]:
                        M["fin_ronda"] = 0
            else:
                raise ValueError("acción desconocida")
        self.guardar()
        self.despertar.set()

    def _fila(self, x):
        return {**{q: v for q, v in x.items() if q != "p"}, "id": clave(x["p"]), "nombre": nombre(x["p"])}

    def resumen(self, k, orden):
        with self.lock:
            M = self.e["mercados"].get(k)
            out = {"buscando": self.e["buscando"], "estado": self.estado_txt, "error": self.error, "mercados": list(self.e["mercados"]), "ronda_de": RONDA, "salidas": {**self.sal, "r": self.e.get("salidas")},
                   "avance": {q: v["en_ronda"] for q, v in self.e["mercados"].items()}}
            if not M:
                return out
            P = M["pruebas"].values()
            sel = sorted((x for x in P if x["compras"] >= 40), key=lambda x: -x["nota"]) if orden != "recientes" else sorted(P, key=lambda x: -x["t"])
            fin = M["finalistas"]
            out["rango"] = {**self.rango, "r": self.e.get("rango")} if k == "Bolsa" else None
            out["ruido"] = {**self.rui, "r": self.e.get("ruido")} if k == "Bolsa" else None
            out["intradia"] = {q: {**self.dia.get(q, {}), "titulo": g.TITULO, "r": self.e.get("intradia", {}).get(q)} for q, g in INTRADIA.items()} if k == "Bolsa" else None
            out["apertura"] = {**self.aper, "r": self.e.get("apertura")} if k == "Bolsa" else None
            out["agresivas"] = self.e.get("agresivas") if k == "Bolsa" else None
            out["repetido"] = {**self.rep.get(k, {}), "r": M.get("repetido"), "ag": M.get("agresiva"), "usa": self.sim.regla_acciones()}
            out.update(k=k, ronda=M["ronda"], total=M["ronda"] * RONDA + M["en_ronda"], cortes=[c * 86400 for c in M["cortes"]], examenes=M["examenes"],
                       estables=sum(x["buenos"] >= 3 and x["nota"] > 0 and x["compras"] >= 40 for x in P), aprobadas=sum(f["etapa"] == "aprobada" for f in fin),
                       finalistas=[self._fila(f) for f in fin], pruebas=[self._fila(x) for x in sel[:40]], historia=M["historia"][:6])
            if k in self.base:
                an, b = self.m[k].anual, self.base[k]
                out["referencia"] = {q: {"busq": medir(self._tramo(k, b[q], 0, 1), an), "val": medir(self._tramo(k, b[q], 1, 2), an),
                                         "examen": medir(self._tramo(k, b[q], 2, 3), an) if M["examenes"] else None} for q in ("actual", "mantener")}
            return out

    def detalle(self, k, i):
        """Una variante que no llegó al examen se enseña solo hasta la validación: mirar el examen sería gastarlo."""
        with self.lock:
            M, a = self.e["mercados"].get(k), self.m.get(k)
            if not M or not a:
                raise ValueError("los precios todavía se están cargando")
            f = next((f for f in M["finalistas"] if f["id"] == i), None)
            x = f or M["pruebas"].get(i)
            if not x:
                raise ValueError("esa prueba ya no está guardada")
            base = self.base[k]
        r, _ = a.diario(x["p"])
        hasta = 10 ** 9 if f and f["examen"] else M["cortes"][2] if f else M["cortes"][1]
        n = sum(d < hasta for d in a.fechas)
        paso, lin = max(1, n // 300), {"estrategia": [], "actual": [], "mantener": []}
        for q, s in (("estrategia", r), ("actual", base["actual"]), ("mantener", base["mantener"])):
            g = 1.0
            for j in range(n):
                g *= 1 + s[j]
                if j % paso == 0 or j == n - 1:
                    lin[q].append([a.fechas[j] * 86400, round(g * 1000, 2)])
        o = a.operaciones(x["p"], hasta)
        return {"id": i, "nombre": nombre(x["p"]), "lineas": lin, "ops": o, "cortes": [c * 86400 for c in M["cortes"]], "examen": hasta == 10 ** 9}
