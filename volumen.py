"""Zonas de volumen del día anterior (reel sobre hacer tres preguntas antes de operar). Solo mide, salvo en su cuenta de práctica.

El video usa órdenes grandes y opciones en vivo, que son datos de pago. Aquí se prueba la parte que se puede calcular gratis:
1. Hacia dónde: a las 10:00 de Nueva York el precio tiene que estar fuera de la zona donde se hizo el 70 % del volumen de ayer. 2. Dónde: el borde de esa zona.
3. Cuándo: el precio vuelve al borde y una vela de 5 minutos lo rechaza. Stop detrás del retroceso y meta de dos veces el riesgo. Sin visita a la zona no opera."""
from intradia import COSTO, cerrar, girar

TITULO, SIMBOLOS, MARCO, ANOS, DESDE, META = "Zonas de volumen del día anterior", ("QQQ", "SPY"), "5Min", 7, 570, 2.0
MIRA, ENTRA, PARTE, PASO = 600, 840, 0.7, 0.0002  # 10:00, última entrada (14:00), parte del volumen y ancho de cada nivel


def zonas(v):
    """(borde bajo, precio con más volumen, borde alto) de un día. v: (minuto, a, m, n, c, volumen)."""
    if len(v) < 30:
        return None
    paso, niveles = v[0][1] * PASO, {}
    for m, o, h, l, c, q in v:  # el volumen de cada vela se reparte entre los precios que tocó
        a, b = int(l / paso), int(h / paso)
        for k in range(a, b + 1):
            niveles[k] = niveles.get(k, 0) + q / (b - a + 1)
    total = sum(niveles.values())
    if not total:
        return None
    poc = max(niveles, key=niveles.get)
    a = b = poc
    suma = niveles[poc]
    while suma < PARTE * total:  # crece hacia el lado con más volumen
        x, y = niveles.get(a - 1, 0), niveles.get(b + 1, 0)
        if y >= x and b < max(niveles) or a <= min(niveles):
            b, suma = b + 1, suma + y
        else:
            a, suma = a - 1, suma + x
    return a * paso, (poc + 0.5) * paso, (b + 1) * paso


def operacion(v, costo=COSTO, z=None):
    """La operación del día, o None si no hubo entrada. z: zonas del día anterior."""
    i = next((k for k, b in enumerate(v) if b[0] >= MIRA), None)
    if not z or not i or len(v) < 60:
        return None
    bajo, poc, alto = z
    c = v[i - 1][4]
    lado = 1 if c > alto else -1 if c < bajo else 0
    if not lado:
        return None
    w, borde, fin, toca = girar(v, lado), alto if lado > 0 else -bajo, poc * lado, None
    for j in range(i, len(w) - 1):
        m, o, h, l, c = w[j]
        if m >= ENTRA or c < fin:  # tarde, o el precio atravesó la zona
            return None
        if toca is None and l <= borde:
            toca = j
        if toca is not None and c > borde and c > o:
            return cerrar(w, j + 1, min(b[3] for b in w[toca:j + 1]), META, lado, costo)
    return None
