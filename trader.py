"""Regla Trader: la vela del día decide el plan y luego se exigen varias confirmaciones antes de comprar. Solo simulado."""

PIDE = 4  # confirmaciones mínimas de 5
PLANES = {"ruptura": {"meta": 150.0, "giro": 10}, "rebote": {"meta": 60.0, "giro": 5}, "continuación": {"meta": 100.0, "giro": 7}}


def _al_reves(v):
    """El mismo gráfico boca abajo: así cada regla de compra sirve igual para las puts."""
    return [[b[0], -b[1], -b[3], -b[2], -b[4]] + list(b[5:]) for b in v]


def vela(v, atr):
    """(nombre al alza, nombre a la baja, plan) de la última vela, o None."""
    (_, o1, h1, l1, c1), (_, o2, h2, l2, c2), (_, o, h, l, c) = (b[:5] for b in v[-3:])
    r, cuerpo = h - l, abs(c - o)
    if r <= 0 or c <= o and not (min(o, c) - l > 2 * cuerpo and r > 0.6 * atr):
        return None
    if c > o and cuerpo >= 0.65 * r and r >= 1.3 * atr and c >= h - 0.15 * r:
        return "Vela de fuerza alcista", "Vela de fuerza bajista", "ruptura"
    if c > o and c2 < o2 and c >= o2 and o <= c2 and cuerpo >= 0.5 * atr:
        return "Envolvente alcista", "Envolvente bajista", "rebote"
    if c > o and c1 < o1 and o1 - c1 >= 0.6 * atr and abs(c2 - o2) <= 0.3 * atr and c > (o1 + c1) / 2:
        return "Estrella de la mañana", "Estrella de la tarde", "rebote"
    if min(o, c) - l >= 2 * max(cuerpo, 0.05 * r) and h - max(o, c) <= 0.25 * r and r >= 0.8 * atr:
        return "Martillo", "Estrella fugaz", "rebote"
    if c > o and h2 <= h1 and l2 >= l1 and c > h1:
        return "Salida de vela interior al alza", "Salida de vela interior a la baja", "continuación"
    return None


def _atr(v):
    return sum(max(v[i][2], v[i - 1][4]) - min(v[i][3], v[i - 1][4]) for i in range(-15, -1)) / 14


def _rsi(c, n=14):
    g = sum(max(0, b - a) for a, b in zip(c[-n - 1:], c[-n:]))
    p = sum(max(0, a - b) for a, b in zip(c[-n - 1:], c[-n:]))
    return 100 * g / (g + p) if g + p else 50


def evaluar(v, mercado):
    """La última vela cerrada. mercado: True si SPY está sobre su media de 50, False si está debajo, None si no se sabe."""
    if len(v) < 60:
        return None
    a = _atr(v)
    if a <= 0:
        return None
    for tipo, w in (("call", v), ("put", _al_reves(v))):
        k = vela(w, a)
        if not k:
            continue
        x, alza, plan = [b[4] for b in w[-60:]], tipo == "call", k[2]
        c, m20, m50 = x[-1], sum(x[-20:]) / 20, sum(x[-50:]) / 50
        m50v = sum(x[-60:-10]) / 50
        r = _rsi([b[4] for b in v[-16:]])
        r = r if alza else 100 - r
        rel = v[-1][6] / (sum(b[6] for b in v[-21:-1]) / 20 or 1) if len(v[-1]) > 6 else 0
        lado, sobre, max20 = ("alcista", "sobre", "máximo") if alza else ("bajista", "bajo", "mínimo")
        volumen, mer = (f"Volumen mayor de lo normal ({rel:.1f} veces)", rel >= 1.2), (f"El mercado (SPY) acompaña, {lado}", mercado is not None and mercado == alza)
        if plan == "ruptura":
            pru = [(f"Cerró {sobre} su {max20} de 20 días", c > max(b[2] for b in w[-21:-1])), (f"Está {sobre} su media de 50", c > m50), volumen,
                   ("Tiene fuerza sin estar agotada (RSI)", 50 <= r <= 75), mer]
        elif plan == "rebote":
            suelo = min(b[3] for b in w[-21:-1])
            cerca = min(abs(w[-1][3] - suelo), abs(w[-1][3] - m50)) <= a
            pru = [(f"Está junto a {'un soporte' if alza else 'una resistencia'}", cerca), (f"La tendencia larga es {lado}", m50 > m50v),
                   ("Venía de un movimiento en contra (RSI)", _rsi([b for b in x[-16:-1]]) < 45), volumen, mer]
        else:
            pru = [(f"Está {sobre} su media de 20", c > m20), (f"Está {sobre} su media de 50", c > m50), (f"La media de 20 va {'por encima' if alza else 'por debajo'} de la de 50", m20 > m50),
                   volumen, mer]
        n = sum(ok for _, ok in pru)
        return {"tipo": tipo, "vela": k[0] if alza else k[1], "plan": plan, "pruebas": pru, "n": n, "vale": n >= PIDE,
                "parte": 1.0 if n == 5 else 0.5, "fuerza": n + min(rel, 5) / 10, **PLANES[plan]}
    return None


def alcista(spy):
    return None if len(spy) < 50 else spy[-1][4] > sum(b[4] for b in spy[-50:]) / 50
