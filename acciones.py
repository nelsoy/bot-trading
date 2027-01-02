"""Acciones del S&P 500 SIMULADAS, en su propia cuenta. Usa los precios que ya lee la parte de opciones; no envía órdenes."""
import csv, json, os, threading, time
from datetime import date, datetime

import agresivo, maquina, motor, opciones

POR_DEFECTO = {"perfil": "prudente", "capital": 5000.0, "riesgo_pct": 1.0, "max_posicion_pct": 25.0, "max_abiertas": 4.0, "stop_atr": 3.0,
               "deslizamiento_pct": 0.05, "caida_max_pct": 15.0}
RANGOS = {"capital": (100, 1e6), "riesgo_pct": (0.1, 5), "max_posicion_pct": (5, 100), "max_abiertas": (1, 8), "stop_atr": (1, 8),
          "deslizamiento_pct": (0, 1), "caida_max_pct": (3, 40)}
DESCRIPCION = ("Vigila las mismas empresas que Opciones. Compra, también fracciones, cuando la acción cierra sobre su máximo de 20 días y su media "
               "de 50. Vende si toca el stop o si cierra bajo su mínimo de 10 días. No cuenta dividendos.")


class Acciones:
    def __init__(self, carpeta, opc):
        self.carpeta, self.archivo, self.opc = carpeta, os.path.join(carpeta, "acciones.json"), opc
        self.lock, self.error, self.avisos = threading.RLock(), None, {}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e = json.load(f)
            self.e["cfg"] = {**POR_DEFECTO, **self.e["cfg"]}
        except FileNotFoundError:
            self.e = self._nuevo(dict(POR_DEFECTO))
        opc.acciones_de = self  # opciones avisa en cada vuelta y pide también los precios de lo que haya aquí

    def _nuevo(self, cfg):
        return {"cfg": cfg, "activo": False, "efectivo": cfg["capital"], "posiciones": {}, "operaciones": [], "curva": [],
                "pico": cfg["capital"], "freno": None, "vistas": {}, "eventos": []}

    def reiniciar(self, capital):
        """Cuenta nueva con otro capital. Lo ya cerrado pasa a "previas", que solo se usa para medir si las reglas aciertan."""
        e = self.e
        self.e = {**self._nuevo({**e["cfg"], "capital": capital}), "activo": e["activo"], "previas": e.get("previas", []) + e["operaciones"]}

    def guardar(self):
        tmp = self.archivo + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.e, f, ensure_ascii=False)
        for _ in range(10):
            try:
                return os.replace(tmp, self.archivo)
            except PermissionError:
                time.sleep(0.1)
        raise OSError("no pude guardar el estado de acciones")

    def evento(self, txt):
        self.e["eventos"] = ([[time.time(), txt]] + self.e["eventos"])[:100]

    def valor(self):
        return self.e["efectivo"] + sum(p["cant"] * p["ultimo"] for p in self.e["posiciones"].values())

    def _fresco(self, s):
        """Hay mercado y el último precio es de hoy."""
        o = self.opc
        return bool(o.reloj and o.reloj["is_open"] and o.cot_dia.get(s) == o._hoy())

    def _calculo(self, s):
        c, v = self.e["cfg"], self.opc.cerradas(s)
        if len(v) < 60 or s not in self.opc.cot:
            raise ValueError("todavía faltan precios de " + s)
        precio = self.opc.cot[s] * (1 + c["deslizamiento_pct"] / 100)
        stop = precio - c["stop_atr"] * motor.atr(v)[-1]
        if c["perfil"] == "agresivo":  # reparte toda la cuenta en partes iguales
            return precio, stop, min(self.valor() / c["max_abiertas"], self.valor() * c["max_posicion_pct"] / 100, self.e["efectivo"]) if stop > 0 else 0
        usd = motor.tamano(self.valor(), self.e["efectivo"], precio, stop, {**c, "comision_pct": 0}) if stop > 0 else 0
        return precio, stop, usd

    def _comprar(self, s, motivo):
        precio, stop, usd = self._calculo(s)
        if usd < motor.MINIMO:
            raise ValueError("no queda dinero simulado para otra compra")
        nota = self.opc.noticias
        if nota and motivo != "a mano":
            nota.revisar(s)
        self.e["efectivo"] -= usd
        self.e["posiciones"][s] = {"cant": usd / precio, "precio": precio, "usd": usd, "stop": stop, "ultimo": self.opc.cot[s],
                                   "t": time.time(), "dia": self.opc._hoy(), "motivo": motivo, "noticia": nota.para(s) if nota else None}
        self.evento(f"Compró {usd:.2f} $ de {s} a {precio:,.2f} ({motivo})")

    def _vender(self, s, motivo):
        e, p = self.e, self.e["posiciones"].pop(s)
        precio = self.opc.cot[s] * (1 - e["cfg"]["deslizamiento_pct"] / 100)
        bruto = p["cant"] * precio
        e["efectivo"] += bruto
        op = {"accion": s, "entrada": p["t"], "salida": time.time(), "p_entrada": p["precio"], "p_salida": precio, "usd": p["usd"],
              "neto": bruto - p["usd"], "motivo": motivo}
        e["operaciones"].append(op)
        self.evento(f"Vendió {s} ({motivo}): {op['neto']:+.2f} $")
        ruta = os.path.join(self.carpeta, "operaciones_acciones.csv")
        try:
            nuevo = not os.path.exists(ruta)
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(list(op))
                w.writerow([datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M:%S") if k in ("entrada", "salida")
                            else round(v, 4) if isinstance(v, float) else v for k, v in op.items()])
        except OSError:
            self.evento("No pude escribir operaciones_acciones.csv (¿está abierto en Excel?). El panel sí guardó la operación.")
        op["noticia"], op["maq"] = p.get("noticia"), p.get("maq")

    def paso(self):
        """La llama opciones después de leer los precios."""
        o = self.opc
        with self.lock:
            e, c = self.e, self.e["cfg"]
            for s, p in list(e["posiciones"].items()):
                p["ultimo"] = o.cot.get(s, p["ultimo"])
                if not self._fresco(s):
                    continue
                v = o.cerradas(s)
                if p["ultimo"] <= p["stop"]:
                    self._vender(s, "stop")
                elif p["motivo"] != "rotación" and v and v[-1][5] >= p["dia"] and opciones.giro(v, "call"):
                    self._vender(s, "giro de la acción")
            val = self.valor()
            e["pico"] = max(e["pico"], val)
            if not e["freno"] and val <= e["pico"] * (1 - c["caida_max_pct"] / 100):
                e["freno"] = "caida"
                self.evento("Freno: la cuenta de acciones llegó a la caída máxima")
            if e["activo"] and not e["freno"] and o.reloj["is_open"] and o._minuto() >= 9 * 60 + 45 and c["perfil"] == "agresivo":
                self._rotar()
            elif e["activo"] and not e["freno"] and o.reloj["is_open"] and o._minuto() >= 9 * 60 + 45:
                for s in o.e["cfg"]["simbolos"]:
                    v = o.cerradas(s)
                    if s in e["posiciones"] or not v or not self._fresco(s) or opciones.dias(o._hoy(), v[-1][5]) > 5:
                        continue
                    if opciones.niveles(v)[3] != "call" or e["vistas"].get(s) == v[-1][5]:
                        continue
                    try:
                        if len(e["posiciones"]) >= c["max_abiertas"]:
                            raise ValueError("ya están abiertas todas las posiciones permitidas")
                        self._comprar(s, "señal")
                        e["vistas"][s] = v[-1][5]
                    except ValueError as x:
                        if self.avisos.get(s) != (v[-1][5], str(x)):
                            self.avisos[s] = (v[-1][5], str(x))
                            self.evento(f"Señal en {s}, sin compra: {x}")
            val = self.valor()
            if not e["curva"] or time.time() - e["curva"][-1][0] >= 900 and abs(e["curva"][-1][1] - val) > 0.004:
                e["curva"] = (e["curva"] + [[time.time(), val]])[-6000:]
            self.guardar()

    def _puestos(self):
        o = self.opc
        v = {s: o.cerradas(s) for s in agresivo.LISTA}
        v = {s: x for s, x in v.items() if x and opciones.dias(o._hoy(), x[-1][5]) <= 5}
        return agresivo.orden(v) if len(v) >= 30 else None

    def _rotar(self):
        """Una vez por semana: vende lo que perdió fuerza y compra lo más fuerte."""
        o, e = self.opc, self.e
        n, sem, pend = int(e["cfg"]["max_abiertas"]), list(date.fromisoformat(o._hoy()).isocalendar()[:2]), False
        if e.get("rot") == sem:
            return
        orden = self._puestos()
        if orden is None:
            return
        for s in [s for s, p in e["posiciones"].items() if p["motivo"] == "rotación" and s not in orden[:n * 2]]:
            if self._fresco(s):
                self._vender(s, "perdió fuerza")
            else:
                pend = True
        for s in [s for s in orden if s not in e["posiciones"]][:max(0, n - len(e["posiciones"]))]:
            if not self._fresco(s):
                pend = True
                continue
            try:
                self._comprar(s, "rotación")
            except ValueError as x:
                self.evento(f"{s} entre las más fuertes, sin compra: {x}")
        if not pend or o._minuto() >= 15 * 60:
            e["rot"] = sem
            self.evento("Revisión semanal hecha. Las más fuertes: " + (", ".join(orden[:n]) or "ninguna; se queda en efectivo"))

    def a_la_vista(self):
        e, o = self.e, self.opc
        if e["cfg"]["perfil"] == "agresivo" and o.reloj:
            return list(dict.fromkeys(list(e["posiciones"]) + (self._puestos() or [])[:6] + o.e["cfg"]["simbolos"]))[:8]
        return list(dict.fromkeys(o.e["cfg"]["simbolos"] + list(e["posiciones"])))

    def accion(self, a, d):
        with self.lock:
            e, s = self.e, d.get("sim")
            if a == "ac_activar":
                if not self.opc.api:
                    raise ValueError("primero conecta Alpaca")
                e["activo"] = True
                self.evento("Acciones simuladas activadas")
                self.opc.despertar.set()
            elif a == "ac_pausar":
                e["activo"] = False
                self.evento("Acciones en pausa (los stops siguen vigilados)")
            elif a == "ac_reanudar":
                e["freno"], e["pico"] = None, self.valor()
                self.evento("Freno quitado a mano")
            elif a in ("ac_comprar", "ac_cerrar"):
                self.opc._listo()
                if a == "ac_cerrar" and s not in e["posiciones"] or a == "ac_comprar" and s not in self.opc.vigilados():
                    raise ValueError("esa acción no está disponible")
                if not self._fresco(s):
                    raise ValueError("el mercado está cerrado; espera a que abra")
                if a == "ac_cerrar":
                    self._vender(s, "manual")
                else:
                    if e["freno"]:
                        raise ValueError("el freno está activo")
                    if s in e["posiciones"] or len(e["posiciones"]) >= e["cfg"]["max_abiertas"]:
                        raise ValueError("ya tienes esa acción o todas las posiciones permitidas")
                    self._comprar(s, "a mano")
            elif a == "ac_config":
                nuevo = dict(e["cfg"])
                perfil = d.get("cfg", {}).get("perfil", nuevo["perfil"])
                if perfil not in agresivo.AJUSTES["acciones"]:
                    raise ValueError("regla no válida")
                for k, v in d.get("cfg", {}).items():
                    if k == "perfil":
                        continue
                    if k not in RANGOS or not RANGOS[k][0] <= float(v) <= RANGOS[k][1]:
                        raise ValueError(f"valor no válido en {k}")
                    nuevo[k] = float(v)
                if nuevo["capital"] != e["cfg"]["capital"]:
                    raise ValueError("para cambiar el capital, usa Empezar de cero")
                if perfil != nuevo["perfil"]:
                    nuevo.update(agresivo.AJUSTES["acciones"][perfil], perfil=perfil)
                    e.pop("rot", None)
                    self.evento("Acciones usa ahora la regla " + ("agresiva" if perfil == "agresivo" else "prudente"))
                e["cfg"] = nuevo
                self.opc.despertar.set()
                self.evento("Ajustes de acciones guardados")
            elif a == "ac_cero":
                cap = float(d.get("capital", e["cfg"]["capital"]))
                if not RANGOS["capital"][0] <= cap <= RANGOS["capital"][1]:
                    raise ValueError("capital no válido")
                for n in ("acciones.json", "operaciones_acciones.csv"):  # se archiva, no se borra
                    r = os.path.join(self.carpeta, n)
                    if os.path.exists(r):
                        os.replace(r, os.path.join(self.carpeta, time.strftime("%Y%m%d-%H%M%S-") + n))
                self.e = self._nuevo({**e["cfg"], "capital": cap})
                self.evento("Cuenta simulada de acciones nueva")
            else:
                raise ValueError("acción desconocida")
            self.guardar()

    def grafico(self, sim):
        g, v = self.opc.grafico(sim, 20, 50), self.opc.cerradas(sim)
        baja = [min(b[3] for b in v[max(0, i - 9):i + 1]) for i in range(len(v))][-len(g["velas"]):]
        with self.lock:
            p, man = self.e["posiciones"].get(sim), None
            if not p and not self.e["freno"] and len(self.e["posiciones"]) < self.e["cfg"]["max_abiertas"]:
                _, stop, usd = self._calculo(sim)
                man = {"usd": usd, "stop": stop} if usd >= motor.MINIMO else None
            m = [y for o in self.e["operaciones"] if o["accion"] == sim for y in ([o["entrada"], o["p_entrada"], "c"], [o["salida"], o["p_salida"], "v"])]
            m += [[p["t"], p["precio"], "c"]] if p else []
            l = g["lineas"]
            if self.e["cfg"]["perfil"] == "agresivo":
                r, plazas = self._puestos() or [], int(self.e["cfg"]["max_abiertas"])
                k = r.index(sim) + 1 if sim in r else None
                sube = (v[-1][4] / v[-1 - agresivo.MESES][4] - 1) * 100 if len(v) > agresivo.MESES else 0
                req = [f"Sube {sube:.1f} % en tres meses: {'cumplido' if sube > 0 else 'no cumplido'}", f"Cerrar sobre la media de 50 ({l[0][1][-1]:,.2f}): {'cumplido' if v[-1][4] > l[0][1][-1] else 'no cumplido'}",
                       f"Estar entre las {plazas} más fuertes{f' (va en el puesto {k})' if k else ''}: {'cumplido' if k and k <= plazas else 'no cumplido'}"]
                return {**g, "pos": dict(p) if p else None, "manual": man, "semanal": True, "marcas": [x for x in m if x[0] >= g["velas"][0][0]], "lineas": [l[0]], "grupos": [["acciones", req]]}
            return {**g, "pos": dict(p) if p else None, "manual": man, "marcas": [x for x in m if x[0] >= g["velas"][0][0]],
                    "lineas": [l[0], ["Nivel de compra", l[1][1]], ["Nivel de venta", baja]], "grupos": [["acciones", g["grupos"][0][1]]]}

    def estado(self):
        o = self.opc
        with self.lock:
            e, ops, val, pico, caida = self.e, self.e["operaciones"], self.valor(), 0, 0
            for _, v in e["curva"] + [[0, val]]:
                pico = max(pico, v)
                caida = max(caida, (pico - v) / pico * 100)
            des = 1 - e["cfg"]["deslizamiento_pct"] / 100
            return {"conectada": bool(o.api), "maquina": maquina.medida(e.get("previas", []) + ops, lambda x: 100 * x["neto"] / x["usd"]), "cfg": e["cfg"], "rangos": RANGOS, "ver": self.a_la_vista(), "descripcion": agresivo.DESC_ACC if e["cfg"]["perfil"] == "agresivo" else DESCRIPCION, "activo": e["activo"], "freno": e["freno"],
                    "valor": val, "efectivo": e["efectivo"], "caida_max": caida, "comisiones": 0, "ops_total": len(ops),
                    "ganadas": sum(x["neto"] > 0 for x in ops), "operaciones": ops[-50:][::-1],
                    "posiciones": [{**p, "sim": s, "neto": p["cant"] * p["ultimo"] * des - p["usd"]} for s, p in e["posiciones"].items()],
                    "curva": e["curva"][::max(1, len(e["curva"]) // 400)] + [[time.time(), val]], "eventos": e["eventos"][:12],
                    "cot": o.cot, "error": self.error or o.error, "ultimo_ok": o.ultimo_ok, "abierto": bool(o.reloj and o.reloj["is_open"]),
                    "abre": o.reloj and o.reloj["next_open"]}
