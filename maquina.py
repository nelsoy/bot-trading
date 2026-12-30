"""Máquina del tiempo: repite 10,000 veces lo que podría pasar después de cada compra simulada. Solo anota; no compra, no vende y no frena nada.

Cada día inventado es un día real de la misma empresa elegido al azar entre los anteriores a la compra. A esos días se les quita la subida o bajada
media: así el pronóstico es lo que saldría sin ninguna ventaja, y al cerrar operaciones se ve si la regla gana más que eso.
No conoce noticias ni rachas. En opciones estima el valor del contrato con Black-Scholes y volatilidad fija."""
import math, random, time, traceback
from datetime import date, timedelta

import opciones

RECORRIDOS, SEMILLA, MINIMO, TOPE = 10000, 19, 60, 40  # TOPE: sesiones que se siguen en acciones, que no tienen fecha de salida


def dias_reales(v, interes=0.0):
    """(apertura, máximo, mínimo, cierre) de cada día entre el cierre anterior, sin la tendencia media. interes: el anual que ya descuenta el precio de una opción."""
    x = [(b[1] / a[4], b[2] / a[4], b[3] / a[4], b[4] / a[4]) for a, b in zip(v, v[1:]) if a[4] > 0 and b[3] > 0]
    m = sum(q[3] for q in x) / len(x) / math.exp(interes / 252)
    a = sum(q[0] for q in x) / len(x)  # la apertura se centra aparte: si no, vender al abrir saldría sesgado
    return [(o / a, max(h / m, o / a), min(l / m, o / a), c / m) for o, h, l, c in x]


def _resumen(res, motivos):
    n, res = len(res), sorted(res)
    return {"gana": round(100 * sum(x > 0 for x in res) / n, 1), "media": round(100 * sum(res) / n, 2), "malo": round(100 * res[int(n * 0.05)], 1),
            "medio": round(100 * res[n // 2], 1), "bueno": round(100 * res[int(n * 0.95)], 1), "motivos": {k: round(100 * x / n, 1) for k, x in motivos.items()}, "n": n, "semilla": SEMILLA}


def accion(v, S, pagado, stop, des=0.0005, giro=10, n=RECORRIDOS):
    """v: velas cerradas antes de la compra. S: precio de la acción al comprar. giro: días del mínimo que hace vender, o None."""
    if len(v) < MINIMO or not 0 < stop < S:
        return None
    pool, azar = dias_reales(v), random.Random(SEMILLA).choice
    previos, res, mot = [b[3] for b in v[-(giro or 1):]], [], {"stop": 0, "giro": 0, "sigue": 0}
    for _ in range(n):
        c, bajos, sale, fin, por = S, list(previos), False, None, "sigue"
        for _ in range(TOPE):
            o, h, l, q = azar(pool)
            a, l = c * o, c * l
            if a <= stop:
                fin, por = a, "stop"
            elif sale:
                fin, por = a, "giro"
            elif l <= stop:
                fin, por = stop, "stop"
            if fin is not None:
                break
            c *= q
            if giro:
                sale = c < min(bajos)
                bajos.append(l)
                del bajos[0]
        res.append((c if fin is None else fin) * (1 - des) / pagado - 1)
        mot[por] += 1
    return _resumen(res, mot)


def _precio(valor, K, T, iv, tipo, S):
    """Precio de la acción con el que la opción vale eso. Si no lo hay, un extremo que nunca se toca."""
    a, b = S / 20, S * 20
    for _ in range(60):
        m = (a + b) / 2
        if (opciones._bs(m, K, T, iv, tipo)[0] > valor) == (tipo == "call"):
            b = m
        else:
            a = m
    return (a + b) / 2


def opcion(v, S, pagado, K, vence, dia, tipo, stop, meta, salir, giro=10, com=0.65, mitad=0.015, n=RECORRIDOS):
    """pagado: precio de compra (ask). stop y meta en %. salir: días antes del vencimiento en que se vende."""
    hoy, fin = date.fromisoformat(dia), date.fromisoformat(vence)
    if len(v) < MINIMO or pagado <= 0 or (fin - hoy).days <= salir:
        return None
    iv = opciones.vol_implicita(S, K, (fin - hoy).days, pagado / (1 + mitad), tipo)
    if not 0.03 < iv < 3.9:
        return None  # el precio pagado no cuadra con el de la acción
    ses, d = [], hoy  # días de bolsa que quedan: (años al vencimiento, acción en el stop, acción en la meta, ¿toca vender?)
    while not ses or not ses[-1][3]:
        d += timedelta(days=1)
        if d.weekday() < 5:
            q = (fin - d).days
            T = max(q, 0.5) / 365
            ses.append((T, _precio(pagado * (1 - stop / 100) / (1 - mitad), K, T, iv, tipo, S), _precio(pagado * (1 + meta / 100) / (1 - mitad), K, T, iv, tipo, S), q <= salir))
    vale = lambda x, T: opciones._bs(x, K, T, iv, tipo)[0] * (1 - mitad)
    s = 1 if tipo == "call" else -1  # en una put todo se mira al revés
    ses = [(T, a * s, b * s, x) for T, a, b, x in ses]
    pool, azar = dias_reales(v, 0.04), random.Random(SEMILLA).choice
    previos, gasto = [(b[3] if s > 0 else -b[2]) for b in v[-giro:]], com / 100
    res, mot = [], {"meta": 0, "stop": 0, "giro": 0, "tiempo": 0}
    for _ in range(n):
        c, contra, sale = S, list(previos), False
        for T, ps, pm, ultimo in ses:
            o, h, l, q = azar(pool)
            a = c * o
            malo, bueno = (c * l, c * h) if s > 0 else (-c * h, -c * l)
            if ultimo:
                x, por = vale(a, T), "tiempo"
            elif a * s <= ps:
                x, por = vale(a, T), "stop"
            elif a * s >= pm:
                x, por = vale(a, T), "meta"
            elif sale:
                x, por = vale(a, T), "giro"
            elif malo <= ps:  # si el mismo día toca los dos, cuenta el stop
                x, por = pagado * (1 - stop / 100), "stop"
            elif bueno >= pm:
                x, por = pagado * (1 + meta / 100), "meta"
            else:
                c *= q
                sale = c * s < min(contra)
                contra.append(malo)
                del contra[0]
                continue
            break
        res.append((x - 2 * gasto) / pagado - 1)
        mot[por] += 1
    return _resumen(res, mot)


def medida(ops, real):
    """Pronóstico contra resultado de las operaciones cerradas. real(o): ganancia sobre lo invertido, en %."""
    x = sorted(((o["maq"], real(o)) for o in ops if o.get("maq")), key=lambda q: -q[0]["media"])
    if not x:
        return []
    fila = lambda t, y: {"que": t, "n": len(y), "gana_p": sum(m["gana"] for m, _ in y) / len(y), "gana_r": 100 * sum(r > 0 for _, r in y) / len(y),
                         "media_p": sum(m["media"] for m, _ in y) / len(y), "media_r": sum(r for _, r in y) / len(y)}
    k = len(x) // 2
    return [fila("Todas", x)] + ([fila("Mitad con mejor pronóstico", x[:k]), fila("Mitad con peor pronóstico", x[k:])] if len(x) >= 10 else [])


class Maquina:
    """Anota el pronóstico en cada compra poco después de hacerla, sin retrasar al bot."""
    def __init__(self, opc, acc):
        self.opc, self.acc, self.saltar = opc, acc, {}

    def _calcular(self, cuenta, k, p):
        o = self.opc
        if cuenta == "acciones":
            v = [b for b in o.cerradas(k) if b[5] < p["dia"]]
            des = self.acc.e["cfg"]["deslizamiento_pct"] / 100
            return accion(v, p["precio"] / (1 + des), p["precio"], p["stop"], des, None if p["motivo"] == "rotación" else 10)
        x, c = opciones.partes(k), o.e["cfg"]
        v = [b for b in o.cerradas(x["sim"]) if b[5] < p["dia"]]
        return opcion(v, p["accion"], p["precio"], x["strike"], x["vence"], p["dia"], x["tipo"], c["stop_pct"], p.get("meta", c["meta_pct"]), c["salir_dias"], p.get("giro") or o._regla()["giro"], c["comision"])

    def paso(self):
        if not self.opc.reloj:
            return
        for cuenta, dueno in (("opciones", self.opc), ("acciones", self.acc)):
            with dueno.lock:
                faltan = [(k, dict(p)) for k, p in dueno.e["posiciones"].items() if not p.get("maq")]
            for k, p in faltan:
                if time.time() < self.saltar.get((cuenta, k, p["t"]), 0):
                    continue
                m = self._calcular(cuenta, k, p)
                if not m:  # faltan precios: se intenta otra vez más tarde
                    self.saltar[cuenta, k, p["t"]] = time.time() + 1800
                    continue
                with dueno.lock:
                    q = dueno.e["posiciones"].get(k)
                    if q and q["t"] == p["t"]:
                        q["maq"] = m
                        dueno.guardar()

    def ciclo(self):
        while True:
            time.sleep(20)
            try:
                self.paso()
            except Exception:
                traceback.print_exc()
                time.sleep(300)
