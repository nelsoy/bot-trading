"""Una sola vela al día (reel de davidrosell.pro). Solo mide; el bot no opera con esto salvo en su cuenta de práctica.

1. La vela de 9:30 a 9:35 de Nueva York marca el rango. 2. En 1 minuto, una vela con cuerpo cierra fuera y deja un hueco (Fair Value Gap).
3. El precio vuelve al hueco y una vela envolvente da la entrada. Stop detrás del retroceso y meta de dos veces el riesgo."""
from intradia import COSTO, cerrar, girar

TITULO, SIMBOLOS, MARCO, ANOS, DESDE, META = "Una vela al día: rango de 5 minutos, hueco y envolvente", ("QQQ", "SPY"), "1Min", 6, 570, 2.0
ROMPE, ENTRA = 690, 720  # última hora para romper (11:30) y para entrar (12:00)


def operacion(v, costo=COSTO):
    """La operación del día, o None si no hubo entrada."""
    r = [b for b in v if b[0] < 575]
    if len(r) < 4 or len(v) < 300:
        return None
    alto, bajo = max(b[2] for b in r), min(b[3] for b in r)
    for i in range(len(r), len(v) - 2):
        m, o, h, l, c = v[i]
        if m >= ROMPE:
            return None
        lado = 1 if c > alto else -1 if c < bajo else 0
        if not lado or (c - o) * lado < 0.5 * (h - l) or h == l:
            continue
        w = girar(v, lado)
        if w[i + 1][3] > w[i - 1][2]:  # el hueco se confirma al cerrar la vela siguiente
            break
    else:
        return None
    suelo, techo, toca = w[i - 1][2], w[i + 1][3], None
    for j in range(i + 2, len(w) - 1):
        m, o, h, l, c = w[j]
        if m >= ENTRA or c < suelo:
            return None
        if toca is None and l <= techo:
            toca = j
        a = w[j - 1]
        if toca is not None and j > toca and a[4] < a[1] and c > o and c > a[1]:
            return cerrar(w, j + 1, min(b[3] for b in w[toca:j + 1]), META, lado, costo)
    return None
