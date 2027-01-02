"""Prueba de la estrategia del oro (reel de ianfx.oficial). Solo mide; el bot no opera con esto.

1. La primera vela de 15 minutos (9:30 a 9:45 de Nueva York) marca el rango. 2. La primera vela de 15 minutos que cierra fuera da el lado del día.
3. En 5 minutos, la última vela contraria antes del impulso es la zona (order block). 4. Se espera a que el precio vuelva a la zona y a que
cierre más allá del último giro del retroceso (CHoCH). 5. Stop detrás de la zona y meta de dos veces el riesgo.
Usa GLD, el fondo que sigue al oro; QQQ y SPY pasan por lo mismo para ver si la idea sirve fuera del oro."""
from intradia import COSTO, cerrar, girar

TITULO, SIMBOLOS, MARCO, ANOS, DESDE, META = "Oro: rango de las 9:30, order block y CHoCH", ("GLD", "QQQ", "SPY"), "5Min", 7, 480, 2.0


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


def operacion(v, costo=COSTO):
    """La operación del día, o None si no hubo entrada."""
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
    w = girar(v, lado)
    e = entrada(w, ab)
    return cerrar(w, *e, META, lado, costo) if e else None
