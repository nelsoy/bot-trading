"""Prueba del rango de 9:00 a 9:30 en el Nasdaq (reel de Friki del Trading, regla de Gerard García). Solo mide; el bot no opera con esto.

Compra o vende en cuanto el precio rompe el rango, sin esperar cierre. Agrega otra parte igual a 1 vez el stop a favor y otra a media distancia en contra.
Meta de 5 veces el stop, el mismo stop para todo. Se usa QQQ, que sigue al Nasdaq 100: un punto del futuro NQ vale cerca de 1/41 de dólar de QQQ."""
import math, time
from datetime import date, datetime, timedelta, timezone

import opciones
from apertura import _verano, resumen

PUNTO, COSTO, META, DESDE, VIDEO = 1 / 41, 0.0001, 5.0, "2019-01-01", "2023-01-01"
VERSIONES = {1: "Original, stop de 90 puntos", 2: "Versión 2, stop de 90 o el rango si es mayor", 3: "Versión 3, stop en el rango, mínimo 60"}


def distancia(version, medida, precio, ancho):
    """Lo que hay de la entrada al stop. En porcentaje, 90 puntos equivalen a 0.45 % (el Nasdaq a 20,000)."""
    p = (lambda n: n * PUNTO) if medida == "puntos" else (lambda n: n / 20000 * precio)
    return p(90) if version == 1 else max(p(90), ancho) if version == 2 else max(p(60), ancho)


def dia(v, version, medida, promedia, costo=COSTO):
    """Resultado en veces el riesgo máximo del día (todas las partes puestas y stop), o None."""
    pre, ses = [b for b in v if b[0] < 570], [b for b in v if b[0] >= 570]
    if len(pre) < 20 or len(ses) < 200:
        return None
    # antes de abrir hay precios sueltos falsos en las acciones: una mecha no puede pasar de 0.15 % del cuerpo
    alto = max(min(b[2], max(b[1], b[4]) * 1.0015) for b in pre)
    bajo = min(max(b[3], min(b[1], b[4]) * 0.9985) for b in pre)
    for i, b in enumerate(ses):
        if b[0] >= 900:
            return None
        sube, baja = b[2] > alto, b[3] < bajo
        if sube or baja:
            lado = (1 if abs(b[1] - alto) <= abs(b[1] - bajo) else -1) if sube and baja else 1 if sube else -1
            break
    else:
        return None
    w = [(b[0], b[1], b[2], b[3], b[4]) if lado > 0 else (b[0], -b[1], -b[3], -b[2], -b[4]) for b in ses[i:]]
    e = max(w[0][1], alto if lado > 0 else -bajo)
    r = distancia(version, medida, abs(e), alto - bajo)
    stop, meta, favor, contra = e - r, e + META * r, e + r, e - r / 2
    partes, sal = [e], None
    for k, (m, o, h, l, c) in enumerate(w):
        if not k:  # en el minuto de entrada no se sabe qué pasó antes: solo cuenta el cierre
            o, h, l = e, max(e, c), min(e, c)
        if promedia:
            if favor is not None and h >= favor:
                partes.append(max(o, favor))
                favor = None
            if contra is not None and l <= contra:
                partes.append(min(o, contra) if o > stop else o)
                contra = None
        if l <= stop:  # si el mismo minuto toca stop y meta, cuenta el stop
            sal = min(o, stop)
            break
        if h >= meta:
            sal = max(o, meta)
            break
        if m >= 955:
            break
    sal = c if sal is None else sal
    riesgo = 3.5 * r if promedia else r
    return sum(sal - p - costo * (abs(p) + abs(sal)) for p in partes) / riesgo


TARDE = 587  # 9:47: cuando el plan gratis ya entrega el rango completo de todas las bolsas
DEL_BOT = {"punto": "Entra en cuanto rompe, desde las 9:30", "sigue": "Mira a las 9:47 y entra aunque ya haya roto", "salta": "Mira a las 9:47 y descarta el día si ya había roto"}


def dia_bot(v, caso, costo=COSTO):
    """La regla de la cuenta de day trading (versión 2 en porcentaje, una entrada) con lo que se puede saber a cada hora."""
    if caso != "punto":
        pre = [b for b in v if b[0] < 570]
        if caso == "salta" and len(pre) >= 20:
            alto, bajo = max(min(b[2], max(b[1], b[4]) * 1.0015) for b in pre), min(max(b[3], min(b[1], b[4]) * 0.9985) for b in pre)
            if any(b[2] > alto or b[3] < bajo for b in v if 570 <= b[0] < TARDE):
                return None
        v = [b for b in v if not 570 <= b[0] < TARDE]
    return dia(v, 2, "porcentaje", False, costo)


def correr(api, avance):
    fin = datetime.now(timezone.utc) - timedelta(minutes=20)
    ini = datetime.fromisoformat(DESDE + "T00:00:00+00:00")
    casos = [(v, m, p, c) for v in VERSIONES for m in ("puntos", "porcentaje") for p in (True, False) for c in (COSTO, 0)]
    res, cierres, pag, hoy, buf = {c: [] for c in casos}, [], None, None, []
    bot = {(k, c): [] for k in DEL_BOT for c in (COSTO, 0)}

    def cerrar():
        ses = [b for b in buf if b[0] >= 570]
        if len(ses) >= 200:
            cierres.append((hoy, ses[-1][4]))
        for c in casos:
            x = dia(buf, *c)
            if x is not None:
                res[c].append((hoy, x))
        for k in bot:
            x = dia_bot(buf, *k)
            if x is not None:
                bot[k].append((hoy, x))
        time.sleep(0.005)
    while True:
        d = api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols="QQQ", timeframe="1Min", start=ini.strftime("%Y-%m-%dT%H:%M:%SZ"), end=fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      adjustment="split", feed="sip", limit=10000, **({"page_token": pag} if pag else {}))
        for b in (d.get("bars") or {}).get("QQQ", []):
            t = b["t"]
            if not "13:00" <= t[11:16] < "21:00":
                continue
            if t[:10] != hoy:
                if hoy:
                    cerrar()
                hoy, buf, des = t[:10], [], 240 if _verano(date.fromisoformat(t[:10])) else 300
            m = int(t[11:13]) * 60 + int(t[14:16]) - des
            if 540 <= m < 960:
                buf.append((m, b["o"], b["h"], b["l"], b["c"]))
        if hoy:
            avance((datetime.fromisoformat(hoy + "T00:00:00+00:00") - ini) / (fin - ini))
        pag = d.get("next_page_token")
        if not pag:
            break
        time.sleep(0.4)  # deja sitio a las consultas normales del bot
    if hoy:
        cerrar()
    filas = []
    for (v, m, p, c), x in res.items():
        filas.append({"version": VERSIONES[v], "medida": m, "promedia": p, "costos": c > 0, "antes": resumen([q for f, q in x if f < VIDEO]), "video": resumen([q for f, q in x if f >= VIDEO])})
    man = {}
    for k, y in (("antes", [q for f, q in cierres if f < VIDEO]), ("video", [q for f, q in cierres if f >= VIDEO])):
        pico, caida = 0, 0
        for q in y:
            pico = max(pico, q)
            caida = max(caida, 1 - q / pico)
        man[k] = {"pct": (y[-1] / y[0] - 1) * 100, "caida_pct": caida * 100} if y else None
    fb = [{"caso": DEL_BOT[k], "costos": c > 0, "antes": resumen([q for f, q in x if f < VIDEO]), "video": resumen([q for f, q in x if f >= VIDEO])} for (k, c), x in bot.items()]
    return {"t": time.time(), "filas": filas, "bot": fb, "mantener": man, "desde": cierres[0][0], "hasta": cierres[-1][0]}
