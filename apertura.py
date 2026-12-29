"""Prueba del rango de apertura (reel de fx.asimetrico). Solo mide; el bot no opera con esto.

1. La primera vela de 15 minutos (9:30 a 9:45 de Nueva York) marca el rango. 2. Si otra vela de 15 minutos cierra fuera, ese es el lado del día.
3. Se espera a que el precio vuelva al rango y aparezca una vela de rechazo de 1 minuto. 4. Stop de 0.1 % (unos 20 a 25 puntos del Nasdaq) y meta de tres veces el riesgo."""
import math, time
from datetime import date, datetime, timedelta, timezone

import opciones

SIMBOLOS, ANOS, STOP, META, COSTO = ("SPY", "QQQ"), 2, 0.001, 3.0, 0.0001


def _verano(d):
    """Horario de verano de Nueva York: del segundo domingo de marzo al primero de noviembre."""
    a = date(d.year, 3, 8)
    b = date(d.year, 11, 1)
    return a + timedelta(days=(6 - a.weekday()) % 7) <= d < b + timedelta(days=(6 - b.weekday()) % 7)


def sesiones(filas):
    """{día: [(minuto, a, m, n, c)]} solo de 9:30 a 16:00. filas: (iso UTC, a, m, n, c)."""
    out, des = {}, {}
    for t, o, h, l, c in filas:
        d = t[:10]
        if d not in des:
            des[d] = 240 if _verano(date.fromisoformat(d)) else 300
        m = int(t[11:13]) * 60 + int(t[14:16]) - des[d]
        if 570 <= m < 960:
            out.setdefault(d, []).append((m, o, h, l, c))
    return out


def dia(v, costo=COSTO):
    """Resultado del día en veces el riesgo, o None si no hubo entrada."""
    r = [b for b in v if b[0] < 585]
    if len(r) < 12 or len(v) < 300:
        return None
    alto, bajo, lado, fin = max(b[2] for b in r), min(b[3] for b in r), 0, None
    for q in range(585, 690, 15):  # velas de 15 minutos hasta las 11:30
        x = [b for b in v if q <= b[0] < q + 15]
        if x and (x[-1][4] > alto or x[-1][4] < bajo):
            lado, fin = (1 if x[-1][4] > alto else -1), q + 15
            break
    if not lado:
        return None
    borde = alto if lado > 0 else -bajo
    w = [(b[0], b[1], b[2], b[3], b[4]) if lado > 0 else (b[0], -b[1], -b[3], -b[2], -b[4]) for b in v]
    for i in range(20, len(w) - 1):
        m, o, h, l, c = w[i]
        if m < fin or m >= 720:
            continue
        rango, medio = h - l, sum(b[2] - b[3] for b in w[i - 20:i]) / 20
        if not (l <= borde and c > o and rango >= medio and min(o, c) - l >= 0.5 * rango):
            continue
        e = w[i + 1][1]
        riesgo = abs(e) * STOP
        stop, meta = e - riesgo, e + META * riesgo
        for b in w[i + 1:]:
            if b[3] <= stop:  # si en el mismo minuto toca los dos, cuenta el stop
                return (min(b[1], stop) - e) / riesgo - 2 * costo / STOP
            if b[2] >= meta:
                return META - 2 * costo / STOP
            if b[0] >= 955:
                break
        return (b[4] - e) / riesgo - 2 * costo / STOP
    return None


def resumen(x):
    n = len(x)
    if not n:
        return {"n": 0}
    m = sum(x) / n
    k = pico = 1.0
    caida = 0.0
    for r in x:  # arriesgando 1 % de la cuenta en cada una
        k *= 1 + r / 100
        pico = max(pico, k)
        caida = max(caida, 1 - k / pico)
    return {"n": n, "aciertos": 100 * sum(r > 0 for r in x) / n, "media": m, "error": 2 * math.sqrt(sum((r - m) ** 2 for r in x)) / n, "cuenta_pct": (k - 1) * 100, "caida_pct": caida * 100}


def correr(api, avance):
    fin = datetime.now(timezone.utc) - timedelta(minutes=20)
    ini, filas = fin - timedelta(days=365 * ANOS), []
    for k, s in enumerate(SIMBOLOS):
        datos, pag, t0 = [], None, None
        while True:
            d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=s, timeframe="1Min", start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
            datos += [(b["t"], b["o"], b["h"], b["l"], b["c"]) for b in (d.get("bars") or {}).get(s, []) if "13:30" <= b["t"][11:16] < "21:00"]
            if datos:
                avance((k + (datetime.fromisoformat(datos[-1][0].replace("Z", "+00:00")) - ini) / (fin - ini)) / len(SIMBOLOS))
            pag = d.get("next_page_token")
            if not pag:
                break
            time.sleep(0.5)  # deja sitio a las consultas normales del bot
        ses = sesiones(datos)
        fechas = sorted(ses)
        corte = fechas[int(len(fechas) * 0.7)] if fechas else ""
        for nom, costo in (("con costos", COSTO), ("sin costos", 0)):
            r = [(f, dia(ses[f], costo)) for f in fechas]
            filas.append({"sim": s, "caso": nom, "dias": len(fechas), "antes": resumen([x for f, x in r if x is not None and f < corte]), "reciente": resumen([x for f, x in r if x is not None and f >= corte])})
    return {"t": time.time(), "filas": filas, "desde": fechas[0], "corte": corte, "hasta": fechas[-1]}
