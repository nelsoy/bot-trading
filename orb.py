"""Ruptura de la primera media hora con entrada en el VWAP y stop que sigue (reel de ricotrades21). Solo mide, salvo en su cuenta de práctica.

1. Rango de 9:30 a 10:00 de Nueva York. 2. Una vela cierra fuera. 3. Entra cuando el precio vuelve al VWAP del día, de 10:00 a 12:00.
Stop: 0.25 veces el recorrido diario medio. Al ganar una vez el riesgo sube a la entrada y sigue al máximo a 0.9 veces. Sin meta; cierra a las 15:55.
El video usa velas de 1 minuto y pide que el S&P 500 acompañe; aquí son velas de 5 minutos y sin ese filtro."""
from intradia import COSTO, MINIMO, girar

TITULO, SIMBOLOS, MARCO, ANOS, DESDE = "Primera media hora, vuelta al VWAP y stop que sigue", ("QQQ", "SPY"), "5Min", 7, 570
HISTORIA, VOLUMEN, PARTE, SIGUE = 15, True, 0.25, 0.9


def zonas(dias):
    """Recorrido diario medio de los 14 días anteriores, contando los saltos entre un día y otro."""
    if len(dias) < HISTORIA or not all(dias):
        return None
    t = [max(max(b[2] for b in d), a[-1][4]) - min(min(b[3] for b in d), a[-1][4]) for a, d in zip(dias, dias[1:])]
    return sum(t) / len(t)


def operacion(v, costo=COSTO, z=None):
    r = [b for b in v if b[0] < 600]
    if not z or len(r) < 5 or len(v) < 60:
        return None
    alto, bajo = max(b[2] for b in r), min(b[3] for b in r)
    i = next((k for k in range(len(r), len(v)) if not bajo <= v[k][4] <= alto), None)
    if i is None or v[i][0] >= 715:
        return None
    lado, vw, pv, q = 1 if v[i][4] > alto else -1, [], 0.0, 0.0
    for m, o, h, l, c, n in v:
        pv, q = pv + (h + l + c) / 3 * n, q + n
        vw.append(pv / q if q else c)
    w = girar([b[:5] for b in v], lado)
    j = next((k for k in range(i + 1, len(w)) if w[k][0] < 720 and w[k][3] <= vw[k - 1] * lado), None)  # VWAP ya conocido al cerrar la vela anterior
    if j is None:
        return None
    p, riesgo = min(w[j][1], vw[j - 1] * lado), PARTE * z
    if riesgo < abs(p) * MINIMO:
        return None
    stop, pico, x = p - riesgo, p, None
    for k in range(j, len(w)):
        m, o, h, l, c = w[k]
        if l <= stop:
            x = min(o, stop) if k > j else stop
            break
        if m >= 950:
            break
        if k > j:  # en la vela de entrada no se sabe si el máximo fue antes o después
            pico = max(pico, h)
            if pico >= p + riesgo:
                stop = max(stop, p, pico - SIGUE * riesgo)
    x = c if x is None else x
    return {"r": (x - p) / riesgo - 2 * costo * abs(p) / riesgo, "riesgo": riesgo / abs(p), "lado": lado, "entra": w[j][0], "sale": m, "p": abs(p), "x": abs(x)}
