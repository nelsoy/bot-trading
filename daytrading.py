"""Day trading SIMULADO en su propia cuenta: ruptura del rango de 9:00 a 9:30 en QQQ. Lee precios de Alpaca; no envía órdenes.

Usa la misma regla que se mide en Pruebas (rango_ny, versión 2 en porcentaje y con una sola entrada): entra cuando el precio sale del rango,
stop de 0.45 % o el ancho del rango si es mayor, meta de 5 veces el stop, y todo vendido a las 15:55 de Nueva York. Una entrada al día."""
import csv, json, os, threading, time, traceback
from datetime import date, datetime, timedelta, timezone

import avisos, opciones, rango_ny
from apertura import _verano

SIM, COSTO, META, RIESGO, CAIDA, CAPITAL = "QQQ", rango_ny.COSTO, rango_ny.META, 1.0, 15.0, 5000.0
ABRE, ULTIMA, SALIDA, HUECO, MINIMO, VIVO = 570, 900, 955, 2.0, 20, 15  # VIVO: minutos que bastan con los precios gratis; minutos de Nueva York; HUECO: lo máximo que puede pasar sin mirar el precio
LADO = {1: "al alza", -1: "a la baja"}


def hora(m):
    return f"{int(m) // 60}:{int(m) % 60:02d}"


class DayTrading:
    def __init__(self, carpeta, opc):
        self.carpeta, self.archivo, self.opc = carpeta, os.path.join(carpeta, "daytrading.json"), opc
        self.lock, self.error, self.ok, self.precio = threading.RLock(), None, None, None
        self.reloj, self.reloj_t, self.despertar = None, 0, threading.Event()
        self.g, self.g_lock = {}, threading.Lock()
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e = {**self._nuevo(CAPITAL), **json.load(f)}
        except FileNotFoundError:
            self.e = self._nuevo(CAPITAL)

    @staticmethod
    def _nuevo(capital):
        return {"capital": capital, "activo": True, "saldo": capital, "pico": capital, "freno": False, "pos": None, "operaciones": [], "curva": [], "eventos": [], "dia": None, "compara": [], "cobertura": None}

    def guardar(self):
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.e, f, ensure_ascii=False)
        for _ in range(10):
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.1)
        raise OSError("no pude guardar el estado de day trading")

    def evento(self, txt):
        self.e["eventos"] = ([[time.time(), txt]] + self.e["eventos"])[:60]

    # ---- tiempo: el reloj de Alpaca manda, no el de la PC ----
    def _reloj(self):
        if not self.reloj or time.time() - self.reloj_t > 60:
            r = self.opc.api.reloj()
            t = datetime.fromisoformat(r["timestamp"][:19] + r["timestamp"][-6:])
            self.reloj, self.reloj_t, self.desfase = r, time.time(), t.timestamp() - time.time()

    def _ahora(self):
        """(día, minuto con decimales) en Nueva York."""
        t = datetime.fromtimestamp(time.time() + self.desfase, timezone.utc)
        t -= timedelta(minutes=240 if _verano((t - timedelta(hours=5)).date()) else 300)
        return t.date().isoformat(), t.hour * 60 + t.minute + t.second / 60

    def _sesion(self, hoy):
        """Minuto en que cierra hoy la bolsa, o None si hoy no abre."""
        r = self.reloj
        if not (r["is_open"] or r["next_open"][:10] == hoy or r["next_close"][:10] == hoy or (self.e["dia"] or {}).get("f") == hoy):
            return None
        c = r["next_close"]
        if c[:10] == hoy:
            return int(c[11:13]) * 60 + int(c[14:16])
        return (self.e["dia"] or {}).get("cierre") or 960

    # ---- precios ----
    def _barras(self, f, desde, hasta, feed):
        """Velas de 1 minuto [(minuto, a, m, n, c)] de ese día, de desde a hasta sin incluir hasta."""
        des = 240 if _verano(date.fromisoformat(f)) else 300
        t0 = datetime.fromisoformat(f + "T00:00:00+00:00") + timedelta(minutes=des)
        z = lambda m: (t0 + timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if hasta <= desde:
            return []
        d = self.opc.api.pedir(opciones.DATOS, "/v2/stocks/bars", symbols=SIM, timeframe="1Min", start=z(desde), end=z(hasta - 1), adjustment="raw", feed=feed, limit=10000)
        return sorted((int(b["t"][11:13]) * 60 + int(b["t"][14:16]) - des, b["o"], b["h"], b["l"], b["c"]) for b in (d.get("bars") or {}).get(SIM) or [])

    def _mirar(self):
        """Último precio con menos de 90 segundos, o None."""
        d = (self.opc.api.pedir(opciones.DATOS, "/v2/stocks/snapshots", symbols=SIM, feed="iex") or {}).get(SIM) or {}
        ahora = time.time() + self.desfase
        fresco = lambda x: x.get("t") and ahora - datetime.fromisoformat(x["t"][:19] + "+00:00").timestamp() < 90
        tr, q = d.get("latestTrade") or {}, d.get("latestQuote") or {}
        b, a = float(q.get("bp") or 0), float(q.get("ap") or 0)
        medio = (a + b) / 2 if fresco(q) and 0 < b <= a and (a - b) / a < 0.0005 else None
        self.precio = float(tr["p"]) if tr.get("p") and fresco(tr) else medio
        return self.precio

    @staticmethod
    def _limites(b):
        """Igual que en la prueba: antes de abrir hay precios sueltos falsos, y una mecha no puede pasar de 0.15 % del cuerpo."""
        return max(min(x[2], max(x[1], x[4]) * 1.0015) for x in b), min(max(x[3], min(x[1], x[4]) * 0.9985) for x in b)

    def _rango(self, d, m):
        """Primero con los precios en vivo gratis; desde las 9:46, con los de todas las bolsas."""
        if d["fuente"] == "todas" or d["fuente"] and m < ABRE + 16 or m - d.get("pide", 0) < 1:
            return
        d["pide"] = m
        if m >= ABRE + 16.5:
            b = self._barras(d["f"], 540, ABRE, "sip")
            if len(b) >= MINIMO:
                d.update(fuente="todas", visto=None)  # al cambiar los límites se vuelve a comprobar que no se hayan roto antes
                d["alto"], d["bajo"] = self._limites(b)
        elif not d["fuente"]:
            v = {x[0]: x for x in self._barras(d["f"], 540, ABRE, "iex")}
            for k, (o, h, l, c) in d["muestras"].items():
                v.setdefault(int(k), (int(k), o, h, l, c))
            if len(v) >= VIVO:
                d.update(fuente="parcial")
                d["alto"], d["bajo"] = self._limites(list(v.values()))

    # ---- cuenta ----
    def _bruto(self, p, x):
        return p["cant"] * p["lado"] * (x - p["precio"]) - COSTO * p["cant"] * (p["precio"] + x)

    def valor(self):
        p = self.e["pos"]
        return self.e["saldo"] + (self._bruto(p, p["ultimo"]) if p else 0)

    def _entrar(self, d, x, m, lado):
        r = rango_ny.distancia(2, "porcentaje", x, d["alto"] - d["bajo"])
        usd = min(self.valor() * RIESGO / 100 / (r / x), self.valor())  # arriesga 1 % como máximo y nunca usa dinero prestado
        self.e["pos"] = {"sim": SIM, "lado": lado, "precio": x, "cant": usd / x, "usd": usd, "r": r, "stop": x - lado * r, "meta": x + lado * META * r,
                         "ultimo": x, "t": time.time(), "f": d["f"], "min": m, "visto": m}
        d.update(hecho=True, nota=f"Entró a las {hora(m)} {LADO[lado]}")
        self.evento(f"Day trading: {SIM} {LADO[lado]}, {usd:.2f} $ a {x:,.2f}. Stop {x - lado * r:,.2f}, meta {x + lado * META * r:,.2f}")

    def _salir(self, x, motivo):
        e, p = self.e, self.e["pos"]
        neto = self._bruto(p, x)
        e["saldo"], e["pos"] = e["saldo"] + neto, None
        op = {"sim": SIM, "lado": p["lado"], "entrada": p["t"], "salida": time.time(), "f": p["f"], "p_entrada": p["precio"], "p_salida": x, "usd": p["usd"],
              "neto": neto, "veces": neto / (p["cant"] * p["r"]), "motivo": motivo}
        e["operaciones"].append(op)
        self.evento(f"Day trading: cerró {SIM} ({motivo}): {neto:+.2f} $")
        ruta = os.path.join(self.carpeta, "operaciones_daytrading.csv")
        try:
            nuevo = not os.path.exists(ruta)
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(list(op))
                w.writerow([datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M:%S") if k in ("entrada", "salida") else round(v, 4) if isinstance(v, float) else v for k, v in op.items()])
        except OSError:
            self.evento("No pude escribir operaciones_daytrading.csv (¿está abierto en Excel?). El panel sí guardó la operación.")
        e["pico"] = max(e["pico"], e["saldo"])
        if e["saldo"] <= e["pico"] * (1 - CAIDA / 100):
            e["freno"] = True
            self.evento("Freno: la cuenta de day trading llegó a la caída máxima")
        e["curva"] = (e["curva"] + [[time.time(), e["saldo"]]])[-2000:]

    def _cuidar(self, hoy, m, cierre):
        """Stop, meta y salida del día. Si el bot estuvo sin mirar, reconstruye lo que pasó con las velas de 1 minuto."""
        p = self.e["pos"]
        fin = min(SALIDA, (cierre or 960) - 5)
        if p["f"] != hoy or m - p["visto"] > HUECO or m >= (cierre or 960):
            b = self._barras(p["f"], int(p["visto"]) + 1, 960 if p["f"] != hoy else min(960, int(m)), "sip" if p["f"] != hoy else "iex")
            for t, o, h, l, c in b:
                if p["lado"] < 0:
                    o, h, l, c = -o, -l, -h, -c
                s, g = p["stop"] * p["lado"], p["meta"] * p["lado"]
                x, mot = (min(o, s), "stop") if l <= s else (max(o, g), "meta") if h >= g else (c, "fin del día") if t >= fin else (None, None)
                if mot:
                    return self._salir(x * p["lado"], mot)
                p["ultimo"] = c * p["lado"]
            if p["f"] != hoy or m >= (cierre or 960):
                if not b and p["f"] == hoy and m < 1080:
                    raise ValueError("espero los últimos precios del día para cerrar")
                return self._salir(p["ultimo"], "fin del día")
            p["visto"] = m
        x = self._mirar()
        if x:
            p["ultimo"], p["visto"] = x, m
            if (x - p["stop"]) * p["lado"] <= 0:
                return self._salir(x, "stop")
            if (x - p["meta"]) * p["lado"] >= 0:
                return self._salir(x, "meta")
        if m >= fin:
            self._salir(p["ultimo"], "fin del día")

    def _comparar(self, d):
        """Qué habría dado la prueba ese mismo día, con los precios de todas las bolsas."""
        d["comparado"] = True
        r = rango_ny.dia(self._barras(d["f"], 540, 960, "sip"), 2, "porcentaje", False)
        op = next((o for o in self.e["operaciones"][::-1] if o["f"] == d["f"]), None)
        self.e["compara"] = (self.e["compara"] + [{"f": d["f"], "vivo": op and op["veces"], "prueba": r, "nota": d["nota"]}])[-250:]

    def _cobertura(self, hoy, m):
        """Cuánto se parecen los precios gratis en vivo a los de todas las bolsas entre las 9:00 y las 9:30 del último día."""
        f = date.fromisoformat(hoy) - timedelta(days=0 if m >= ABRE + 17 else 1)
        while f.weekday() > 4:
            f -= timedelta(days=1)
        f = f.isoformat()
        if (self.e.get("cobertura") or {}).get("f") == f:
            return
        a, b = self._barras(f, 540, ABRE, "iex"), self._barras(f, 540, ABRE, "sip")
        r = {"f": f, "gratis": len(a), "todas": len(b)}
        if a and b:
            x, y = self._limites(a), self._limites(b)
            r.update(alto=(x[0] / y[0] - 1) * 100, bajo=(x[1] / y[1] - 1) * 100)
        self.e["cobertura"] = r

    # ---- una vuelta ----
    def paso(self):
        if not self.opc.api:
            return 30
        self._reloj()
        hoy, m = self._ahora()
        with self.lock:
            e, d = self.e, self.e["dia"]
            cierre = self._sesion(hoy)
            if e["pos"]:
                self._cuidar(hoy, m, cierre)
            if d and not d.get("comparado") and not e["pos"] and (d["f"] < hoy or m >= 980):
                try:
                    self._comparar(d)
                except ValueError:
                    pass  # es solo una medición
            if not e["pos"] and not 535 <= m < ABRE + 17:
                try:
                    self._cobertura(hoy, m)
                except ValueError:
                    pass
            if cierre is None:
                self.ok, self.error = time.time(), None
                self.guardar()
                return 60
            if not d or d["f"] != hoy:
                d = e["dia"] = {"f": hoy, "fuente": None, "alto": None, "bajo": None, "muestras": {}, "hecho": False, "visto": None, "nota": "Espera a que sean las 9:00 de Nueva York"}
            d["cierre"] = cierre
            if not e["activo"] and not d["hecho"]:
                d["nota"] = "En pausa"
            if 540 <= m < ABRE:
                x, k = self._mirar(), str(int(m))
                if x:
                    q = d["muestras"].setdefault(k, [x, x, x, x])
                    q[1], q[2], q[3] = max(q[1], x), min(q[2], x), x
                if e["activo"]:
                    d["nota"] = "Midiendo el rango de 9:00 a 9:30"
            elif ABRE <= m < cierre and not d["hecho"] and e["activo"] and not e["freno"]:
                self._buscar(d, m, cierre)
            elif m >= cierre and not d["hecho"]:
                d.update(hecho=True, nota="La bolsa cerró sin entrada")
            self.guardar()
            self.ok, self.error = time.time(), None
            atento = 538 <= m < cierre and (e["pos"] or not d["hecho"])
            return 5 if atento else 30

    def _buscar(self, d, m, cierre):
        if m >= min(ULTIMA, cierre - 60):
            return d.update(hecho=True, nota="No hubo ruptura a tiempo")
        if not self.reloj["is_open"]:
            self.reloj_t = 0  # acaba de abrir: vuelve a leer el reloj
            return
        self._rango(d, m)
        if not d["fuente"]:
            d["nota"] = "Pocos precios gratis para medir el rango. A las 9:46 lo mide con los de todas las bolsas"
            return
        x = self._mirar()
        if not x:
            return
        if m > ABRE + HUECO and (d["visto"] is None or m - d["visto"] > HUECO):  # no estaba mirando: ¿ya se rompió antes?
            for t, _, h, l, _ in self._barras(d["f"], int(max(ABRE, d["visto"] or 0)), int(m) - 1, "iex"):
                if h > d["alto"] or l < d["bajo"]:
                    d.update(hecho=True, nota=f"El precio salió del rango a las {hora(t)}, antes de que el bot pudiera entrar. Hoy no opera")
                    return self.evento("Day trading: " + d["nota"])
        d["visto"], d["nota"] = m, "Espera a que el precio salga del rango"
        if x > d["alto"] or x < d["bajo"]:
            self._entrar(d, x, m, 1 if x > d["alto"] else -1)

    def ciclo(self):
        while True:
            espera = 30
            try:
                espera = self.paso()
            except ValueError as x:
                self.error, espera = str(x), 10
            except Exception as x:
                self.error = f"{type(x).__name__}: {x}"
                traceback.print_exc()
            self.despertar.wait(espera)
            self.despertar.clear()

    # ---- panel ----
    def grafico(self):
        """Velas de 1 minuto de hoy, o de la última sesión. Lo reciente sale de los precios gratis; lo de hace más de 17 minutos, de todas las bolsas."""
        if not self.opc.api:
            raise ValueError("conecta Alpaca en Opciones")
        with self.g_lock:
            self._reloj()
            (hoy, m), g, ahora = self._ahora(), self.g, time.time()
            x = self._mirar() if self.reloj["is_open"] or 540 <= m < ABRE and self.reloj["next_open"][:10] == hoy else None
            for i in range(8):
                f = (date.fromisoformat(hoy) - timedelta(days=i)).isoformat()
                if date.fromisoformat(f).weekday() > 4 or not i and m < 540:
                    continue
                if g.get("f") != f:
                    g = {"f": f, "todas": [], "gratis": [], "t1": 0, "t2": 0}
                fin = min(960, int(m) - 17) if not i else 960
                if ahora - g["t1"] > (60 if not i else 1e9) and fin > 540:
                    g["todas"], g["t1"] = self._barras(f, 540, fin, "sip"), ahora
                ult = g["todas"][-1][0] if g["todas"] else 539
                if not i and ult < 959 and ahora - g["t2"] > 15:
                    g["gratis"], g["t2"] = self._barras(f, ult + 1, min(960, int(m) + 1), "iex"), ahora
                v = [list(b) for b in g["todas"]] + [list(b) for b in g["gratis"] if b[0] > ult]
                if not i and x and 540 <= m < 960:
                    if v and v[-1][0] == int(m):
                        v[-1][2], v[-1][3], v[-1][4] = max(v[-1][2], x), min(v[-1][3], x), x
                    else:
                        v.append([int(m), x, x, x, x])
                if v:
                    break
            else:
                raise ValueError("todavía no hay precios")
            self.g = g
        t0 = datetime.fromisoformat(f + "T00:00:00+00:00").timestamp() + 60 * (240 if _verano(date.fromisoformat(f)) else 300)
        with self.lock:
            d, p, pre = self.e["dia"] or {}, self.e["pos"], [b for b in v if b[0] < ABRE]
            r = (d["alto"], d["bajo"]) if d.get("f") == f and d.get("alto") else self._limites(pre) if len(pre) >= MINIMO and v[-1][0] >= ABRE else None
            marcas = [y for o in self.e["operaciones"] if o["f"] == f for y in ([o["entrada"], "e", o["lado"]], [o["salida"], "s", o["lado"]])]
            if p and p["f"] == f:
                marcas.append([p["t"], "e", p["lado"]])
            return {"f": f, "hoy": f == hoy, "vivo": bool(x) and f == hoy, "velas": [[t0 + 60 * b[0], *b[1:]] for b in v], "alto": r and r[0], "bajo": r and r[1], "abre": t0 + 60 * ABRE, "marcas": marcas,
                    "pos": {k: p[k] for k in ("precio", "stop", "meta", "lado")} if p and p["f"] == f else None}

    def accion(self, a, d):
        with self.lock:
            e = self.e
            if a == "dt_activar":
                e["activo"] = True
                self.evento("Day trading activado")
            elif a == "dt_pausar":
                e["activo"] = False
                self.evento("Day trading en pausa (lo abierto se sigue vigilando)")
            elif a == "dt_reanudar":
                e["freno"], e["pico"] = False, self.valor()
                self.evento("Freno quitado a mano")
            elif a == "dt_cerrar":
                if not e["pos"]:
                    raise ValueError("no hay nada abierto")
                if not self.reloj or not self.reloj["is_open"]:
                    raise ValueError("el mercado está cerrado")
                x = self._mirar()
                if not x:
                    raise ValueError("no hay un precio reciente; prueba otra vez")
                self._salir(x, "manual")
            elif a == "dt_cero":
                if e["pos"]:
                    raise ValueError("cierra primero lo que está abierto")
                for n in ("daytrading.json", "operaciones_daytrading.csv"):  # se archiva, no se borra
                    r = os.path.join(self.carpeta, n)
                    if os.path.exists(r):
                        os.replace(r, os.path.join(self.carpeta, time.strftime("%Y%m%d-%H%M%S-") + n))
                self.e = {**self._nuevo(e["capital"]), "activo": e["activo"], "dia": e["dia"]}
                self.evento("Cuenta simulada de day trading nueva")
            else:
                raise ValueError("acción desconocida")
            self.guardar()
        self.despertar.set()

    def avisos(self):
        with self.lock:
            p, a = self.e["pos"], []
            if p:
                a += avisos._una("day", f"{SIM} {LADO[p['lado']]}", p["t"], p["precio"], p["usd"], "salió del rango de 9:00 a 9:30", self._bruto(p, p["ultimo"]), True, sim=SIM)
            for o in self.e["operaciones"][-40:]:
                a += avisos._una("day", f"{SIM} {LADO[o['lado']]}", o["entrada"], o["p_entrada"], o["usd"], None, o["neto"], False, o["salida"], o["p_salida"], o["motivo"], SIM)
            return a

    def estado(self):
        with self.lock:
            e, p, ops, pico, caida = self.e, self.e["pos"], self.e["operaciones"], self.e["capital"], 0
            for _, v in e["curva"] + [[0, self.valor()]]:
                pico = max(pico, v)
                caida = max(caida, (1 - v / pico) * 100)
            d = {k: v for k, v in (e["dia"] or {}).items() if k in ("f", "fuente", "alto", "bajo", "nota", "hecho")}
            return {"conectada": bool(self.opc.api), "activo": e["activo"], "freno": e["freno"], "capital": e["capital"], "valor": self.valor(), "caida": caida, "precio": self.precio,
                    "dia": d or None, "pos": {**p, "neto": self._bruto(p, p["ultimo"])} if p else None, "operaciones": ops[-50:][::-1], "n": len(ops), "ganadas": sum(o["neto"] > 0 for o in ops),
                    "curva": e["curva"], "eventos": e["eventos"][:10], "compara": e["compara"][-30:][::-1], "cobertura": e["cobertura"], "minimo": VIVO, "error": self.error, "ok": self.ok,
                    "abierto": bool(self.reloj and self.reloj["is_open"]), "abre": self.reloj and self.reloj["next_open"]}
