"""Lo común de las estrategias de un día sacadas de videos: precios, salida, prueba con años pasados y medida.

Cada estrategia es un módulo con TITULO, SIMBOLOS, MARCO, ANOS, DESDE (minuto de Nueva York) y operacion(velas del día, costo)."""
import time
from datetime import date, datetime, timedelta, timezone

import opciones
from apertura import _verano, resumen

COSTO, MINIMO = 0.0001, 0.0005  # por lado; stop más corto que se acepta
MARCOS = {"1Min": 1, "5Min": 5}


def sesiones(filas, desde=570):
    """{día: [(minuto de Nueva York, a, m, n, c)]} hasta las 16:00. filas: (iso UTC, a, m, n, c)."""
    out, des = {}, {}
    for t, o, h, l, c in filas:
        d = t[:10]
        if d not in des:
            des[d] = 240 if _verano(date.fromisoformat(d)) else 300
        m = int(t[11:13]) * 60 + int(t[14:16]) - des[d]
        if desde <= m < 960:
            out.setdefault(d, []).append((m, o, h, l, c))
    return out


def girar(v, lado):
    return v if lado > 0 else [(m, -o, -l, -h, -c) for m, o, h, l, c in v]


def cerrar(w, i, stop, veces, lado, costo):
    """Entra en la apertura de la vela i, con precios ya girados al alza; sale en el stop, en la meta o antes del cierre."""
    p = w[i][1]
    riesgo = p - stop
    if riesgo < abs(p) * MINIMO:
        return None
    meta, x, m, paso = p + veces * riesgo, None, None, w[1][0] - w[0][0]
    for m, o, h, l, c in w[i:]:
        if l <= stop:  # si la misma vela toca los dos, cuenta el stop
            x = min(o, stop)
            break
        if h >= meta:
            x = meta
            break
        if m >= 960 - 2 * paso - (5 if paso == 1 else 0):
            break
    x = c if x is None else x
    return {"r": (x - p) / riesgo - 2 * costo * abs(p) / riesgo, "riesgo": riesgo / abs(p), "lado": lado, "entra": w[i][0], "sale": m, "p": abs(p), "x": abs(x)}


def descargar(api, sim, marco, ini, fin, avance=lambda x: None):
    datos, pag = [], None
    while True:
        d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=sim, timeframe=marco, start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
        datos += [(b["t"], b["o"], b["h"], b["l"], b["c"]) for b in (d.get("bars") or {}).get(sim) or [] if "12:00" <= b["t"][11:16] < "21:00"]
        if datos:
            avance((datetime.fromisoformat(datos[-1][0].replace("Z", "+00:00")) - ini) / (fin - ini))
        pag = d.get("next_page_token")
        if not pag:
            return datos
        time.sleep(0.5)  # deja sitio a las consultas normales del bot


def correr(api, e, avance):
    """Prueba con años pasados, con y sin costos, partida en 70 % antiguo y 30 % reciente."""
    fin = datetime.now(timezone.utc) - timedelta(minutes=20)
    ini, filas = fin - timedelta(days=365 * e.ANOS), []
    for k, s in enumerate(e.SIMBOLOS):
        ses = sesiones(descargar(api, s, e.MARCO, ini, fin, lambda f: avance((k + f) / len(e.SIMBOLOS))), e.DESDE)
        fechas = sorted(ses)
        corte = fechas[int(len(fechas) * 0.7)]
        for nom, costo in (("con costos", COSTO), ("sin costos", 0)):
            r = [(f, x["r"]) for f in fechas if (x := e.operacion(ses[f], costo))]
            filas.append({"sim": s, "caso": nom, "dias": len(fechas), "todo": resumen([x for _, x in r]), "antes": resumen([x for f, x in r if f < corte]), "reciente": resumen([x for f, x in r if f >= corte])})
    return {"t": time.time(), "filas": filas, "desde": fechas[0], "corte": corte, "hasta": fechas[-1]}
