"""Prueba de la zona de ruido con VWAP (Zarattini, Aziz y Barbon, 2024). Solo mide; el bot no opera con esto.

Para cada minuto, la zona es lo que el precio suele alejarse de la apertura a esa hora, según los 14 días anteriores. Cada media hora, de 10:00 a 15:30:
compra si el precio está sobre la zona y vende si está por debajo. Sale si vuelve a la zona o cruza el VWAP, y cierra todo al final del día."""
import math, time
from collections import deque
from datetime import date, datetime, timedelta, timezone

import opciones
from apertura import _verano

SIMBOLOS, DESDE, PUBLICADO, DIAS, COSTO = ("QQQ", "SPY"), "2019-01-01", "2024-06-01", 14, 0.0001


def llenar(v):
    """390 minutos seguidos [(a, m, n, c, volumen)]. Un minuto sin operaciones repite el último cierre."""
    d, out, ult = {b[0]: b for b in v}, [], v[0][1]
    for m in range(570, 960):
        b = d.get(m)
        out.append((b[1], b[2], b[3], b[4], b[5]) if b else (ult, ult, ult, ult, 0))
        ult = out[-1][3]
    return out


def dia(v, zona, previo, costo=COSTO):
    """(resultado del día sobre lo invertido, operaciones). Decide con el minuto ya cerrado y ejecuta en la apertura del siguiente."""
    a0, pv, vol, vwap = v[0][0], 0.0, 0.0, []
    for o, h, l, c, q in v:
        pv, vol = pv + (h + l + c) / 3 * q, vol + q
        vwap.append(pv / vol if vol else c)
    pos, ent, total, n = 0, 0.0, 0.0, 0
    for k in range(30, 361, 30):
        c, w, x = v[k - 1][3], vwap[k - 1], v[k][0]
        alto, bajo = max(a0, previo) * (1 + zona[k - 1]), min(a0, previo) * (1 - zona[k - 1])
        if pos == 1 and c < max(alto, w) or pos == -1 and c > min(bajo, w):
            total += pos * (x / ent - 1) - 2 * costo
            pos = 0
        if not pos and (c > alto and c > w or c < bajo and c < w):
            pos, ent, n = 1 if c > alto else -1, x, n + 1
    if pos:
        total += pos * (v[-1][3] / ent - 1) - 2 * costo
    return total, n


def resumen(x):
    """x: [(resultado del día, operaciones)]"""
    y = [r for r, n in x if n]
    if not y:
        return {"n": 0}
    m, k, pico, caida = sum(y) / len(y), 1.0, 1.0, 0.0
    for r in y:
        k *= 1 + r
        pico = max(pico, k)
        caida = max(caida, 1 - k / pico)
    return {"n": len(y), "ops": sum(n for _, n in x), "aciertos": 100 * sum(r > 0 for r in y) / len(y), "media": m * 100,
            "error": 200 * math.sqrt(sum((r - m) ** 2 for r in y)) / len(y), "cuenta_pct": (k - 1) * 100, "caida_pct": caida * 100}


def mantener(c):
    pico = caida = 0
    for x in c:
        pico = max(pico, x)
        caida = max(caida, 1 - x / pico)
    return {"pct": (c[-1] / c[0] - 1) * 100, "caida_pct": caida * 100} if c else None


class Marcha:
    """Recibe los días en orden y guarda lo que la regla necesita de los anteriores."""

    def __init__(self):
        self.alej, self.previo, self.res, self.cierres = deque(maxlen=DIAS), None, {COSTO: [], 0: []}, []

    def dia(self, f, buf):
        if len(buf) < 300:  # medio día de bolsa o datos incompletos
            if buf:
                self.previo = buf[-1][4]
            return
        v = llenar(buf)
        if len(self.alej) == DIAS and self.previo:
            zona = [sum(x) / DIAS for x in zip(*self.alej)]
            for c in self.res:
                self.res[c].append((f, dia(v, zona, self.previo, c)))
            self.cierres.append((f, v[-1][3]))
        self.alej.append([abs(b[3] / v[0][0] - 1) for b in v])
        self.previo = v[-1][3]


def correr(api, avance):
    fin, ini, filas, man = datetime.now(timezone.utc) - timedelta(minutes=20), datetime.fromisoformat(DESDE + "T00:00:00+00:00"), [], {}
    for i, s in enumerate(SIMBOLOS):
        M, pag, hoy, buf, des = Marcha(), None, None, [], 0
        while True:
            d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=s, timeframe="1Min", start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
            for b in (d.get("bars") or {}).get(s, []):
                t = b["t"]
                if not "13:30" <= t[11:16] < "21:00":
                    continue
                if t[:10] != hoy:
                    if hoy:
                        M.dia(hoy, buf)
                    hoy, buf, des = t[:10], [], 240 if _verano(date.fromisoformat(t[:10])) else 300
                m = int(t[11:13]) * 60 + int(t[14:16]) - des
                if 570 <= m < 960:
                    buf.append((m, b["o"], b["h"], b["l"], b["c"], b.get("v") or 0))
            if hoy:
                avance((i + (datetime.fromisoformat(hoy + "T00:00:00+00:00") - ini) / (fin - ini)) / len(SIMBOLOS))
            pag = d.get("next_page_token")
            if not pag:
                break
            time.sleep(0.4)  # deja sitio a las consultas normales del bot
        ahora = datetime.now(timezone.utc)
        if hoy and (hoy < ahora.date().isoformat() or ahora.hour >= 22):  # el día en curso no se cuenta a medias
            M.dia(hoy, buf)
        for c, x in M.res.items():
            filas.append({"sim": s, "costos": c > 0, "antes": resumen([r for f, r in x if f < PUBLICADO]), "despues": resumen([r for f, r in x if f >= PUBLICADO])})
        man[s] = {"antes": mantener([c for f, c in M.cierres if f < PUBLICADO]), "despues": mantener([c for f, c in M.cierres if f >= PUBLICADO])}
    return {"t": time.time(), "filas": filas, "mantener": man}
