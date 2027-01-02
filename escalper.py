"""Scalping EN PAPEL con QQQ y SPY. Lee precios de Alpaca; no envía órdenes.

Diez variantes, cada una con su propia cuenta: tres de ruptura de rango (una es el control: la regla de Day trading), un giro con stop móvil y seis reglas
publicadas por jacksbacktest en Instagram. Los indicadores con nombre propio no se copian. La señal sale con la vela cerrada y se entra al minuto siguiente.
El mismo código decide en vivo y mide con años pasados (correr)."""
import copy, json, math, os, re, threading, time, traceback
from collections import deque
from datetime import date, datetime, timedelta, timezone

import opciones
from apertura import _verano
from daytrading import DayTrading

SIMS, CAPITAL, COSTO, RIESGO, TOPE, CAIDA = ("QQQ", "SPY"), 1000.0, 0.00005, 1.0, 50.0, 15.0
# COSTO: comisión y deslizamiento por lado, 0.005 % (unos 3 centavos por acción). TOPE: % de la cuenta en cada posición, para poder tener las dos sin dinero prestado
MINIMO, SALIDA, HUECO, DESDE, CORTE, NECESITA, AL_DIA = 0.0003, 955, 2.0, "2019-01-01", "2024-01-01", 100, 3
HISTORIA = 300  # operaciones de la prueba que se guardan por variante
LADO = {1: "al alza", -1: "a la baja"}


# ---- indicadores que avanzan vela a vela ----
class Ema:
    def __init__(self, n):
        self.k, self.v, self.antes = 2 / (n + 1), None, None

    def __call__(self, x):
        self.antes, self.v = self.v, x if self.v is None else self.v + self.k * (x - self.v)
        return self.v


class Sma:
    def __init__(self, n):
        self.q, self.s = deque(maxlen=n), 0.0

    def __call__(self, x):
        if len(self.q) == self.q.maxlen:
            self.s -= self.q[0]
        self.q.append(x)
        self.s += x
        return self.s / len(self.q) if len(self.q) == self.q.maxlen else None


class Suave:
    """Media suavizada del Alligator, dibujada d velas más tarde."""

    def __init__(self, n, d):
        self.n, self.m, self.v, self.q = n, Sma(n), None, deque(maxlen=d + 1)

    def __call__(self, x):
        self.v = self.m(x) if self.v is None else (self.v * (self.n - 1) + x) / self.n
        self.q.append(self.v)
        return self.ahora()

    def ahora(self):
        return self.q[0] if len(self.q) == self.q.maxlen else None


class Atr:
    def __init__(self, n=14):
        self.n, self.c, self.v = n, None, None

    def __call__(self, h, l, c):
        t = h - l if self.c is None else max(h, self.c) - min(l, self.c)
        self.c, self.v = c, t if self.v is None else self.v + (t - self.v) / self.n
        return self.v


class Giros:
    """Último mínimo y último máximo con dos velas a cada lado."""

    def __init__(self):
        self.q, self.bajo, self.alto = deque(maxlen=5), None, None

    def __call__(self, h, l):
        self.q.append((h, l))
        if len(self.q) == 5:
            a, b = [x[0] for x in self.q], [x[1] for x in self.q]
            if b[2] == min(b):
                self.bajo = b[2]
            if a[2] == max(a):
                self.alto = a[2]

    def stop(self, lado):
        """El último giro, o el extremo de las últimas velas si el precio ya lo pasó."""
        if lado > 0:
            return min(x for x in [self.bajo, min(b for _, b in list(self.q)[-2:])] if x is not None)
        return max(x for x in [self.alto, max(a for a, _ in list(self.q)[-2:])] if x is not None)


# ---- reglas: vela(o, h, l, c) devuelve (lado, stop) o None ----
class Ruptura:
    """Las entradas de Day trading: rango de 9:00 a 9:30, desde las 9:47 y hasta las 15:00, una al día."""
    tam, fin, maximo, meta, movil = 1, 900, 1, 2.0, False
    nombre = "Ruptura del rango, meta 2×"
    texto = ("1. Mide el precio más alto y el más bajo de 9:00 a 9:30. 2. Desde las 9:47, si un minuto cierra fuera del rango, entra en esa dirección. 3. Stop a 0.45 % o el ancho del rango, lo que sea mayor. "
             "4. Meta: 2 veces el stop. 5. Una operación al día por fondo.")

    def __init__(self):
        self.alto = self.bajo = None
        self.ya, self.m = False, 0

    def abre(self, pre):
        self.alto, self.bajo = DayTrading._limites(pre) if len(pre) >= 20 else (None, None)
        self.ya = False

    def vela(self, o, h, l, c):
        if self.alto is None or self.ya or self.m < 586 or self.bajo <= c <= self.alto:
            return
        self.ya, d = True, 1 if c > self.alto else -1
        return d, c - d * max(0.0045 * c, self.alto - self.bajo)


class RupturaMovil(Ruptura):
    nombre, meta, movil = "Ruptura con stop móvil", 5.0, True
    texto = ("1 a 3. Entra igual que tu Day trading, con el mismo stop inicial. 4. Al cerrar cada minuto, el stop sube detrás del mejor precio, a la misma distancia del principio; nunca retrocede. "
             "5. Meta: 5 veces el stop. Sirve para medir si el stop móvil protege la ganancia o la corta.")


class Control(Ruptura):
    nombre, meta = "Control: tu Day trading", 5.0
    texto = "Mide el precio más alto y el más bajo de 9:00 a 9:30. Desde las 9:47 entra en la dirección en que el precio salga de ese rango. Stop fijo y meta de 5 veces el stop. Una variante solo sirve si gana más que esta en los mismos días."


class Giro:
    nombre, tam, fin, meta, movil = "Giro de 15 minutos con stop móvil", 15, 780, 2.0, True
    texto = ("1. Velas de 15 minutos. 2. Movimiento extendido: en las últimas 4 velas, el precio se alejó de su media de 20 al menos 1.5 veces lo que suele moverse una vela (ATR de 14). "
             "3. Giro: una vela cierra más allá del extremo de la vela anterior, en sentido contrario. 4. Stop detrás del extremo de esas 4 velas, con un margen de 0.1 ATR. "
             "5. El stop sigue al mejor precio a la distancia inicial. 6. Meta: 2 veces el stop.")

    def __init__(self):
        self.e, self.a, self.q = Ema(20), Atr(), deque(maxlen=4)

    def mira(self):
        return {"Media de 20": self.e.v}

    def vela(self, o, h, l, c):
        e, a = self.e(c), self.a(h, l, c)
        ant = self.q[-1] if self.q else None
        self.q.append((h, l, (h - e) / a if a else 0, (e - l) / a if a else 0))
        if len(self.q) < 4:
            return
        if max(x[3] for x in self.q) >= 1.5 and c > ant[0] and c > o:
            return 1, min(x[1] for x in self.q) - 0.1 * a
        if max(x[2] for x in self.q) >= 1.5 and c < ant[1] and c < o:
            return -1, max(x[0] for x in self.q) + 0.1 * a


class Alligator:
    nombre, tam, fin = "Alligator", 15, 780
    texto = "Tres medias suavizadas (13, 8 y 5). Entra en la primera vela en que quedan ordenadas y el precio cierra más allá de la más rápida. Stop en la más lenta."
    fuente = "Según su autor, casi plana en el Nasdaq de 2020 a 2026: por cada $1 perdido ganó $1.07."

    def __init__(self):
        self.m, self.d, self.l, self.era = Suave(13, 8), Suave(8, 5), Suave(5, 3), 0

    def mira(self):
        return {"Media de 5": self.l.ahora(), "Media de 8": self.d.ahora(), "Media de 13": self.m.ahora()}

    def vela(self, o, h, l, c):
        m, d, b = (x((h + l) / 2) for x in (self.m, self.d, self.l))
        if m is None or d is None or b is None:
            return
        e, era = 1 if b > d > m and c > b else -1 if b < d < m and c < b else 0, self.era
        self.era = e
        return (e, m) if e and e != era else None


class Toque:
    nombre, tam, fin = "Primer toque a la media de 20", 15, 780
    texto = "Con la media de 20 subiendo, espera el primer toque y entra si la vela cierra por encima. Al revés para la baja. Stop en el último giro."
    fuente = "El autor no publicó su resultado."

    def __init__(self):
        self.e, self.g, self.dir, self.ya = Ema(20), Giros(), 0, False

    def mira(self):
        return {"Media de 20": self.e.v}

    def vela(self, o, h, l, c):
        e = self.e(c)
        self.g(h, l)
        if self.e.antes is None:
            return
        d = 1 if e > self.e.antes else -1
        if d != self.dir:
            self.dir, self.ya = d, False
            return
        if not self.ya and l <= e <= h:
            self.ya = True
            if (c - e) * d > 0:
                return d, self.g.stop(d)


class TresVelas:
    nombre, tam, fin = "Tres velas en contra", 1, 690
    texto = "Con el precio sobre la media de 200, espera tres velas rojas pequeñas y entra cuando una verde cierra sobre la última roja. Al revés para la baja. Stop en el extremo de las tres."
    fuente = "El autor no publicó su resultado."

    def __init__(self):
        self.e, self.a, self.q = Ema(200), Atr(), deque(maxlen=3)

    def mira(self):
        return {"Media de 200": self.e.v}

    def vela(self, o, h, l, c):
        e, a, q, r = self.e(c), self.a.v, list(self.q), None
        self.a(h, l, c)
        if len(q) == 3 and a and all(x[1] - x[2] <= a for x in q):
            for d in (1, -1):
                if all((x[3] - x[0]) * d < 0 for x in q) and (c - o) * d > 0 and (c - e) * d > 0 and (c > q[-1][1] if d > 0 else c < q[-1][2]):
                    r = d, min(x[2] for x in q) if d > 0 else max(x[1] for x in q)
        self.q.append((o, h, l, c))
        return r


class CuatroMedias:
    nombre, tam, fin = "Cuatro medias en orden", 1, 690
    texto = "Cuando las medias de 20, 50, 100 y 200 se ordenan, entra en el primer toque a la de 20 que cierra a favor. Stop en la de 50. No opera si el stop queda a menos de 0.1 % o a más de 3 veces lo que se mueve una vela."
    fuente = "El autor no publicó su resultado."

    def __init__(self):
        self.m, self.a, self.dir, self.ya = [Sma(n) for n in (20, 50, 100, 200)], Atr(), 0, False

    def mira(self):
        return {f"Media de {x.q.maxlen}": x.s / len(x.q) if len(x.q) == x.q.maxlen else None for x in self.m}

    def vela(self, o, h, l, c):
        m, a = [x(c) for x in self.m], self.a(h, l, c)
        if m[3] is None:
            return
        d = 1 if m[0] > m[1] > m[2] > m[3] else -1 if m[0] < m[1] < m[2] < m[3] else 0
        if d != self.dir:
            self.dir, self.ya = d, False
            return
        if d and not self.ya and l <= m[0] <= h:
            self.ya = True
            if (c - m[0]) * d > 0 and 10 * 2 * COSTO * c <= (c - m[1]) * d <= 3 * a:
                return d, m[1]


class Momentum:
    nombre, tam, fin = "Momentum de 10", 1, 690
    texto = "Entra cuando el precio supera al de hace 10 velas y la media de 50 va en la misma dirección. Stop en el último giro."
    fuente = "El autor no publicó su resultado."

    def __init__(self):
        self.e, self.g, self.q, self.era = Ema(50), Giros(), deque(maxlen=11), None

    def mira(self):
        return {"Media de 50": self.e.v}

    def vela(self, o, h, l, c):
        self.e(c)
        self.g(h, l)
        self.q.append(c)
        if len(self.q) < 11:
            return
        x, era = c - self.q[0], self.era
        self.era = x
        d = 0 if era is None else 1 if era <= 0 < x else -1 if era >= 0 > x else 0
        if d and (self.e.v - self.e.antes) * d > 0:
            return d, self.g.stop(d)


class Cinetico:
    """Versión propia de la idea de un stop que sigue al precio y se acerca cuando hay impulso. No es el código del indicador de ChartPrime."""
    nombre, tam, fin = "Cambio de lado del stop que sigue", 15, 780
    texto = ("1. Velas de 15 minutos. 2. Una línea sigue al precio a una distancia de 2 a 3 veces lo que suele moverse una vela, y se acerca más cuando el precio corre. "
             "3. Si una vela cierra al otro lado de la línea, la línea cambia de lado: esa es la entrada, de 8:30 a 12:00 de Texas. "
             "4. Stop fijo donde quedó la línea. 5. Meta: 2 veces el stop. Si no toca ninguno, vende a las 2:55 de Texas.")
    fuente = "Su autor avisa que los ejemplos del video son ganadores escogidos y que pocas veces llega a la meta en el día."
    porque = "Idea de un video de Instagram de jacksbacktest. Se prueba en papel para ver si gana más que tu Day trading."

    def __init__(self):
        self.a, self.rango, self.c, self.lado, self.linea = Atr(), deque(maxlen=50), deque(maxlen=5), 1, None

    def mira(self):
        return {"Stop que sigue": self.linea}

    def vela(self, o, h, l, c):
        a = self.a(h, l, c)
        self.rango.append(a)
        self.c.append(c)
        d = a * (2 + a / max(self.rango)) if a else 0  # más lejos cuando el mercado está más movido que en las últimas 50 velas
        if self.linea is None:
            self.linea = c - d
            return
        if (c - self.linea) * self.lado < 0:
            self.lado = -self.lado
            self.linea = c - self.lado * d
            return self.lado, self.linea
        if (c - self.c[0]) * self.lado >= 2 * a:
            d *= 0.6
        self.linea = max(self.linea * self.lado, (c - self.lado * d) * self.lado) * self.lado


REGLAS = {"control": Control, "rup2": Ruptura, "rupmovil": RupturaMovil, "giro": Giro, "alligator": Alligator, "toque": Toque, "tresvelas": TresVelas, "cuatromedias": CuatroMedias, "momentum": Momentum, "cinetico": Cinetico}
for _r in REGLAS.values():
    for _k, _v in (("meta", 2.0), ("movil", False), ("maximo", AL_DIA), ("fuente", "")):
        if not hasattr(_r, _k):
            setattr(_r, _k, _v)


class Lector:
    """Pasa velas de 1 minuto a una regla, juntándolas de 15 en 15 si hace falta."""

    def __init__(self, k):
        self.r, self.b = REGLAS[k](), None
        self.atr = Atr()  # el del filtro: velas de 15 minutos, o de 1 en las reglas de 1 minuto
        self.b15, self.fino = None, self.r.tam == 1 and not isinstance(self.r, Ruptura)

    def abre(self, pre):
        self.b = self.b15 = None
        if isinstance(self.r, Ruptura):
            self.r.abre(pre)

    @staticmethod
    def _junta(b, m, o, h, l, c):
        return [o, h, l, c] if b is None or not (m - 570) % 15 else [b[0], max(b[1], h), min(b[2], l), c]

    def vela(self, m, o, h, l, c):
        """(lado, stop, ATR) al cierre del minuto m, solo dentro del horario de la regla."""
        self.b15, cierra = self._junta(self.b15, m, o, h, l, c), (m - 570) % 15 == 14
        if self.fino:
            self.atr(h, l, c)
        elif cierra:
            self.atr(*self.b15[1:])
        if self.r.tam > 1:
            if not cierra:
                return
            o, h, l, c = self.b15
        elif isinstance(self.r, Ruptura):
            self.r.m = m
        s = self.r.vela(o, h, l, c)
        return (*s, self.atr.v) if s and m + 1 < self.r.fin else None


def llenar(v, hasta=960):
    """Minutos seguidos desde las 9:30. Uno sin operaciones repite el último cierre."""
    v = [b for b in v if b[0] >= 570]
    if not v:
        return []
    d, out, u = {b[0]: b for b in v}, [], v[0][1]
    for m in range(570, min(hasta, v[-1][0] + 1)):
        b = d.get(m) or (m, u, u, u, u)
        out.append(tuple(b[:5]))
        u = b[4]
    return out


def abrir(k, s, x):
    """Datos de la posición si se entra a x, o None si la entrada ya no tiene sentido."""
    lado, stop, atr = s
    r = (x - stop) * lado
    if r < MINIMO * x:
        return None
    f = "grande" if atr and r > 3 * atr else "chico" if r < 10 * 2 * COSTO * x else None  # el filtro no bloquea: marca la operación para medirlo
    return {"lado": lado, "precio": x, "r": r, "stop": x - lado * r, "meta": x + lado * REGLAS[k].meta * r, "mejor": x, "filtro": f}


def minuto(p, o, h, l, c, movil):
    """Lo que pasa con una posición en una vela de 1 minuto: (precio, motivo) o None. Si toca stop y meta, cuenta el stop."""
    d = p["lado"]
    if d < 0:
        o, h, l = -o, -l, -h
    s, g = p["stop"] * d, p["meta"] * d
    if l <= s:
        return min(o, s) * d, "stop móvil" if (p["stop"] - p["precio"]) * d > -0.999 * p["r"] else "stop"
    if h >= g:
        return max(o, g) * d, "meta"
    seguir(p, h * d, movil)


def seguir(p, x, movil):
    """El stop móvil avanza al cerrar el minuto y nunca retrocede."""
    d = p["lado"]
    p["mejor"] = max(p["mejor"] * d, x * d) * d
    if movil:
        p["stop"] = max(p["stop"] * d, p["mejor"] * d - p["r"]) * d


def parte(p):
    """Fracción de la cuenta: arriesga 1 % como máximo, sin pasar del tope por posición."""
    return min(TOPE / 100, RIESGO / 100 / (p["r"] / p["precio"]))


def rinde(p, x):
    """Ganancia por dólar invertido, con costos en los dos lados."""
    return p["lado"] * (x / p["precio"] - 1) - COSTO * (1 + x / p["precio"])


# ---- medición con años pasados ----
class Medida:
    def __init__(self, k, sim, lector=None):
        self.k, self.sim, self.l, self.pos, self.pend, self.res = k, sim, lector or Lector(k), None, None, []

    def _cierra(self, x, motivo, m):
        """(día, veces el riesgo, cambio de la cuenta, filtro, fondo, lado, minuto y precio de entrada, minuto y precio de salida, stop inicial, meta, motivo)"""
        p, self.pos = self.pos, None
        g = rinde(p, x)
        self.res.append((p["f"], g / (p["r"] / p["precio"]), g * parte(p), p["filtro"], self.sim, p["lado"], p["m"], p["precio"], m, x, p["precio"] - p["lado"] * p["r"], p["meta"], motivo))

    def dia(self, f, pre, v):
        r, n = REGLAS[self.k], 0
        self.l.abre(pre)
        for m, o, h, l, c in v:
            if self.pend:
                self.pos, self.pend = abrir(self.k, self.pend, o), None
                if self.pos:
                    self.pos["f"], self.pos["m"], n = f, m, n + 1
            if self.pos:
                y = minuto(self.pos, o, h, l, c, r.movil)
                if y or m >= SALIDA - 1:
                    self._cierra(*(y or (c, "fin del día")), m)
            s = self.l.vela(m, o, h, l, c)
            if s and not self.pos and m < SALIDA - 2 and n < r.maximo:
                self.pend = s
        self.pend = None
        if self.pos:
            self._cierra(v[-1][4], "fin de los datos", v[-1][0])


def resumen(x):
    """x: [(día, veces el riesgo, cambio de la cuenta, filtro)]"""
    if not x:
        return {"n": 0}
    r, g = [a[1] for a in x], [a[2] for a in x]
    k, pico, caida, gan, per = 1.0, 1.0, 0.0, [y for y in g if y > 0], [-y for y in g if y <= 0]
    for y in g:
        k *= 1 + y
        pico = max(pico, k)
        caida = max(caida, 1 - k / pico)
    m = sum(r) / len(r)
    return {"n": len(r), "ganadas": len(gan), "aciertos": 100 * len(gan) / len(g), "media": m, "error": 2 * math.sqrt(sum((y - m) ** 2 for y in r)) / len(r), "factor": sum(gan) / sum(per) if sum(per) else None,
            "gana": 100 * sum(gan) / len(gan) if gan else 0, "pierde": 100 * sum(per) / len(per) if per else 0, "cuenta_pct": (k - 1) * 100, "caida_pct": caida * 100}


def tramo(x):
    """El resultado de todas, y lo que cambiaría el filtro de stop."""
    b = [a for a in x if a[3]]
    q = resumen([a for a in x if not a[3]])
    return {**resumen(x), "filtro": {"grandes": sum(a[3] == "grande" for a in b), "chicos": sum(a[3] == "chico" for a in b), "media": resumen(b).get("media"), "cuenta_pct": q.get("cuenta_pct"), "n": q["n"]}}


def detallar(x):
    """Lo que se enseña de una variante: su cuenta a lo largo del tiempo, los resultados por grupos y las últimas operaciones. x: ordenadas por día."""
    k, curva, sem = CAPITAL, [], None
    for a in x:
        k *= 1 + a[2]
        w = date.fromisoformat(a[0]).toordinal() // 7
        if w == sem:
            curva[-1] = [a[0], round(k, 2)]
        else:
            curva.append([a[0], round(k, 2)])
        sem = w

    def grupos(f):
        g = {}
        for a in x:
            g.setdefault(f(a), []).append(a)
        out = []
        for q in sorted(g):
            z = resumen(g[q])
            out.append([q, z["n"], round(z["aciertos"], 1), round(z["media"], 3), round(z["error"], 3), round(z["cuenta_pct"], 1)])
        return out
    return {"curva": curva, "minutos": sorted(a[8] - a[6] for a in x)[len(x) // 2] if x else None,
            "grupos": {"anio": grupos(lambda a: a[0][:4]), "hora": grupos(lambda a: a[6] // 60 - 1), "dia": grupos(lambda a: date.fromisoformat(a[0]).weekday()),
                       "fondo": grupos(lambda a: a[4]), "lado": grupos(lambda a: a[5]), "motivo": grupos(lambda a: a[12])},
            "ops": [[a[0], round(a[1], 2), round(a[2] * 100, 3), *a[4:7], round(a[7], 2), a[8], *(round(q, 2) for q in a[9:12]), a[12]] for a in x[-HISTORIA:]][::-1]}


def correr(api, avance):
    fin, ini, res, dias = datetime.now(timezone.utc) - timedelta(minutes=20), datetime.fromisoformat(DESDE + "T00:00:00+00:00"), {k: [] for k in REGLAS}, 0
    for i, sim in enumerate(SIMS):
        M, pag, hoy, buf, des = [Medida(k, sim) for k in REGLAS], None, None, [], 0

        def cerrar():
            v = llenar(buf)
            if len(v) >= 150:
                pre = [b for b in buf if b[0] < 570]
                for x in M:
                    x.dia(hoy, pre, v)
            time.sleep(0.004)  # deja respirar al panel
            return len(v) >= 150
        while True:
            d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=sim, timeframe="1Min", start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
            for b in (d.get("bars") or {}).get(sim, []):
                t = b["t"]
                if not "13:00" <= t[11:16] < "21:00":
                    continue
                if t[:10] != hoy:
                    if hoy:
                        dias += cerrar()
                    hoy, buf, des = t[:10], [], 240 if _verano(date.fromisoformat(t[:10])) else 300
                m = int(t[11:13]) * 60 + int(t[14:16]) - des
                if 540 <= m < 960:
                    buf.append((m, b["o"], b["h"], b["l"], b["c"]))
            if hoy:
                avance((i + (datetime.fromisoformat(hoy + "T00:00:00+00:00") - ini) / (fin - ini)) / len(SIMS))
            pag = d.get("next_page_token")
            if not pag:
                break
            time.sleep(0.4)  # deja sitio a las consultas normales del bot
        if hoy and hoy < fin.date().isoformat():  # el día en curso no se cuenta a medias
            dias += cerrar()
        for x in M:
            res[x.k] += x.res
    for x in res.values():
        x.sort(key=lambda a: (a[0], a[6]))
    return {"t": time.time(), "dias": dias // len(SIMS), "detalle": {k: detallar(x) for k, x in res.items()}, "reglas": {k: {"antes": tramo([a for a in x if a[0] < CORTE]), "reciente": tramo([a for a in x if a[0] >= CORTE])} for k, x in res.items()}}


def fallas(p, c, dudas=True):
    """Lo que le falta a un resultado para aprobar, comparado con el control del mismo periodo."""
    out = []
    if p["n"] < NECESITA:
        out.append(f"lleva {p['n']} de {NECESITA} operaciones")
    if p["n"] and p["cuenta_pct"] <= 0:
        out.append("pierde después de costos")
    elif p["n"] and dudas and p["media"] <= p["error"]:
        out.append("la ganancia puede ser suerte")
    if p["n"] and p["cuenta_pct"] <= c.get("cuenta_pct", 0):
        out.append("no supera al control")
    return out


# ---- cuentas en papel, en vivo ----
class Escalper:
    def __init__(self, carpeta, opc, day):
        self.carpeta, self.archivo, self.opc, self.day = carpeta, os.path.join(carpeta, "escalper.json"), opc, day  # day presta el reloj
        self.lock, self.error, self.ok, self.precio, self.prueba = threading.RLock(), None, None, {}, {}
        self.despertar, self.base, self.sip, self.hecho = threading.Event(), {}, {}, None
        self.e = {"activo": True, "cuentas": {}, "eventos": [], "prueba": None}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e.update(json.load(f))
        except FileNotFoundError:
            pass
        for k in REGLAS:
            self.e["cuentas"].setdefault(k, self._nueva())
        # el detalle va en otro archivo: el de las cuentas se guarda cada pocos segundos y tiene que ser pequeño
        self.g_lock, self.g, self.rep, self.detalles, self.sola = threading.Lock(), {}, {}, None, False
        try:
            with open(self._arch_det(), encoding="utf-8") as f:
                self.detalles = json.load(f)
        except (OSError, ValueError):
            pass

    def _arch_det(self):
        return os.path.join(self.carpeta, "escalper_prueba.json")

    def _nueva(self):
        c = self.e.get("capital", CAPITAL)
        return {"saldo": c, "pico": c, "freno": False, "pos": {}, "operaciones": []}

    def reiniciar(self, capital):
        """Cuenta nueva con otro capital. Lo ya cerrado pasa a "previas", que solo se usa para medir si las reglas aciertan."""
        e = self.e
        e["capital"] = capital
        e["cuentas"] = {k: {**self._nueva(), "previas": a.get("previas", []) + a["operaciones"]} for k, a in e["cuentas"].items()}
        e["eventos"] = []

    def guardar(self):
        with self.lock:
            txt = json.dumps(self.e, ensure_ascii=False)
            with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
                f.write(txt)
            for _ in range(10):
                try:
                    return os.replace(self.archivo + ".tmp", self.archivo)
                except PermissionError:
                    time.sleep(0.1)
        raise OSError("no pude guardar el estado de scalping")

    def evento(self, txt):
        self.e["eventos"] = ([[time.time(), txt]] + self.e["eventos"])[:60]

    # ---- precios ----
    def _barras(self, sim, f, desde, hasta, feed):
        des = 240 if _verano(date.fromisoformat(f)) else 300
        t0 = datetime.fromisoformat(f + "T00:00:00+00:00") + timedelta(minutes=des)
        if hasta <= desde:
            return []
        z = lambda m: (t0 + timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
        d = self.opc.api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=sim, timeframe="1Min", start=z(desde), end=z(hasta - 1), adjustment="raw", feed=feed, limit=10000)
        return sorted((int(b["t"][11:13]) * 60 + int(b["t"][14:16]) - des, b["o"], b["h"], b["l"], b["c"]) for b in (d.get("bars") or {}).get(sim) or [])

    def _mirar(self):
        """Últimos precios con menos de 90 segundos."""
        d, ahora, out = self.opc.api.pedir(opciones.DATOS, "/v2/stocks/snapshots", symbols=",".join(SIMS), feed="iex") or {}, time.time() + self.day.desfase, {}
        for s in SIMS:
            t = (d.get(s) or {}).get("latestTrade") or {}
            if t.get("p") and ahora - datetime.fromisoformat(t["t"][:19] + "+00:00").timestamp() < 90:
                out[s] = float(t["p"])
        self.precio = {**self.precio, **out}
        return out

    def _preparar(self, sim, f):
        """Las reglas después de leer ocho sesiones anteriores a f."""
        v, d = [], date.fromisoformat(f)
        while len(v) < 8 and (date.fromisoformat(f) - d).days < 20:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                b = llenar(self._barras(sim, d.isoformat(), 570, 960, "sip"))
                if b:
                    v.append(b)
        L = {k: Lector(k) for k in REGLAS}
        for b in v[::-1]:
            for x in L.values():
                x.abre([])
                for y in b:
                    x.vela(*y)
        return L

    def _lectores(self, sim, f):
        """Se prepara una vez al día."""
        g = self.base.get(sim)
        if not g or g[0] != f:
            g = self.base[sim] = (f, self._preparar(sim, f))
        return copy.deepcopy(g[1])

    def _senales(self, f, m, seg):
        """{(regla, fondo): señal} de la vela que acaba de cerrar, el minuto m - 1; None si todavía no llega."""
        velas = {}
        for s in SIMS:
            g = self.sip.get(s)
            if not g or g[0] != f or time.time() - g[1] > 240 or m >= 587 and (not g[2] or g[2][-1][0] < 569):
                g = self.sip[s] = (f, time.time(), self._barras(s, f, 540, m - 17, "sip"))
            u = max(g[2][-1][0] + 1 if g[2] else 570, 570)
            v = g[2] + self._barras(s, f, u, m, "iex")
            if not v or v[-1][0] < 570 or v[-1][0] < m - 1 and seg < 25:
                return None
            if v[-1][0] < m - 1:
                v.append((m - 1, *[v[-1][4]] * 4))
            velas[s] = v
        out = {}
        for s, v in velas.items():
            pre, ses = [b for b in v if b[0] < 570], llenar(v)
            for k, z in self._lectores(s, f).items():
                z.abre(pre)
                q = None
                for y in ses:
                    q = z.vela(*y)
                if q:
                    out[k, s] = q
        return out

    # ---- cuentas ----
    def _valor(self, k):
        a = self.e["cuentas"][k]
        return a["saldo"] + sum(p["usd"] * rinde(p, p["ultimo"]) for p in a["pos"].values())

    def _entrar(self, k, s, q, x, f, m):
        a, p = self.e["cuentas"][k], abrir(k, q, x)
        if not p:
            return
        a["pos"][s] = {**p, "usd": a["saldo"] * parte(p), "ultimo": x, "t": time.time(), "f": f, "visto": m, "min": int(m), "extremo": x}
        self.evento(f"{REGLAS[k].nombre}: {s} {LADO[p['lado']]}, {a['pos'][s]['usd']:.2f} $ a {x:,.2f}. Stop {p['stop']:,.2f}, meta {p['meta']:,.2f}")

    def _salir(self, k, s, x, motivo):
        a = self.e["cuentas"][k]
        p = a["pos"].pop(s)
        g = rinde(p, x)
        neto = p["usd"] * g
        cambio = neto / a["saldo"]
        a["saldo"] += neto
        a["pico"] = max(a["pico"], a["saldo"])
        a["operaciones"].append({"sim": s, "lado": p["lado"], "f": p["f"], "entrada": p["t"], "salida": time.time(), "p_entrada": p["precio"], "p_salida": x, "usd": p["usd"], "neto": neto,
                                 "costo": p["usd"] * COSTO * (1 + x / p["precio"]), "veces": g / (p["r"] / p["precio"]), "cambio": cambio, "filtro": p["filtro"], "motivo": motivo,
                                 "stop": p["precio"] - p["lado"] * p["r"], "meta": p["meta"]})
        self.evento(f"{REGLAS[k].nombre}: cerró {s} ({motivo}): {neto:+.2f} $")
        if a["saldo"] <= a["pico"] * (1 - CAIDA / 100):
            a["freno"] = True
            self.evento(f"{REGLAS[k].nombre}: freno, cayó {CAIDA:g} % desde su máximo")

    def _cuidar(self, k, s, x, f, m, cierre):
        p, fin, movil = self.e["cuentas"][k]["pos"][s], min(SALIDA, (cierre or 960) - 5), REGLAS[k].movil
        if p["f"] != f or m - p["visto"] > HUECO or m >= (cierre or 960):  # no estaba mirando: lo reconstruye con velas de 1 minuto
            b = self._barras(s, p["f"], int(p["visto"]) + 1, 960 if p["f"] != f else min(960, int(m)), "sip" if p["f"] != f else "iex")
            for t, o, h, l, c in b:
                y = minuto(p, o, h, l, c, movil) or ((c, "fin del día") if t >= fin - 1 else None)
                if y:
                    return self._salir(k, s, *y)
                p["ultimo"] = c
            if p["f"] != f or m >= (cierre or 960):
                if not b and p["f"] == f and m < 1080:
                    raise ValueError("espero los últimos precios del día para cerrar")
                return self._salir(k, s, p["ultimo"], "fin del día")
            p.update(visto=m, min=int(m), extremo=p["ultimo"])
        if x:
            d = p["lado"]
            if int(m) != p["min"]:
                seguir(p, p["extremo"], movil)
                p.update(min=int(m), extremo=x)
            p.update(ultimo=x, visto=m, extremo=max(p["extremo"] * d, x * d) * d)
            if (x - p["stop"]) * d <= 0:
                return self._salir(k, s, x, "stop móvil" if (p["stop"] - p["precio"]) * d > -0.999 * p["r"] else "stop")
            if (x - p["meta"]) * d >= 0:
                return self._salir(k, s, x, "meta")
        if m >= fin:
            self._salir(k, s, p["ultimo"], "fin del día")

    def paso(self):
        if not self.opc.api:
            return 30
        self.day._reloj()
        f, mm = self.day._ahora()
        m, seg, cierre, A = int(mm), mm % 1 * 60, self.day._sesion(f), self.e["cuentas"]
        en = bool(cierre and 570 <= mm < cierre)
        abiertas = any(a["pos"] for a in A.values())
        busca = self.e["activo"] and en and self.day.reloj["is_open"] and m < min(900, cierre - 60)
        x = self._mirar() if en and (abiertas or busca) else {}
        s = self._senales(f, m, seg) if busca and m > 570 and self.hecho != (f, m) and seg >= 3 else None  # se pide sin bloquear el panel
        with self.lock:
            for k, a in A.items():
                for q in list(a["pos"]):
                    self._cuidar(k, q, x.get(q), f, mm, cierre)
            if s is not None:
                self.hecho, (f2, m2) = (f, m), self.day._ahora()
                for (k, q), v in s.items():
                    a = A[k]
                    hoy = sum(o["f"] == f and o["sim"] == q for o in a["operaciones"][-20:])
                    if self.e["activo"] and q in x and m2 - m < 1 and q not in a["pos"] and not a["freno"] and hoy < REGLAS[k].maximo:
                        self._entrar(k, q, v, x[q], f, mm)
            self.ok, self.error = time.time(), None
            self.guardar()
        if not en and not self.sola and (not self.detalles or set(REGLAS) - set(self.detalles["reglas"])):  # con la bolsa cerrada, la prueba corre sola si falta alguna regla
            self.sola = True
            self.accion("sc_prueba")
        return 5 if en and (abiertas or busca) else 20 if en else 60

    def ciclo(self):
        time.sleep(8)
        while True:
            espera = 30
            try:
                espera = self.paso()
            except ValueError as x:
                self.error, espera = str(x), 15
            except Exception as x:
                self.error = f"{type(x).__name__}: {x}"
                traceback.print_exc()
            self.despertar.wait(espera)
            self.despertar.clear()

    # ---- panel ----
    def _correr(self):
        try:
            r = correr(self.opc.api, lambda x: self.prueba.update(avance=min(1, x)))
            det = {"t": r["t"], "reglas": r.pop("detalle")}
            with open(self._arch_det() + ".tmp", "w", encoding="utf-8") as f:
                json.dump(det, f, ensure_ascii=False)
            for i in range(20):  # el antivirus de Windows puede retener el archivo un instante
                try:
                    os.replace(self._arch_det() + ".tmp", self._arch_det())
                    break
                except PermissionError:
                    if i == 19:
                        raise
                    time.sleep(0.2)
            self.detalles = det
            with self.lock:
                self.e["prueba"] = r
                self.guardar()
            self.prueba = {}
        except Exception as x:
            traceback.print_exc()
            self.prueba = {"error": str(x)}

    def accion(self, a):
        if a == "sc_prueba":
            if not self.opc.api:
                raise ValueError("primero conecta Alpaca en Opciones")
            if "avance" not in self.prueba:
                self.prueba = {"avance": 0}
                threading.Thread(target=self._correr, daemon=True).start()
            return
        with self.lock:
            if a in ("sc_activar", "sc_pausar"):
                self.e["activo"] = a == "sc_activar"
                self.evento("Scalping activado" if self.e["activo"] else "Scalping en pausa (lo abierto se sigue vigilando)")
            elif a == "sc_cero":
                if any(c["pos"] for c in self.e["cuentas"].values()):
                    raise ValueError("espera a que cierre lo que está abierto")
                if os.path.exists(self.archivo):  # se archiva, no se borra
                    os.replace(self.archivo, os.path.join(self.carpeta, time.strftime("%Y%m%d-%H%M%S-") + "escalper.json"))
                self.e["cuentas"], self.e["eventos"] = {k: self._nueva() for k in REGLAS}, []
                self.evento("Cuentas de scalping nuevas")
            else:
                raise ValueError("acción desconocida")
            self.guardar()
        self.despertar.set()

    def _velas(self, sim, f, hoy, m):
        """Velas de 1 minuto de una sesión, desde las 9:00. Las de hoy se completan con los precios gratis; las de otros días se guardan en memoria."""
        g, ahora = self.g.get((sim, f)), time.time()
        if f != hoy:
            if not g:
                g = self.g[sim, f] = {"v": self._barras(sim, f, 540, 960, "sip")}
                for q in list(self.g)[:-24]:
                    del self.g[q]
            return g["v"]
        if not g:
            g = self.g[sim, f] = {"todas": [], "gratis": [], "t1": 0, "t2": 0}
        elif "todas" not in g:
            return g["v"]
        if ahora - g["t1"] > 60 and min(960, int(m) - 17) > 540:
            g["todas"], g["t1"] = self._barras(sim, f, 540, min(960, int(m) - 17), "sip"), ahora
        u = g["todas"][-1][0] if g["todas"] else 539
        if u < 959 and ahora - g["t2"] > 15:
            g["gratis"], g["t2"] = self._barras(sim, f, u + 1, min(960, int(m) + 1), "iex"), ahora
        return g["todas"] + [b for b in g["gratis"] if b[0] > u]

    def _repetir(self, k, sim, f, v):
        """Lo que la regla hace ese día con estos precios: (operaciones, {línea: [(minuto, valor)]})."""
        if (sim, f) not in self.rep:
            self.rep[sim, f] = self._preparar(sim, f)
            for q in list(self.rep)[:-12]:
                del self.rep[q]
        L, pre, ses = self.rep[sim, f][k], [b for b in v if b[0] < 570], llenar(v)
        x, z, lin = Medida(k, sim, copy.deepcopy(L)), copy.deepcopy(L), {}
        x.dia(f, pre, ses)
        if hasattr(z.r, "mira"):
            z.abre(pre)
            for b in ses:
                z.vela(*b)
                if (b[0] - 570) % z.r.tam == z.r.tam - 1:
                    for t, y in z.r.mira().items():
                        if y is not None:
                            lin.setdefault(t, []).append((b[0], y))
        return x.res, lin

    def grafico(self, k="control", sim="QQQ", dia="", mover=0):
        """Una sesión con lo que hizo la variante. dia vacío: la última. mover: la sesión anterior (-1) o la siguiente (1)."""
        if not self.opc.api:
            raise ValueError("conecta Alpaca en Opciones")
        if k not in REGLAS or sim not in SIMS or dia and not re.fullmatch(r"\d{4}-\d\d-\d\d", dia):
            raise ValueError("gráfico no válido")
        with self.g_lock:
            self.day._reloj()
            hoy, m = self.day._ahora()
            d, paso, v = date.fromisoformat(dia or hoy), 1 if mover > 0 else -1, []
            if mover:
                d += timedelta(days=paso)
            for _ in range(10):
                f = d.isoformat()
                if f > hoy:
                    raise ValueError("esa es la última sesión")
                if d.weekday() < 5 and (f != hoy or m >= 541):
                    v = self._velas(sim, f, hoy, m)
                    if len(v) > 1:
                        break
                d += timedelta(days=paso)
            else:
                raise ValueError("no hay precios de esos días")
            abierta = f == hoy and m < 960 and bool(self.day.reloj["is_open"])
            res, lin = self._repetir(k, sim, f, v)
        t0 = datetime.fromisoformat(f + "T00:00:00+00:00").timestamp() + 60 * (240 if _verano(date.fromisoformat(f)) else 300)
        ops = [{"lado": a[5], "entrada": t0 + 60 * a[6], "p_entrada": a[7], "salida": t0 + 60 * a[8], "p_salida": a[9], "stop": a[10], "meta": a[11], "veces": a[1], "pct": a[2] * 100,
                "motivo": "sigue abierta" if abierta and a[12] == "fin de los datos" else a[12]} for a in res]
        with self.lock:
            a = self.e["cuentas"][k]
            vivas = [{"lado": o["lado"], "entrada": o["entrada"], "p_entrada": o["p_entrada"], "salida": o["salida"], "p_salida": o["p_salida"], "stop": o.get("stop"), "meta": o.get("meta"),
                      "veces": o["veces"], "pct": o["cambio"] * 100, "motivo": o["motivo"]} for o in a["operaciones"] if o["f"] == f and o["sim"] == sim]
            p = a["pos"].get(sim)
            if p and p["f"] == f:
                g = rinde(p, p["ultimo"])
                vivas.append({"lado": p["lado"], "entrada": p["t"], "p_entrada": p["precio"], "salida": time.time(), "p_salida": p["ultimo"], "stop": p["stop"], "meta": p["meta"],
                              "veces": g / (p["r"] / p["precio"]), "pct": g * parte(p) * 100, "motivo": "sigue abierta"})
        r = DayTrading._limites([b for b in v if b[0] < 570]) if issubclass(REGLAS[k], Ruptura) and sum(b[0] < 570 for b in v) >= 20 and v[-1][0] >= 570 else None
        return {"k": k, "sim": sim, "f": f, "hoy": f == hoy, "vivo": abierta, "velas": [[t0 + 60 * b[0], *b[1:5]] for b in v], "alto": r and r[0], "bajo": r and r[1], "ops": ops, "vivas": vivas,
                "lineas": [[t, [[t0 + 60 * q, round(y, 3)] for q, y in z]] for t, z in lin.items()]}

    def detalle(self, k):
        """La cuenta de la variante en los años de la prueba, junto a la del control, y sus resultados por grupos."""
        if k not in REGLAS:
            raise ValueError("variante desconocida")
        d = self.detalles
        with self.lock:
            a, viva, s = self.e["cuentas"][k], [], self.e.get("capital", CAPITAL)
            for o in a["operaciones"]:
                s += o["neto"]
                viva.append([o["salida"], round(s, 2)])
        return {"k": k, "viva": viva, "t": d and d["t"], "corte": CORTE, "control": d and d["reglas"]["control"]["curva"], "prueba": d and d["reglas"].get(k)}

    def estado(self):
        with self.lock:
            pr, filas, ops, vivo = self.e["prueba"], [], [], {}
            for k, a in self.e["cuentas"].items():
                vivo[k] = tramo([(o["f"], o["veces"], o["cambio"], o["filtro"]) for o in a.get("previas", []) + a["operaciones"]])
            for k, r in REGLAS.items():
                a, h = self.e["cuentas"][k], pr and pr["reglas"].get(k)
                peor = min(h["antes"].get("media", -9), h["reciente"].get("media", -9)) if h else None
                falta = None
                if k != "control":
                    falta = {"vivo": fallas(vivo[k], vivo["control"], False)}
                    if h:
                        c = pr["reglas"]["control"]
                        falta.update(antes=fallas(h["antes"], c["antes"]), reciente=fallas(h["reciente"], c["reciente"]))
                filas.append({"id": k, "nombre": r.nombre, "velas": r.tam, "fin": r.fin, "maximo": r.maximo, "meta": r.meta, "movil": r.movil, "texto": r.texto, "fuente": r.fuente, "valor": self._valor(k),
                              "freno": a["freno"], "vivo": vivo[k], "prueba": h, "falta": falta, "peor": peor,
                              "pos": [{**p, "sim": s, "neto": p["usd"] * rinde(p, p["ultimo"])} for s, p in a["pos"].items()]})
                ops += [{**o, "nombre": r.nombre} for o in a["operaciones"][-30:]]
            curva, total = [], self.e.get("capital", CAPITAL) * len(filas)
            for o in sorted((o for a in self.e["cuentas"].values() for o in a["operaciones"]), key=lambda o: o["salida"]):
                total += o["neto"]
                curva.append([o["salida"], round(total, 2)])
            filas.sort(key=lambda x: (x["id"] != "control", -(x["peor"] or 0)))  # el control arriba; luego, la que mejor aguantó en su peor etapa
            d = self.day.reloj
            return {"conectada": bool(self.opc.api), "activo": self.e["activo"], "capital": self.e.get("capital", CAPITAL), "costo": COSTO * 100, "necesita": NECESITA, "filas": filas, "curva": curva[-400:],
                    "operaciones": sorted(ops, key=lambda o: -o["salida"])[:40], "eventos": self.e["eventos"][:10], "avance": self.prueba.get("avance"), "falla": self.prueba.get("error"),
                    "probada": pr and {"t": pr["t"], "dias": pr["dias"]}, "error": self.error, "ok": self.ok, "abierto": bool(d and d["is_open"])}
