"""Cuentas de práctica para las estrategias de videos que el usuario aplica. Dinero simulado: no envía órdenes.

Al cerrar la bolsa repasa el día vela a vela con la misma regla que se probó y anota lo que habría hecho. Si la PC estuvo apagada, recupera los días que faltan."""
import threading, time, traceback
from datetime import date, datetime, timedelta, timezone

import intradia
from enlaces import clave

CAPITAL, RIESGO = 100.0, 1.0  # dólares al empezar y % de la cuenta que arriesga en cada operación


def anotar(c, f, sim, x):
    """Suma a la cuenta la operación de un día. Nunca usa dinero prestado."""
    usd = c["saldo"] * x["f"] if "f" in x else min(c["saldo"] * RIESGO / 100 / x["riesgo"], c["saldo"])
    neto = usd * x["riesgo"] * x["r"]
    c["saldo"] += neto
    c["ops"].append({"f": f, "sim": sim, "usd": usd, "neto": neto, **{k: x[k] for k in ("r", "lado", "entra", "sale", "p", "x")}})


class Practicas:
    def __init__(self, enlaces, reglas, api):
        self.enl, self.reglas, self.api, self.error, self.despertar = enlaces, reglas, api, None, threading.Event()
        for x in enlaces.hechos.values():  # lo que el usuario pidió y ya está construido empieza solo
            if x.get("prueba") in reglas and enlaces.e["pedidos"].pop(clave(x["url"]), None):
                self.poner(x["prueba"], True)

    def poner(self, k, si):
        if k not in self.reglas:
            raise ValueError("esa estrategia no se puede aplicar todavía")
        with self.enl.lock:
            P = self.enl.e["practicas"]
            if si and not P.get(k, {}).get("activa"):
                P[k] = {**P.get(k, {"capital": CAPITAL, "saldo": CAPITAL, "ops": [], "desde": time.time()}), "activa": True, "hasta": date.today().isoformat(), "dias": P.get(k, {}).get("dias", 0)}
            elif not si and k in P:
                P[k]["activa"] = False
            self.enl.guardar()
        self.despertar.set()

    def paso(self):
        """Solo días ya terminados: desde el siguiente al último visto."""
        ahora = datetime.now(timezone.utc)
        ny = ahora - timedelta(minutes=240 if intradia._verano(ahora.date()) else 300)
        ultimo = ny.date() if ny.hour * 60 + ny.minute >= 980 else ny.date() - timedelta(days=1)  # los precios completos llegan 15 minutos después del cierre
        for k, c in list(self.enl.e["practicas"].items()):
            if not c["activa"] or c["hasta"] >= ultimo.isoformat():
                continue
            g, ini = self.reglas[k], date.fromisoformat(c["hasta"]) + timedelta(days=1)
            fin = min(ahora - timedelta(minutes=16), datetime(ultimo.year, ultimo.month, ultimo.day, 23, 59, tzinfo=timezone.utc))
            if hasattr(g, "practica"):
                d = g.practica(self.api(), c["hasta"], ultimo.isoformat(), fin)
                with self.enl.lock:
                    for f, ops in d:
                        c["dias"] += 1
                        for x in ops:
                            anotar(c, f, x["sim"], x)
                    c["hasta"] = ultimo.isoformat()
                    self.enl.guardar()
                continue
            sim = g.SIMBOLOS[0]
            if hasattr(g, "zonas"):  # necesita también días de bolsa anteriores
                ini -= timedelta(days=6 + 2 * getattr(g, "HISTORIA", 0))
            b = intradia.descargar(self.api(), sim, g.MARCO, datetime(ini.year, ini.month, ini.day, tzinfo=timezone.utc), fin)
            with self.enl.lock:
                for f, v, z in intradia.dias(g, b):
                    if c["hasta"] < f <= ultimo.isoformat():
                        c["dias"] += 1
                        x = intradia.opera(g, v, z)
                        if x:
                            anotar(c, f, sim, x)
                c["hasta"] = ultimo.isoformat()
                self.enl.guardar()

    def ciclo(self):
        time.sleep(30)
        while True:
            try:
                if self.api():
                    self.paso()
                    self.error = None
            except Exception as x:
                traceback.print_exc()
                self.error = str(x)
            self.despertar.wait(600)
            self.despertar.clear()

    def resumen(self):
        return {k: {**{q: c[q] for q in ("activa", "capital", "saldo", "desde", "dias")}, "n": len(c["ops"]), "ganadas": sum(o["neto"] > 0 for o in c["ops"]), "ops": c["ops"][-8:][::-1]} for k, c in self.enl.e["practicas"].items()}
