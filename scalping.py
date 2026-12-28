"""Prueba de scalping de 5 minutos con datos pasados. Solo mide: el bot no opera con esto.
Reglas propias, inspiradas en la idea de no operar cuando el precio va de lado."""
import motor

SEG, DIAS, MEDIA, BANDA, MAX_ATR, META, CALOR = 300, 180, 50, 1.25, 3.0, 2.0, 210
REGLAS = {
    "con": ("Con filtro de lateral", "Compra solo cuando el precio sale por encima de la banda alta después de ir de lado."),
    "sin": ("Sin filtro", "Compra cada vez que el precio cruza por encima de la media de 50."),
}


def senales(regla, v):
    """La posición i solo usa velas hasta i. Devuelve (comprar, banda baja, atr)."""
    c = [x[4] for x in v]
    m, a = motor.ema(c, MEDIA), motor.atr(v)
    com, estado = [False] * len(v), 0
    for i in range(1, len(v)):
        if regla == "sin":
            com[i] = c[i] > m[i] and c[i - 1] <= m[i - 1]
            continue
        nuevo = 1 if c[i] > m[i] + BANDA * a[i] else -1 if c[i] < m[i] - BANDA * a[i] else estado
        if nuevo == 1 and c[i] < m[i] or nuevo == -1 and c[i] > m[i]:
            nuevo = 0  # volvió a la media: lateral, no se opera
        com[i] = nuevo == 1 and estado != 1
        estado = nuevo
    return com, [m[i] - BANDA * a[i] for i in range(len(v))], a


def operar(v, sen, des, ini, fin):
    """Entra en la apertura siguiente. Si una vela toca stop y meta, cuenta el stop."""
    com, baja, at = sen
    ops, pos = [], None
    for i in range(max(ini, 1), fin):
        t, o, h, l, c = v[i][:5]
        if not pos and i > ini and com[i - 1]:
            p, s = o * (1 + des), baja[i - 1]
            if 0 < s < p and p - s <= MAX_ATR * at[i - 1]:
                pos = (p, s, p + META * (p - s), t)
        if pos:
            p, s, g, t0 = pos
            x = min(o, s) if l <= s else g if h >= g else c if i == fin - 1 else None
            if x is not None:
                ops.append({"t": t, "bruto": x * (1 - des) / p - 1, "riesgo": 1 - s / p, "min": (t - t0) / 60 + 5})
                pos = None
    return ops


def resumen(partes, cfg, com):
    netos, finales, caida = [], [], 0.0
    for ops in partes:
        k = pico = 1.0
        for o in ops:
            r = (1 + o["bruto"]) * (1 - com) - 1 - com
            f = min(cfg["max_posicion_pct"] / 100, cfg["riesgo_pct"] / 100 / max(o["riesgo"], 1e-9))
            netos.append(f * r)
            k *= 1 + f * r
            pico = max(pico, k)
            caida = max(caida, (1 - k / pico) * 100)
        finales.append(k)
    gan, per = sum(x for x in netos if x > 0), -sum(x for x in netos if x < 0)
    todas, n = [o for p in partes for o in p], len(netos)
    return {"ops": n, "neto_pct": (sum(finales) / len(finales) - 1) * 100, "factor": gan / per if per else None, "caida_pct": caida,
            "aciertos_pct": 100 * sum(x > 0 for x in netos) / n if n else None,
            "media_pct": 100 * sum(o["bruto"] for o in todas) / n if n else None,
            "minutos": sorted(o["min"] for o in todas)[n // 2] if n else None, "_netos": netos}


def laboratorio(series, cfg, avisar=lambda f: None):
    filas, des = [], cfg["deslizamiento_pct"] / 100
    series = [v for v in series.values() if len(v) > CALOR + 2000]
    if not series:
        raise ValueError("no hay suficientes velas de 5 minutos")
    for j, regla in enumerate(REGLAS):
        ex, fi = [], []
        for v in series:
            s, corte = senales(regla, v), CALOR + int((len(v) - CALOR) * 0.7)
            ex.append(operar(v, s, des, CALOR, corte))
            fi.append(operar(v, s, des, corte, len(v)))
        for com in dict.fromkeys((cfg["comision_pct"], 0.0)):
            a, b = resumen(ex, cfg, com / 100), resumen(fi, cfg, com / 100)
            n = b.pop("_netos")
            a.pop("_netos")
            mc = motor.azar(n, 500)
            if b["ops"] < 100:
                ver, por = "pocos", "Menos de 100 operaciones en el examen: no alcanza para concluir."
            elif a["neto_pct"] > 0 and b["neto_pct"] > 0 and mc is not None and mc < 5:
                ver, por = "pasa", "Ganó en las dos partes y no parece solo suerte."
            else:
                m = [x for x, y in (("perdió en la exploración", a), ("perdió en el examen", b)) if y["neto_pct"] <= 0]
                ver, por = "no", " y ".join(m or ["la ganancia puede ser suerte"]).capitalize() + "."
            filas.append({"regla": regla, "nombre": REGLAS[regla][0], "comision": com, "exploracion": a, "examen": b, "azar_pct": mc,
                          "veredicto": ver, "razon": por})
        avisar((j + 1) / len(REGLAS))
    return filas
