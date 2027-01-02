"""Comprar al cierre y vender en la apertura (reels de ventus.trades y stellarcapx). Solo mide, salvo en sus cuentas de práctica.

Lleva toda la cuenta y no tiene stop: con la bolsa cerrada no se podría cumplir. Por eso aquí «una vez el riesgo» vale un 1 % del precio."""
from types import SimpleNamespace

from intradia import COSTO

SIMBOLOS, MARCO, ANOS, DESDE, UNO = ("QQQ", "SPY"), "5Min", 7, 570, 0.01


def _operacion(v, costo, z):
    if not z or not v or v[0][0] != 570:
        return None
    p, x = z, v[0][1]
    return {"r": (x / p - 1 - 2 * costo) / UNO, "riesgo": UNO, "lado": 1, "entra": 955, "sale": 570, "p": p, "x": x}


def _cierre(v):
    return v[-1][4] if v else None


def _rojo(v):
    return v[-1][4] if v and v[-1][4] < v[0][1] else None


def _hacer(titulo, zonas):
    return SimpleNamespace(TITULO=titulo, SIMBOLOS=SIMBOLOS, MARCO=MARCO, ANOS=ANOS, DESDE=DESDE, zonas=zonas, operacion=lambda v, costo=COSTO, z=None: _operacion(v, costo, z))


TODAS = _hacer("Comprar al cierre y vender al abrir", _cierre)
ROJAS = _hacer("Lo mismo, solo después de un día en rojo", _rojo)
