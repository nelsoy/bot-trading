"""La regla del 81 % de aciertos (reel de oos.trading). Solo mide, salvo en su cuenta de práctica.

Rango de las dos primeras velas de 15 minutos. Si otra cierra fuera, entra en esa dirección con stop en el otro extremo y una meta muy corta: 10 puntos del Nasdaq.
Sirve para ver por qué acertar mucho no basta cuando una pérdida borra muchas ganancias."""
from intradia import COSTO, cerrar, girar

TITULO, SIMBOLOS, MARCO, ANOS, DESDE = "La del 81 % de aciertos: dos velas y meta corta", ("QQQ", "SPY"), "5Min", 7, 570
META = 0.0004  # 10 puntos con el Nasdaq cerca de 25,000


def operacion(v, costo=COSTO):
    r = [b for b in v if b[0] < 600]
    if len(r) < 5 or len(v) < 60:
        return None
    alto, bajo = max(b[2] for b in r), min(b[3] for b in r)
    for i in range(len(r), len(v) - 1):
        m, c = v[i][0], v[i][4]
        if m >= 900:
            return None
        if m % 15 == 10 and not bajo <= c <= alto:  # cierre de una vela de 15 minutos
            lado = 1 if c > alto else -1
            w = girar(v, lado)
            p, stop = w[i + 1][1], bajo if lado > 0 else -alto
            return cerrar(w, i + 1, stop, META * abs(p) / (p - stop), lado, costo) if p > stop else None
    return None
