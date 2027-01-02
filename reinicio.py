"""Empezar de nuevo en todas las cuentas simuladas a la vez. Guarda antes lo que pasó: nada se borra."""
import json, os, shutil, time

MIN, MAX = 50.0, 1e6
ARCHIVOS = ("estado.json", "acciones.json", "opciones.json", "daytrading.json", "escalper.json")


def _corta(c, n=120):
    return c[::max(1, len(c) // n)] + c[-1:] if c else []


def foto(c, a, o, d, s):
    """Resumen de la práctica que termina, con los estados que ya arma cada cuenta."""
    op = lambda que, t0, t1, puso, neto, motivo: {"que": que, "t0": t0, "t1": t1, "puso": puso, "neto": neto, "motivo": motivo}
    lado = {1: "al alza", -1: "a la baja"}
    com, des = 1 - c["cfg"]["comision_pct"] / 100, 1 - c["cfg"]["deslizamiento_pct"] / 100
    precio = lambda k, p: (c["cot"].get(k) or {}).get("bid") or p["ultimo"]
    x = [{"n": "Cripto", "m": "cripto", "cap": c["cfg"]["capital"], "val": c["valor"], "curva": _corta(c["curva"]),
          "ops": [op(y["par"].split("-")[0], y["entrada"], y["salida"], y["usd"], y["neto"], y["motivo"]) for y in c["operaciones"]]
          + [op(k.split("-")[0], p["t"], None, p["usd"], p["cant"] * precio(k, p) * com * des - p["usd"] - p["com"], "abierta al reiniciar") for k, p in c["posiciones"].items()]},
         {"n": "Acciones", "m": "ac", "cap": a["cfg"]["capital"], "val": a["valor"], "curva": _corta(a["curva"]),
          "ops": [op(y["accion"], y["entrada"], y["salida"], y["usd"], y["neto"], y["motivo"]) for y in a["operaciones"]]
          + [op(p["sim"], p["t"], None, p["usd"], p["neto"], "abierta al reiniciar") for p in a["posiciones"]]},
         {"n": "Opciones", "m": "op", "cap": o["cfg"]["capital"], "val": o["valor"], "curva": _corta(o["curva"]),
          "ops": [op(y["nombre"], y["entrada"], y["salida"], y["costo"], y["neto"], y["motivo"]) for y in o["operaciones"]]
          + [op(p["nombre"], p["t"], None, p["costo"], p["neto"], "abierta al reiniciar") for p in o["posiciones"]]},
         {"n": "Day trading", "m": "dt", "cap": d["capital"], "val": d["valor"], "curva": _corta(d["curva"]),
          "ops": [op(f"{y['sim']} {lado[y['lado']]}", y["entrada"], y["salida"], y["usd"], y["neto"], y["motivo"]) for y in d["operaciones"]]
          + ([op(f"{d['pos']['sim']} {lado[d['pos']['lado']]}", d["pos"]["t"], None, d["pos"]["usd"], d["pos"]["neto"], "abierta al reiniciar")] if d["pos"] else [])},
         {"n": "Scalping", "m": "sc", "cap": s["capital"] * len(s["filas"]), "val": sum(f["valor"] for f in s["filas"]), "curva": _corta(s["curva"]),
          "ops": [op(f"{y['sim']} {lado[y['lado']]}", y["entrada"], y["salida"], y["usd"], y["neto"], y["motivo"]) for y in s["operaciones"]]
          + [op(f"{p['sim']} {lado[p['lado']]}", p["t"], None, p["usd"], p["neto"], "abierta al reiniciar") for f in s["filas"] for p in f["pos"]]}]
    t = [y["curva"][0][0] for y in x if y["curva"]]
    return {"t0": min(t) if t else time.time(), "t1": time.time(), "cuentas": x}


def _todas(e):
    return len(e.get("previas", [])) + len(e["operaciones"])


class Reinicio:
    def __init__(self, carpeta, sim, acc, opc, day, esc):
        self.carpeta, self.archivo = carpeta, os.path.join(carpeta, "etapas.json")
        self.sim, self.acc, self.opc, self.day, self.esc = sim, acc, opc, day, esc
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.etapas = json.load(f)
        except FileNotFoundError:
            self.etapas = []

    def cuentan(self):
        """Operaciones cerradas de cada cuenta, con las de prácticas anteriores; en scalping, las de la regla que más lleva."""
        return {"cripto": _todas(self.sim.e), "ac": _todas(self.acc.e), "op": _todas(self.opc.e), "dt": _todas(self.day.e), "sc": max(_todas(a) for a in self.esc.e["cuentas"].values())}

    def todo(self, capital):
        cap = float(capital)
        if not MIN <= cap <= MAX:
            raise ValueError(f"escribe una cantidad entre {MIN:,.0f} y {MAX:,.0f} dólares")
        s, a, o, d, e = self.sim, self.acc, self.opc, self.day, self.esc
        # mismo orden en que los toma el bot: opciones espera a que acabe su vuelta y desde ahí llama a acciones
        with o.vuelta, o.lock, a.lock, s.lock, d.lock, e.lock:
            for x in (s, a, o, d, e):
                x.guardar()
            copia = os.path.join(self.carpeta, time.strftime("practica-%Y%m%d-%H%M%S"))
            os.makedirs(copia)
            for n in ARCHIVOS:
                shutil.copy2(os.path.join(self.carpeta, n), copia)
            etapas = self.etapas + [foto(s.estado(), a.estado(), o.estado(), d.estado(), e.estado())]
            with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
                json.dump(etapas, f, ensure_ascii=False)
            os.replace(self.archivo + ".tmp", self.archivo)
            self.etapas = etapas
            for x in (s, a, o, d, e):
                x.reiniciar(cap)
                x.evento(f"Práctica nueva con {cap:,.2f} $. La anterior quedó guardada")
                x.guardar()
        o.despertar.set()
