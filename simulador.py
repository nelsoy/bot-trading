"""Cuenta simulada. Este programa no contiene ninguna función para enviar órdenes reales."""
import csv, json, os, threading, time, traceback
from datetime import datetime

import actualizar, datos, motor, scalping, torneo

POR_DEFECTO = {
    "pares": ["BTC-USD", "ETH-USD", "SOL-USD"], "estrategia": "tendencia", "marco": "6h",
    "capital": 1000.0, "riesgo_pct": 1.0, "max_posicion_pct": 30.0, "stop_atr": 3.0,
    "comision_pct": 0.90, "orden": "espera", "comision_espera_pct": 0.50, "deslizamiento_pct": 0.05, "perdida_dia_pct": 3.0, "caida_max_pct": 15.0,
}
RANGOS = {"capital": (50, 1e6), "riesgo_pct": (0.1, 3), "max_posicion_pct": (5, 33), "stop_atr": (1, 8),
          "comision_pct": (0, 3), "comision_espera_pct": (0, 3), "deslizamiento_pct": (0, 1), "perdida_dia_pct": (0.5, 10), "caida_max_pct": (3, 40)}


def validar(nuevo, base):
    cfg = dict(base)
    for k, v in nuevo.items():
        if k in RANGOS:
            v = float(v)
            a, b = RANGOS[k]
            if not a <= v <= b:
                raise ValueError(f"{k} debe estar entre {a:g} y {b:g}")
            cfg[k] = v
        elif k == "estrategia" and v in motor.ESTRATEGIAS or k == "marco" and v in motor.MARCOS or k == "orden" and v in ("espera", "ya"):
            cfg[k] = v
        else:
            raise ValueError(f"valor no válido en {k}")
    return cfg


CORTOS = {"1m": 60, "5m": 300, "15m": 900}  # velas solo para mirar


class Simulador:
    def __init__(self, carpeta):
        self.carpeta = carpeta
        os.makedirs(carpeta, exist_ok=True)
        self.archivo = os.path.join(carpeta, "estado.json")
        self.velas = datos.Velas(os.path.join(carpeta, "precios"))
        self.lock, self.red = threading.RLock(), threading.Lock()
        self.cot, self.error, self.ultimo_ok = {}, None, None
        self.lab = {"estado": "vacio", "avance": 0, "filas": [], "error": None}
        self.red6 = threading.Lock()  # las velas de 6 h las comparten el torneo y las pruebas
        self.scal, self.torn, self.bolsa, self.regla_acciones = dict(self.lab), dict(self.lab), None, lambda: None
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e = json.load(f)
            self.e["cfg"] = {**POR_DEFECTO, **self.e["cfg"]}
        except FileNotFoundError:
            self.e = self._nuevo(dict(POR_DEFECTO))
        self.e["activo"] = bool(self.e.get("activo"))
        self.e.setdefault("pendientes", {})
        self.act = {"estado": "", "texto": "", "version": actualizar.instalada(), "nueva": None, "notas": []}
        self._revisado = 0
        fallo = os.path.join(carpeta, "actualizacion_fallida.txt")
        if os.path.exists(fallo):
            self.act.update(estado="error", texto=open(fallo, encoding="utf-8").read())
            self.evento(self.act["texto"])
            os.remove(fallo)

    def _nuevo(self, cfg):
        return {"cfg": cfg, "activo": False, "efectivo": cfg["capital"], "posiciones": {}, "operaciones": [],
                "curva": [], "pico": cfg["capital"], "dia": None, "valor_dia": cfg["capital"],
                "vistas": {}, "freno": None, "eventos": [], "pendientes": {}}

    def reiniciar(self, capital):
        """Cuenta nueva con otro capital. Lo ya cerrado pasa a "previas", que solo se usa para medir si las reglas aciertan."""
        e = self.e
        self.e = {**self._nuevo({**e["cfg"], "capital": capital}), "activo": e["activo"], "vistas": e["vistas"], "previas": e.get("previas", []) + e["operaciones"]}

    def guardar(self):
        tmp = self.archivo + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.e, f, ensure_ascii=False)
        for i in range(10):  # el antivirus de Windows puede retener el archivo un instante
            try:
                os.replace(tmp, self.archivo)
                return
            except PermissionError:
                time.sleep(0.1)
        raise OSError("no pude guardar el estado")

    def evento(self, txt):
        self.e["eventos"] = ([[time.time(), txt]] + self.e["eventos"])[:100]

    def valor(self):
        return self.e["efectivo"] + sum(p["cant"] * self.cot.get(k, {}).get("bid", p["ultimo"])
                                        for k, p in self.e["posiciones"].items())

    def _vender(self, par, precio, motivo, limite=False):
        """limite: la orden esperaba en el libro, así que sale a su precio y paga la comisión menor."""
        e, c = self.e, self.e["cfg"]
        p = e["posiciones"].pop(par)
        e["pendientes"].pop(par, None)
        if not limite:
            precio *= 1 - c["deslizamiento_pct"] / 100
        bruto = p["cant"] * precio
        com = bruto * c["comision_espera_pct" if limite else "comision_pct"] / 100
        e["efectivo"] += bruto - com
        op = {"par": par, "entrada": p["t"], "salida": time.time(), "p_entrada": p["precio"], "p_salida": precio,
              "usd": p["usd"], "comisiones": p["com"] + com, "neto": bruto - com - p["usd"] - p["com"],
              "motivo": motivo, "estrategia": p["estrategia"], "marco": p["marco"]}
        e["operaciones"].append(op)
        self.evento(f"Vendió {par} ({motivo}): {op['neto']:+.2f} $")
        ruta = os.path.join(self.carpeta, "operaciones.csv")
        try:
            nuevo = not os.path.exists(ruta)
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(list(op))
                w.writerow([datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M:%S") if k in ("entrada", "salida")
                            else round(v, 6) if isinstance(v, float) else v for k, v in op.items()])
        except OSError:
            self.evento("No pude escribir operaciones.csv (¿está abierto en Excel?). El panel sí guardó la operación.")

    def _esperar(self, par, lado, atr, hasta):
        """Deja la orden en el libro hasta que cierre la vela siguiente; si no se llena, se ejecuta al instante."""
        lim = self.cot[par]["bid" if lado == "compra" else "ask"]
        self.e["pendientes"][par] = {"lado": lado, "limite": lim, "atr": atr, "hasta": hasta, "t": time.time()}
        self.evento(f"Orden de {lado} de {par} esperando a {lim:,.2f}")

    def _pendientes(self, ahora, seg, activo):
        """Se llena solo si el precio pasa de largo por la orden: tocarla no garantiza que te toque a ti."""
        e = self.e
        for p, o in list(e["pendientes"].items()):
            q = self.cot.get(p)
            compra = o["lado"] == "compra"
            if compra and (p in e["posiciones"] or not activo or e["freno"]) or not compra and p not in e["posiciones"]:
                del e["pendientes"][p]
                if compra and p not in e["posiciones"]:
                    self.evento(f"Orden de compra de {p} cancelada: el bot está en pausa o con freno")
            elif not q:
                continue
            elif ahora < o["hasta"]:
                if compra and q["ask"] < o["limite"]:
                    del e["pendientes"][p]
                    self._comprar(p, o["atr"], limite=o["limite"])
                elif not compra and q["bid"] > o["limite"]:
                    self._vender(p, o["limite"], "señal", True)
            elif not compra:
                self._vender(p, q["bid"], "señal")
            elif ahora - o["hasta"] > seg * 0.1:
                del e["pendientes"][p]
                self.evento(f"Orden de compra de {p} vencida: ya es tarde para perseguir el precio")

    def _calculo(self, par, atr, limite=None):
        """Precio, stop y dólares que compraría ahora con los límites de Ajustes."""
        c = self.e["cfg"]
        precio = limite or self.cot[par]["ask"] * (1 + c["deslizamiento_pct"] / 100)
        stop = precio - c["stop_atr"] * atr
        return precio, stop, motor.tamano(self.valor(), self.e["efectivo"], precio, stop, c) if stop > 0 else 0

    def _atr(self, par):
        seg = motor.MARCOS[self.e["cfg"]["marco"]]
        cierre, d = int(time.time()) // seg * seg, dict(self.velas.mem.get(par, {}))
        v = [x for x in motor.agrupar([list(d[k]) for k in sorted(d)], seg) if x[0] + seg <= cierre]
        if len(v) < 30 or cierre - v[-1][0] > 3 * seg:
            raise ValueError("todavía faltan precios recientes de esa moneda; espera un momento")
        return motor.atr(v)[-1]

    def _manual(self, par):
        """Lo que haría el botón Comprar ahora, para enseñarlo antes de pulsarlo."""
        try:
            with self.lock:
                if par in self.e["posiciones"] or par not in self.cot:
                    return None
                precio, stop, usd = self._calculo(par, self._atr(par))
                com = self.e["cfg"]["comision_pct"] / 100
                empate = precio * (1 + com) / ((1 - com) * (1 - self.e["cfg"]["deslizamiento_pct"] / 100))
                return {"usd": usd, "stop": stop, "com": usd * com, "empate": empate} if usd >= motor.MINIMO else None
        except (ValueError, IndexError):
            return None

    def _comprar(self, par, atr, mano=False, limite=None):
        e, c, q = self.e, self.e["cfg"], self.cot[par]
        precio, stop, usd = self._calculo(par, atr, limite)
        if usd < motor.MINIMO and mano:
            raise ValueError("no queda dinero simulado para otra compra")
        if usd < motor.MINIMO:
            self.evento(f"Señal en {par}, pero el tamaño permitido es menor de 10 $")
            return
        com = usd * c["comision_espera_pct" if limite else "comision_pct"] / 100
        e["pendientes"].pop(par, None)
        e["efectivo"] -= usd + com
        e["posiciones"][par] = {"cant": usd / precio, "precio": precio, "usd": usd, "com": com, "stop": stop,
                                "t": time.time(), "ultimo": q["bid"], "estrategia": c["estrategia"], "marco": c["marco"], "mano": mano}
        self.evento(f"Compró {usd:.2f} $ de {par} a {precio:,.2f}{' (a mano)' if mano else ''}")

    def paso(self, ahora=None):
        """Una vuelta: precios, stops, límites y, si cerró una vela, señales."""
        ahora = ahora or time.time()
        with self.lock:
            pares, marco, estr = list(self.e["cfg"]["pares"]), self.e["cfg"]["marco"], self.e["cfg"]["estrategia"]
        cot = {p: datos.cotizacion(p) for p in pares}
        seg = motor.MARCOS[marco]
        cierre = int(ahora) // seg * seg
        with self.lock:
            clave = {p: f"{p}|{marco}|{estr}" for p in pares}
            faltan = [p for p in pares if self.e["activo"] and self.e["vistas"].get(clave[p]) != cierre]
        sen = {}
        if faltan and ahora - cierre >= 5:  # margen para que Coinbase publique la vela
            with self.red:
                for p in faltan:
                    v = self.velas.obtener(p, max(30, motor.CALENTAMIENTO * 2 * seg // 86400))
                    v = [x for x in motor.agrupar([list(x) for x in v], seg) if x[0] + seg <= cierre]
                    if len(v) < motor.CALENTAMIENTO or v[-1][0] + seg != cierre:
                        continue  # la vela todavía no está completa: se reintenta en la próxima vuelta
                    a, b, at = motor.senales(estr, v)
                    sen[p] = (a[-1], b[-1], at[-1])
        with self.lock:
            e = self.e
            self.cot.update(cot)
            for p, pos in e["posiciones"].items():
                if p in cot:
                    pos["ultimo"] = cot[p]["bid"]
            # Los stops funcionan aunque el bot esté en pausa
            for p in list(e["posiciones"]):
                if p in cot and cot[p]["bid"] <= e["posiciones"][p]["stop"]:
                    self._vender(p, cot[p]["bid"], "stop")
            val, hoy = self.valor(), datetime.fromtimestamp(ahora).strftime("%Y-%m-%d")
            if e["dia"] != hoy:
                e["dia"], e["valor_dia"] = hoy, val
                if e["freno"] == "dia":
                    e["freno"] = None
                    self.evento("Nuevo día: se quitó el freno diario")
            e["pico"] = max(e["pico"], val)
            c = e["cfg"]
            if e["freno"] != "caida" and val <= e["pico"] * (1 - c["caida_max_pct"] / 100):
                e["freno"] = "caida"
                self.evento(f"Freno: la cuenta cayó {c['caida_max_pct']:g} % desde su máximo")
            elif not e["freno"] and val <= e["valor_dia"] * (1 - c["perdida_dia_pct"] / 100):
                e["freno"] = "dia"
                self.evento(f"Freno: pérdida diaria de {c['perdida_dia_pct']:g} %")
            self._pendientes(ahora, seg, e["activo"])
            igual = c["marco"] == marco and c["estrategia"] == estr and e["activo"]
            for p, (com, ven, at) in sen.items():
                if not igual:
                    break
                e["vistas"][clave[p]] = cierre
                espera, era = c["orden"] == "espera", e["pendientes"].get(p)
                if p in e["posiciones"]:
                    if ven and espera and not era:
                        self._esperar(p, "venta", at, cierre + seg)
                    elif ven and not espera:
                        self._vender(p, cot[p]["bid"], "señal")
                elif era and (ven or e["freno"]):
                    del e["pendientes"][p]
                    self.evento(f"Orden de compra de {p} cancelada: la señal cambió")
                elif (com or era) and not ven and not e["freno"]:
                    if ahora - cierre <= seg * 0.1:
                        if espera and not era:
                            self._esperar(p, "compra", at, cierre + seg)
                        else:
                            self._comprar(p, era["atr"] if era else at)
                    else:
                        self.evento(f"Señal vieja en {p}: no se persigue el precio")
            if not e["curva"] or ahora - e["curva"][-1][0] >= 900:
                e["curva"] = (e["curva"] + [[ahora, round(self.valor(), 2)]])[-6000:]
            self.error, self.ultimo_ok = None, ahora
            self.guardar()

    def ciclo(self):
        while True:
            try:
                self.paso()
            except Exception as x:  # sin internet o respuesta rara: se reintenta
                traceback.print_exc()
                self.error = f"{type(x).__name__}: {x}"
            time.sleep(20)

    def buscar_version(self):
        self._revisado = time.time()
        self.act.update(estado="buscando", texto="")
        try:
            m = actualizar.buscar()
            self.act.update(estado="hay" if m else "al_dia", nueva=m and m["version"], notas=m["notas"] if m else [])
            return m
        except Exception as x:
            self.act.update(estado="error", texto=str(x))

    def _actualizar(self):
        m = self.buscar_version()
        if not m:
            return
        try:
            self.act["estado"] = "instalando"
            nuevos = actualizar.preparar(m)
            with self.lock:  # nada opera mientras se cambian los archivos
                self.evento(f"Actualizando de {self.act['version']} a {m['version']}")
                self.guardar()
                actualizar.aplicar(nuevos)
                actualizar.entregar()
                os._exit(actualizar.REINICIAR)
        except Exception as x:
            traceback.print_exc()
            try:
                with open(os.path.join(self.carpeta, "error_inicio.txt"), "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "al copiar la actualización\n" + traceback.format_exc() + "\n")
            except OSError:
                pass
            self.act.update(estado="error", texto=str(x))
            if os.path.exists(actualizar.COPIANDO):
                actualizar.entregar()
                os._exit(1)  # quedó a medias: el lanzador restaura el respaldo

    def vigilar_version(self):
        while True:
            if time.time() - self._revisado > 3600 and self.act["estado"] not in ("instalando", "buscando"):
                self.buscar_version()
            time.sleep(60)

    # ---- acciones del panel ----
    def accion(self, a, d):
        with self.lock:
            e = self.e
            if a == "activar":
                e["activo"] = True
                self.evento("Bot simulado activado")
            elif a == "pausar":
                e["activo"] = False
                self.evento("Bot en pausa (los stops siguen vigilados)")
            elif a == "reanudar":
                e["freno"], e["pico"], e["valor_dia"] = None, self.valor(), self.valor()
                self.evento("Freno quitado a mano")
            elif a == "comprar":
                p = d.get("par")
                if p not in e["cfg"]["pares"]:
                    raise ValueError("moneda no válida")
                if p in e["posiciones"]:
                    raise ValueError("ya hay una compra abierta en esa moneda")
                if e["freno"]:
                    raise ValueError("el freno está activo")
                if not self.cot.get(p) or time.time() - (self.ultimo_ok or 0) > 90:
                    raise ValueError("no hay un precio reciente; espera a que vuelva la conexión")
                self._comprar(p, self._atr(p), True)
            elif a == "cerrar":
                if d.get("par") not in e["posiciones"]:
                    raise ValueError("esa posición ya no existe")
                if not self.cot.get(d["par"]) or time.time() - (self.ultimo_ok or 0) > 90:
                    raise ValueError("no hay un precio reciente; espera a que vuelva la conexión")
                self._vender(d["par"], self.cot[d["par"]]["bid"], "manual")
            elif a == "config":
                nuevo = validar(d.get("cfg", {}), e["cfg"])
                if nuevo["capital"] != e["cfg"]["capital"]:
                    raise ValueError("para cambiar el capital, usa Empezar de cero")
                if e["posiciones"] and (nuevo["estrategia"], nuevo["marco"]) != (e["cfg"]["estrategia"], e["cfg"]["marco"]):
                    raise ValueError("cierra las posiciones abiertas antes de cambiar de estrategia")
                if (nuevo["estrategia"], nuevo["marco"], nuevo["orden"]) != (e["cfg"]["estrategia"], e["cfg"]["marco"], e["cfg"]["orden"]):
                    e["pendientes"] = {}
                e["cfg"] = nuevo
                self.evento("Ajustes guardados")
            elif a == "cero":
                cfg = validar({"capital": d.get("capital", e["cfg"]["capital"])}, e["cfg"])
                for n in ("estado.json", "operaciones.csv"):  # se archiva, no se borra
                    r = os.path.join(self.carpeta, n)
                    if os.path.exists(r):
                        os.replace(r, os.path.join(self.carpeta, time.strftime("%Y%m%d-%H%M%S-") + n))
                self.e = self._nuevo(cfg)
                self.evento("Cuenta simulada nueva")
            elif a == "actualizar":
                if not os.environ.get("BOT_LANZADOR"):
                    raise ValueError("abre el bot con INICIAR.bat para poder actualizarlo")
                if self.act["estado"] in ("instalando", "buscando"):
                    raise ValueError("ya se está actualizando")
                self.act.update(estado="buscando", texto="")
                threading.Thread(target=self._actualizar, daemon=True).start()
                return
            elif a == "torneo":
                if self.torn["estado"] == "corriendo":
                    raise ValueError("el torneo ya está corriendo")
                self.torn = {"estado": "corriendo", "avance": 0, "grupos": [], "error": None}
                threading.Thread(target=self._torneo, args=(dict(e["cfg"]),), daemon=True).start()
                return
            elif a == "scalping":
                if self.scal["estado"] == "corriendo":
                    raise ValueError("la prueba ya está corriendo")
                self.scal = {"estado": "corriendo", "avance": 0, "filas": [], "error": None}
                threading.Thread(target=self._scalping, args=(dict(e["cfg"]),), daemon=True).start()
                return
            elif a == "laboratorio":
                if self.lab["estado"] == "corriendo":
                    raise ValueError("la prueba ya está corriendo")
                self.lab = {"estado": "corriendo", "avance": 0, "filas": [], "error": None}
                threading.Thread(target=self._laboratorio, args=(dict(e["cfg"]),), daemon=True).start()
                return
            else:
                raise ValueError("acción desconocida")
            self.guardar()

    def _torneo(self, cfg):
        """También aparte de self.red, para no frenar la vigilancia de los stops."""
        try:
            grupos, avisos = [], []
            if self.bolsa:
                try:
                    v = self.bolsa(torneo.BOLSA, 3900)
                    if v is None:
                        avisos.append("Bolsa: conecta Alpaca para incluirla.")
                    else:
                        v = {s: [b[:5] for b in x] for s, x in v.items() if len(x) > 1000}
                        act = {s: torneo.rendir(x, torneo.ruptura(x, 20, 10, 50, 14, 3), 0.0005) for s, x in v.items()}
                        grupos.append(torneo.grupo("Bolsa", v, act, 252, 0.25, 0.0005))
                except Exception as x:
                    traceback.print_exc()
                    avisos.append(f"Bolsa: no se pudo completar ({x}).")
            velas, dia, act, n = datos.Velas(os.path.join(self.carpeta, "precios"), 21600), {}, {}, len(torneo.CRIPTO)
            costo = (cfg["comision_pct"] + cfg["deslizamiento_pct"]) / 100
            for i, p in enumerate(torneo.CRIPTO):
                with self.red6:
                    x = velas.obtener(p, torneo.DIAS, lambda _, f, i=i: self.torn.update(avance=0.05 + (i + f) / n * 0.88))
                if len(x) > 4000:
                    dia[p] = torneo.diarias(x)
                    act[p] = torneo.rendir(x, torneo.ruptura(x, 48, 24, 200, 14, 3), costo)
            grupos.insert(0, torneo.grupo("Cripto", dia, act, 365, 0.25, costo))
            self.torn = {"estado": "listo", "avance": 1, "grupos": grupos, "avisos": avisos, "error": None, "costo": costo * 100}
            with self.lock:
                self.evento("Torneo de estrategias terminado")
        except Exception as x:
            traceback.print_exc()
            self.torn = {"estado": "error", "avance": 0, "grupos": [], "error": f"{type(x).__name__}: {x}"}

    def _scalping(self, cfg):
        """Aparte de self.red: la descarga es larga y no debe frenar la vigilancia de los stops."""
        try:
            velas, series, n = datos.Velas(os.path.join(self.carpeta, "precios"), scalping.SEG), {}, len(cfg["pares"])
            for i, p in enumerate(cfg["pares"]):
                series[p] = velas.obtener(p, scalping.DIAS, lambda _, f, i=i: self.scal.update(avance=(i + f) / n * 0.85))
            filas = scalping.laboratorio(series, cfg, lambda f: self.scal.update(avance=0.85 + 0.14 * f))
            self.scal = {"estado": "listo", "avance": 1, "filas": filas, "error": None, "cfg": cfg,
                         "desde": min(v[0][0] for v in series.values()), "hasta": max(v[-1][0] for v in series.values())}
            with self.lock:
                self.evento("Prueba de scalping terminada")
        except Exception as x:
            traceback.print_exc()
            self.scal = {"estado": "error", "avance": 0, "filas": [], "error": f"{type(x).__name__}: {x}"}

    def _laboratorio(self, cfg):
        try:
            series, n = {}, len(cfg["pares"])
            with self.red:
                for i, p in enumerate(cfg["pares"]):
                    series[p] = [list(x) for x in self.velas.obtener(
                        p, 730, lambda _, f, i=i: self.lab.update(avance=(i + f) / n * 0.9))]
            filas = motor.laboratorio(series, cfg)
            t = [v[-1][0] for v in series.values()]
            self.lab = {"estado": "listo", "avance": 1, "filas": filas, "error": None,
                        "desde": min(v[0][0] for v in series.values()), "hasta": max(t), "cfg": cfg}
        except Exception as x:
            traceback.print_exc()
            self.lab = {"estado": "error", "avance": 0, "filas": [], "error": f"{type(x).__name__}: {x}"}

    def grafico(self, par, marco):
        with self.lock:
            c = dict(self.e["cfg"])
            if par not in c["pares"] or marco not in motor.MARCOS and marco not in CORTOS:
                raise ValueError("gráfico no válido")
            q = dict(self.cot.get(par, {}))
            pos = self.e["posiciones"].get(par)
            marcas = [m for o in self.e["operaciones"] if o["par"] == par
                      for m in ([o["entrada"], o["p_entrada"], "c"], [o["salida"], o["p_salida"], "v"])]
            if pos:
                marcas.append([pos["t"], pos["precio"], "c"])
            pos = dict(pos) if pos else None
        if marco in CORTOS:
            v = datos.cortas(par, CORTOS[marco])
            if len(v) < 60:
                raise ValueError("Coinbase no devolvió suficientes precios")
            return {"par": par, "marco": marco, "seg": CORTOS[marco], "velas": v[:-1], "actual": v[-1], "lineas": [], "requisitos": None,
                    "manual": self._manual(par), "marco_bot": c["marco"], "pos": pos, "marcas": [m for m in marcas if m[0] >= v[0][0]]}
        seg = motor.MARCOS[marco]
        dias = max(30, motor.CALENTAMIENTO * 2 * seg // 86400)
        if self.red.acquire(timeout=0.5):
            try:
                v = self.velas.obtener(par, dias)
            finally:
                self.red.release()
        else:  # el laboratorio está descargando: usa lo que ya hay
            d = dict(self.velas.mem.get(par, {}))
            v = [d[k] for k in sorted(d) if k > time.time() - dias * 86400]
        cierre = int(time.time()) // seg * seg
        todas = motor.agrupar([list(x) for x in v], seg)
        cerradas = [x for x in todas if x[0] + seg <= cierre]
        if len(cerradas) < 60:
            raise ValueError("todavía no hay suficientes precios; se están descargando")
        lin, req = motor.lineas(c["estrategia"], cerradas)
        actual = next((x for x in todas if x[0] == cierre), None)
        if q:  # vela que se está formando, completada con el precio actual
            p = q["precio"]
            actual = [cierre, actual[1], max(actual[2], p), min(actual[3], p), p, actual[5]] if actual else [cierre, p, p, p, p, 0]
        n = 400
        return {"par": par, "marco": marco, "seg": seg, "velas": cerradas[-n:], "actual": actual,
                "lineas": [[k, x[-n:]] for k, x in lin], "requisitos": req if marco == c["marco"] else None,
                "manual": self._manual(par), "marco_bot": c["marco"], "proximo": cierre + seg, "pos": pos,
                "marcas": [m for m in marcas if m[0] >= cerradas[-n:][0][0]]}

    def estado(self):
        with self.lock:
            e, ops = self.e, self.e["operaciones"]
            val = self.valor()
            pico = caida = 0
            for _, v in e["curva"] + [[0, val]]:
                pico = max(pico, v)
                caida = max(caida, (pico - v) / pico * 100)
            paso = max(1, len(e["curva"]) // 400)
            return {"cfg": e["cfg"], "activo": e["activo"], "freno": e["freno"], "valor": val, "efectivo": e["efectivo"],
                    "caida_max": caida, "comisiones": sum(o["comisiones"] for o in ops) + sum(p["com"] for p in e["posiciones"].values()),
                    "ops_total": len(ops), "ganadas": sum(o["neto"] > 0 for o in ops), "neto_cerrado": sum(o["neto"] for o in ops),
                    "posiciones": e["posiciones"], "pendientes": e["pendientes"], "operaciones": ops[-50:][::-1], "curva": e["curva"][::paso] + [[time.time(), val]],
                    "eventos": e["eventos"][:12], "cot": self.cot, "error": self.error, "ultimo_ok": self.ultimo_ok, "lab": self.lab, "scal": self.scal, "torn": self.torn, "act": self.act,
                    "estrategias": motor.ESTRATEGIAS, "rangos": RANGOS}
