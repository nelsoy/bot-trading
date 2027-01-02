"""Prueba de la estrategia del oro (reel de ianfx.oficial). Solo mide; el bot no opera con esto.

1. La primera vela de 15 minutos (9:30 a 9:45 de Nueva York) marca el rango. 2. La primera vela de 15 minutos que cierra fuera da el lado del día.
3. En 5 minutos, la última vela contraria antes del impulso es la zona (order block). 4. Se espera a que el precio vuelva a la zona y a que
cierre más allá del último giro del retroceso (CHoCH). 5. Stop detrás de la zona y meta de dos veces el riesgo.
Usa GLD, el fondo que sigue al oro; QQQ y SPY pasan por lo mismo para ver si la idea sirve fuera del oro."""
import time
from datetime import date, datetime, timedelta, timezone

import opciones
from apertura import _verano, resumen

SIMBOLOS, ANOS, META, COSTO, MINIMO = ("GLD", "QQQ", "SPY"), 7, 2.0, 0.0001, 0.0005  # COSTO por lado; MINIMO: stop más corto que se acepta


def sesiones(filas):
    """{día: [(minuto, a, m, n, c)]} de 8:00 a 16:00, en velas de 5 minutos. filas: (iso UTC, a, m, n, c)."""
    out, des = {}, {}
    for t, o, h, l, c in filas:
        d = t[:10]
        if d not in des:
            des[d] = 240 if _verano(date.fromisoformat(d)) else 300
        m = int(t[11:13]) * 60 + int(t[14:16]) - des[d]
        if 480 <= m < 960:
            out.setdefault(d, []).append((m, o, h, l, c))
    return out


def entrada(w, ab):
    """(vela de entrada, stop) con precios ya girados al alza; ab: índice de la vela que cerró la ruptura."""
    z = next((j for j in range(ab - 1, max(-1, ab - 25), -1) if w[j][4] < w[j][1]), None)
    if z is None:
        return None
    bajo, alto, toca, giro = w[z][3], w[z][2], None, None
    for i in range(ab + 1, len(w) - 1):
        m, _, h, l, c = w[i]
        if m >= 840 or c < bajo:  # pasadas las 14:00 no entra; un cierre detrás de la zona la anula
            return None
        if i - 2 >= ab and w[i - 1][2] > w[i - 2][2] and w[i - 1][2] >= h:
            giro = w[i - 1][2]  # último máximo del retroceso, visto una vela después
        if toca is None and l <= alto:
            toca = i
        if toca is not None and i > toca and giro is not None and c > giro:
            return i + 1, min([bajo] + [b[3] for b in w[toca:i + 1]])
    return None


def dia(v, costo=COSTO):
    """Resultado del día en veces el riesgo, o None si no hubo entrada."""
    r = [b for b in v if 570 <= b[0] < 585]
    if len(r) < 3 or sum(b[0] >= 570 for b in v) < 60:
        return None
    alto, bajo = max(b[2] for b in r), min(b[3] for b in r)
    for q in range(585, 690, 15):  # velas de 15 minutos hasta las 11:30
        x = [k for k, b in enumerate(v) if q <= b[0] < q + 15]
        if x and (v[x[-1]][4] > alto or v[x[-1]][4] < bajo):
            lado, ab = (1 if v[x[-1]][4] > alto else -1), x[-1]
            break
    else:
        return None
    w = v if lado > 0 else [(m, -o, -l, -h, -c) for m, o, h, l, c in v]
    e = entrada(w, ab)
    if not e:
        return None
    i, stop = e
    p = w[i][1]
    riesgo = p - stop
    if riesgo < abs(p) * MINIMO:
        return None
    meta, gasto = p + META * riesgo, 2 * costo * abs(p) / riesgo
    for b in w[i:]:
        if b[3] <= stop:  # si en la misma vela toca los dos, cuenta el stop
            return (min(b[1], stop) - p) / riesgo - gasto
        if b[2] >= meta:
            return META - gasto
        if b[0] >= 950:
            break
    return (b[4] - p) / riesgo - gasto


def correr(api, avance):
    fin = datetime.now(timezone.utc) - timedelta(minutes=20)
    ini, filas = fin - timedelta(days=365 * ANOS), []
    for k, s in enumerate(SIMBOLOS):
        datos, pag = [], None
        while True:
            d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=s, timeframe="5Min", start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
            datos += [(b["t"], b["o"], b["h"], b["l"], b["c"]) for b in (d.get("bars") or {}).get(s, []) if "12:00" <= b["t"][11:16] < "21:00"]
            if datos:
                avance((k + (datetime.fromisoformat(datos[-1][0].replace("Z", "+00:00")) - ini) / (fin - ini)) / len(SIMBOLOS))
            pag = d.get("next_page_token")
            if not pag:
                break
            time.sleep(0.5)  # deja sitio a las consultas normales del bot
        ses = sesiones(datos)
        fechas = sorted(ses)
        corte = fechas[int(len(fechas) * 0.7)]
        for nom, costo in (("con costos", COSTO), ("sin costos", 0)):
            r = [(f, x) for f in fechas if (x := dia(ses[f], costo)) is not None]
            filas.append({"sim": s, "caso": nom, "dias": len(fechas), "todo": resumen([x for _, x in r]), "antes": resumen([x for f, x in r if f < corte]), "reciente": resumen([x for f, x in r if f >= corte])})
    return {"t": time.time(), "filas": filas, "desde": fechas[0], "corte": corte, "hasta": fechas[-1]}
