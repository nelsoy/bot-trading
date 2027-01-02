"""Opciones del S&P 500 SIMULADAS: solo compra calls y puts. Lee precios de Alpaca; no contiene código para enviar órdenes."""
import csv, json, math, os, re, threading, time, traceback, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone

import agresivo, maquina, trader

DATOS = os.environ.get("BOT_ALPACA", "https://data.alpaca.markets")
RELOJ = os.environ.get("BOT_ALPACA", "https://paper-api.alpaca.markets")
POR_DEFECTO = {"perfil": "prudente", "simbolos": ["SPY", "AAPL", "MSFT", "NVDA"], "capital": 5000.0, "prima_pct": 20.0, "max_abiertas": 3.0, "stop_pct": 50.0,
               "meta_pct": 100.0, "salir_dias": 21.0, "comision": 0.65, "caida_max_pct": 25.0, "perder_pct": 0.0}
RANGOS = {"capital": (50, 1e6), "prima_pct": (2, 100), "max_abiertas": (1, 8), "stop_pct": (10, 90), "meta_pct": (10, 500),
          "salir_dias": (1, 28), "comision": (0, 5), "caida_max_pct": (5, 60), "perder_pct": (0, 20)}
DESCRIPCION = ("Compra una call cuando la acción cierra sobre su máximo de 20 días y su media de 50, y una put cuando cierra bajo su mínimo "
               "de 20 días y su media de 50. Busca contratos que venzan en unos 45 días. Vende al llegar al stop o a la meta, si la acción "
               "gira (extremo de 10 días en contra) o cuando quedan pocos días.")
CHICA = 500.0  # dólares: por debajo, las opciones van de una en una y con toda la cuenta
OCC = re.compile(r"([A-Z]{1,6})(\d{6})([CP])(\d{8})")


class Alpaca:
    def __init__(self, clave, secreto):
        self.cab = {"APCA-API-KEY-ID": clave, "APCA-API-SECRET-KEY": secreto, "Accept": "application/json", "User-Agent": "bot-trading-simulado"}

    def pedir(self, base, ruta, **q):
        url = base + ruta + ("?" + urllib.parse.urlencode(q) if q else "")
        for i in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=self.cab), timeout=20) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as x:
                if x.code in (401, 403):
                    raise ValueError("Alpaca no aceptó las claves. Revisa que sean las de Paper Trading") from None
                if x.code != 429 and x.code < 500 or i == 2:
                    raise ValueError(f"Alpaca respondió con el error {x.code}") from None
            except (OSError, ValueError):
                if i == 2:
                    raise ValueError("no pude conectar con Alpaca") from None
            time.sleep(1 + 2 * i)

    def reloj(self):
        return self.pedir(RELOJ, "/v2/clock")

    def historia(self, simbolos, dias, reloj):
        """Velas diarias ya cerradas, con dividendos y divisiones."""
        hoy, fin = reloj["timestamp"][:10], not reloj["is_open"] and int(reloj["timestamp"][11:13]) * 60 + int(reloj["timestamp"][14:16]) >= 980
        return {s: [b for b in v if b[5] < hoy or b[5] == hoy and fin] for s, v in self.velas(simbolos, dias, "all").items()}

    def acciones(self, simbolos):
        return self.pedir(DATOS, "/v2/stocks/snapshots", symbols=",".join(simbolos), feed="iex")

    def velas(self, simbolos, dias=400, ajuste="split"):
        """Velas diarias [t, apertura, máximo, mínimo, cierre, fecha]. El plan gratis pide 15 minutos de retraso."""
        fin = datetime.now(timezone.utc) - timedelta(minutes=16)
        q = {"symbols": ",".join(simbolos), "timeframe": "1Day", "start": (fin - timedelta(days=dias)).strftime("%Y-%m-%d"),
             "end": fin.strftime("%Y-%m-%dT%H:%M:%SZ"), "adjustment": ajuste, "feed": "sip", "limit": 10000}
        out, pag = {s: [] for s in simbolos}, None
        for _ in range(40):
            d = self.pedir(DATOS, "/v2/stocks/bars", **q, **({"page_token": pag} if pag else {}))
            for s, vs in (d.get("bars") or {}).items():
                for v in vs:
                    f = v["t"][:10]
                    t = int(datetime.fromisoformat(f + "T18:00:00+00:00").timestamp())
                    out.setdefault(s, []).append([t, v["o"], v["h"], v["l"], v["c"], f, v.get("v") or 0])
            pag = d.get("next_page_token")
            if not pag:
                break
        return out

    def cadena(self, sim, tipo, desde, hasta, k1, k2):
        q = {"feed": "indicative", "type": tipo, "expiration_date_gte": desde, "expiration_date_lte": hasta,
             "strike_price_gte": round(k1, 2), "strike_price_lte": round(k2, 2), "limit": 1000}
        out, pag = {}, None
        for _ in range(6):
            d = self.pedir(DATOS, f"/v1beta1/options/snapshots/{sim}", **q, **({"page_token": pag} if pag else {}))
            out.update(d.get("snapshots") or {})
            pag = d.get("next_page_token")
            if not pag:
                break
        return out

    def contratos(self, simbolos):
        return self.pedir(DATOS, "/v1beta1/options/snapshots", symbols=",".join(simbolos), feed="indicative").get("snapshots") or {}


def partes(c):
    m = OCC.fullmatch(c)
    if not m:
        return None
    s, f, t, k = m.groups()
    return {"sim": s, "vence": f"20{f[:2]}-{f[2:4]}-{f[4:]}", "tipo": "call" if t == "C" else "put", "strike": int(k) / 1000}


def dias(vence, hoy):
    return (date.fromisoformat(vence) - date.fromisoformat(hoy)).days


def _bs(S, K, T, v, tipo, r=0.04):
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    a = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T))
    b = a - v * math.sqrt(T)
    if tipo == "call":
        return S * N(a) - K * math.exp(-r * T) * N(b), N(a)
    return K * math.exp(-r * T) * N(-b) - S * N(-a), N(a) - 1


def vol_implicita(S, K, d, medio, tipo):
    """Volatilidad que explica el precio de la opción. Para cuando Alpaca no la manda."""
    a, b, T = 0.01, 4.0, max(d, 1) / 365
    for _ in range(50):
        m = (a + b) / 2
        if _bs(S, K, T, m, tipo)[0] > medio:
            b = m
        else:
            a = m
    return (a + b) / 2


def delta_estimada(S, K, d, medio, tipo):
    """Para cuando Alpaca no manda la delta."""
    return _bs(S, K, max(d, 1) / 365, vol_implicita(S, K, d, medio, tipo), tipo)[1]


CARA, BARATA = 1.4, 1.0  # lo normal es que la opción cobre algo más de lo que la acción se ha movido


def prima(iv, v):
    """Compara lo que la opción cobra por movimiento (implícita) con lo que la acción se movió en 20 días (real)."""
    c = [x[4] for x in v[-21:]]
    if not iv or iv <= 0 or len(c) < 21:
        return None
    r = [math.log(b / a) for a, b in zip(c, c[1:])]
    m = sum(r) / 20
    real = math.sqrt(sum((x - m) ** 2 for x in r) / 19 * 252)
    if real < 0.01:
        return None
    q = iv / real
    return {"op": "cara" if q >= CARA else "barata" if q <= BARATA else "normal", "iv": round(iv, 4), "real": round(real, 4), "razon": round(q, 2)}


def cotiza(s):
    q = (s or {}).get("latestQuote") or {}
    return float(q.get("bp") or 0), float(q.get("ap") or 0), str(q.get("t") or "")[:10]


def niveles(v, k=20, q=50):
    """Con velas cerradas: media de q, máximo y mínimo de los k días anteriores a cada vela, y señal de la última."""
    c, n = [x[4] for x in v], len(v)
    m = [sum(c[i - q + 1:i + 1]) / q if i >= q - 1 else None for i in range(n)]
    alto = [max(x[2] for x in v[i - k:i]) if i >= k else None for i in range(n)]
    bajo = [min(x[3] for x in v[i - k:i]) if i >= k else None for i in range(n)]
    s = None
    if n >= 60:
        s = "call" if c[-1] > alto[-1] and c[-1] > m[-1] else "put" if c[-1] < bajo[-1] and c[-1] < m[-1] else None
    return m, alto, bajo, s


def giro(v, tipo, n=10):
    """La acción cerró en contra: bajo el mínimo (call) o sobre el máximo (put) de los n días anteriores."""
    if len(v) < n + 1:
        return False
    return v[-1][4] < min(x[3] for x in v[-1 - n:-1]) if tipo == "call" else v[-1][4] > max(x[2] for x in v[-1 - n:-1])


def validar(nuevo, base):
    cfg = dict(base)
    for k, v in nuevo.items():
        if k in RANGOS:
            v, (a, b) = float(v), RANGOS[k]
            if not a <= v <= b:
                raise ValueError(f"{k} debe estar entre {a:g} y {b:g}")
            cfg[k] = v
        elif k == "simbolos":
            s = list(dict.fromkeys(x for x in re.split(r"[\s,]+", (",".join(v) if isinstance(v, list) else str(v)).upper()) if x))
            if not 1 <= len(s) <= 8 or not all(re.fullmatch(r"[A-Z]{1,5}", x) for x in s):
                raise ValueError("escribe de 1 a 8 símbolos separados por comas, por ejemplo SPY, AAPL")
            cfg[k] = s
        elif k == "perfil" and v in agresivo.REGLA:
            cfg[k] = v
        else:
            raise ValueError(f"valor no válido en {k}")
    if cfg["perfil"] != base["perfil"]:  # al cambiar de regla entran sus propios límites
        cfg.update(agresivo.AJUSTES["opciones"][cfg["perfil"]])
    return cfg


class Opciones:
    def __init__(self, carpeta):
        self.carpeta, self.archivo = carpeta, os.path.join(carpeta, "opciones.json")
        self.ruta_claves = os.path.join(carpeta, "alpaca.json")
        self.lock, self.vuelta = threading.RLock(), threading.Lock()
        self.api = self.reloj = self.error = self.ultimo_ok = None
        self.acciones_de, self.cot_dia, self.noticias, self.resultados = None, {}, None, None
        self.velas, self.velas_de, self.cot, self.prop, self.avisos, self.intentos, self.plan = {}, None, {}, {}, {}, {}, {}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e = json.load(f)
            self.e["cfg"] = {**POR_DEFECTO, **self.e["cfg"]}
        except FileNotFoundError:
            self.e = self._nuevo(dict(POR_DEFECTO))
        try:
            with open(self.ruta_claves, encoding="utf-8") as f:
                d = json.load(f)
            self.api = Alpaca(d["clave"], d["secreto"])
        except (OSError, ValueError, KeyError):
            pass
        self.despertar = threading.Event()

    def _nuevo(self, cfg):
        return {"cfg": cfg, "activo": False, "efectivo": cfg["capital"], "posiciones": {}, "operaciones": [], "curva": [],
                "pico": cfg["capital"], "freno": None, "vistas": {}, "eventos": []}

    def reiniciar(self, capital):
        """Cuenta nueva con otro capital. Lo ya cerrado pasa a "previas", que solo se usa para medir si las reglas aciertan."""
        e = self.e
        cfg = {**e["cfg"], "capital": capital}
        if capital < CHICA:  # un contrato no se puede partir: con poco dinero, solo cabe uno a la vez
            cfg.update(prima_pct=100.0, max_abiertas=1.0)
        elif e["cfg"]["capital"] < CHICA:
            cfg.update({k: agresivo.AJUSTES["opciones"][cfg["perfil"]][k] for k in ("prima_pct", "max_abiertas")})
        self.e = {**self._nuevo(cfg), "activo": e["activo"], "previas": e.get("previas", []) + e["operaciones"]}
        self.prop.clear()
        self.intentos.clear()

    def guardar(self):
        tmp = self.archivo + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.e, f, ensure_ascii=False)
        for _ in range(10):  # el antivirus de Windows puede retener el archivo un instante
            try:
                return os.replace(tmp, self.archivo)
            except PermissionError:
                time.sleep(0.1)
        raise OSError("no pude guardar el estado de opciones")

    def evento(self, txt):
        self.e["eventos"] = ([[time.time(), txt]] + self.e["eventos"])[:100]

    def valor(self):
        return self.e["efectivo"] + sum(p["n"] * 100 * p["bid"] for p in self.e["posiciones"].values())

    # ---- tiempo de mercado (hora de Nueva York, tomada del reloj de Alpaca) ----
    def _hoy(self):
        return self.reloj["timestamp"][:10]

    def _minuto(self):
        return int(self.reloj["timestamp"][11:13]) * 60 + int(self.reloj["timestamp"][14:16])

    def _cerro_hoy(self):
        return not self.reloj["is_open"] and self._minuto() >= 16 * 60 + 20

    def _regla(self):
        return agresivo.REGLA[self.e["cfg"]["perfil"]]

    def vigilados(self):
        """Símbolos cuyos precios hacen falta: los del ajuste, los que hay comprados y la lista agresiva si alguna cuenta la usa."""
        a = self.acciones_de
        usa = self.e["cfg"]["perfil"] != "prudente" or a and a.e["cfg"]["perfil"] == "agresivo"
        return list(dict.fromkeys(self.e["cfg"]["simbolos"] + (["SPY"] + agresivo.LISTA if usa else []) + [partes(c)["sim"] for c in self.e["posiciones"]]
                                  + (list(a.e["posiciones"]) if a else [])))

    def _fuertes(self):
        """(fuerza, símbolo, call/put, día, plan) de la última vela cerrada, de más a menos fuerte."""
        out, tra = [], self.e["cfg"]["perfil"] == "trader"
        mer = trader.alcista(self.cerradas("SPY")) if tra else None
        for s in agresivo.LISTA:
            v = self.cerradas(s)
            if tra:
                ev = trader.evaluar(v, mer)
                if ev and ev["vale"]:
                    out.append((ev["fuerza"], s, ev["tipo"], v[-1][5], ev))
                continue
            t, f = agresivo.senal(v, agresivo.REGLA["agresivo"])
            if t:
                out.append((f, s, t, v[-1][5], None))
        return sorted(out, key=lambda x: (-x[0], x[1]))

    def a_la_vista(self):
        mias = [partes(c)["sim"] for c in self.e["posiciones"]]
        if self.e["cfg"]["perfil"] != "prudente" and self.reloj:
            return list(dict.fromkeys(mias + [x[1] for x in self._fuertes()[:5]] + self.e["cfg"]["simbolos"]))[:8]
        return list(dict.fromkeys(self.e["cfg"]["simbolos"] + mias))

    def cerradas(self, sim):
        hoy, fin = self._hoy(), self._cerro_hoy()
        return [v for v in self.velas.get(sim, []) if v[5] < hoy or v[5] == hoy and fin]

    # ---- contratos ----
    def _nombre(self, c):
        p = partes(c)
        return f"{p['sim']} {p['tipo']} {p['strike']:g} ({p['vence'][8:]}/{p['vence'][5:7]})"

    def elegir(self, sim, tipo, presupuesto):
        S, hoy, com = self.cot[sim], self._hoy(), self.e["cfg"]["comision"]
        base, ((d1, d2, dm), (x1, x2, xm)) = date.fromisoformat(hoy), (self._regla()["dias"], self._regla()["delta"])
        lista = self.api.cadena(sim, tipo, str(base + timedelta(days=d1)), str(base + timedelta(days=d2)), S * .85, S * 1.15)
        mejor, caros = None, 0
        for c, s in lista.items():
            p, (bid, ask, tq) = partes(c), cotiza(s)
            if not p or p["sim"] != sim or not 0 < bid <= ask or ask - bid > 0.10 * (ask + bid) / 2 + 0.02:
                continue
            d = dias(p["vence"], hoy)
            delta = (s.get("greeks") or {}).get("delta")
            delta = float(delta) if delta else delta_estimada(S, p["strike"], d, (bid + ask) / 2, tipo)
            if not x1 <= abs(delta) <= x2:
                continue
            if ask * 100 + com > presupuesto:
                caros += 1
                continue
            nota = abs(abs(delta) - xm) + abs(d - dm) / 100
            if mejor is None or nota < mejor["nota"]:
                mejor = {**p, "contrato": c, "bid": bid, "ask": ask, "tq": tq, "delta": delta, "dias": d, "nota": nota,
                         "theta": (s.get("greeks") or {}).get("theta"), "iv": s.get("impliedVolatility"), "nombre": self._nombre(c)}
        if not mejor:
            raise ValueError(f"ningún contrato cabe en {presupuesto:,.0f} $ por operación" if caros else "no hay contratos con buen precio de compra y venta")
        mejor["n"] = min(20, int(presupuesto // (mejor["ask"] * 100 + com)))
        mejor["equilibrio"] = mejor["strike"] + mejor["ask"] * (1 if tipo == "call" else -1)
        iv = float(mejor.pop("iv") or 0) or vol_implicita(S, mejor["strike"], mejor["dias"], (mejor["bid"] + mejor["ask"]) / 2, tipo)
        mejor["prima"] = prima(iv, self.cerradas(sim))
        mejor["resultado"] = self.resultados.proximo(sim) if self.resultados else None
        return mejor

    def _presupuesto(self):
        c = self.e["cfg"]
        return min(self.valor() * agresivo.parte_maxima(c) / 100, self.e["efectivo"])

    def _comprar(self, k, motivo, ev=None):
        e, com = self.e, self.e["cfg"]["comision"]
        n = min(k["n"], int(self._presupuesto() * (ev["parte"] if ev else 1) // (k["ask"] * 100 + com)))
        if n < 1:
            raise ValueError("no alcanza el dinero permitido por operación")
        costo = n * 100 * k["ask"]
        if costo + n * com > e["efectivo"]:  # segunda barrera: _presupuesto ya lo limita
            raise ValueError("no alcanza el efectivo")
        e["efectivo"] -= costo + n * com
        e["posiciones"][k["contrato"]] = {"n": n, "precio": k["ask"], "costo": costo, "com": n * com, "t": time.time(), "dia": self._hoy(),
                                          "bid": k["bid"], "ask": k["ask"], "tq": k["tq"], "delta": k["delta"], "accion": self.cot[k["sim"]], "motivo": motivo, "prima": k.get("prima")}
        if self.noticias:
            e["posiciones"][k["contrato"]]["noticia"] = self.noticias.para(k["sim"], k["tipo"])
        if ev:
            e["posiciones"][k["contrato"]].update(meta=ev["meta"], giro=ev["giro"], razones=[f"Plan: {ev['plan']}"] + [("Sí: " if ok else "No: ") + t for t, ok in ev["pruebas"]])
        self.evento(f"Compró {n} × {k['nombre']} a {k['ask']:.2f} ({motivo})")

    def _vender(self, c, precio, motivo):
        e, p = self.e, self.e["posiciones"].pop(c)
        com = p["n"] * e["cfg"]["comision"] if precio else 0
        bruto = p["n"] * 100 * precio
        e["efectivo"] += bruto - com
        op = {"contrato": c, "nombre": self._nombre(c), "cantidad": p["n"], "entrada": p["t"], "salida": time.time(), "p_entrada": p["precio"],
              "p_salida": precio, "costo": p["costo"], "comisiones": p["com"] + com, "neto": bruto - com - p["costo"] - p["com"],
              "motivo": motivo, "a_entrada": p["accion"], "a_salida": self.cot.get(partes(c)["sim"], p["accion"])}
        e["operaciones"].append(op)
        self.evento(f"Vendió {op['nombre']} ({motivo}): {op['neto']:+.2f} $")
        ruta = os.path.join(self.carpeta, "operaciones_opciones.csv")
        try:
            nuevo = not os.path.exists(ruta)
            with open(ruta, "a", newline="", encoding="utf-8-sig" if nuevo else "utf-8") as f:
                w = csv.writer(f)
                if nuevo:
                    w.writerow(list(op))
                w.writerow([datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M:%S") if k in ("entrada", "salida")
                            else round(v, 4) if isinstance(v, float) else v for k, v in op.items()])
        except OSError:
            self.evento("No pude escribir operaciones_opciones.csv (¿está abierto en Excel?). El panel sí guardó la operación.")
        op["razones"], op["noticia"], op["prima"], op["maq"] = p.get("razones"), p.get("noticia"), p.get("prima"), p.get("maq")

    # ---- una vuelta ----
    def paso(self):
        with self.vuelta:
            api = self.api
            if not api:
                return
            with self.lock:
                sims = self.vigilados()
                abiertas = list(self.e["posiciones"])
            self.reloj = api.reloj()
            for s, d in (api.acciones(sims) or {}).items():
                q = (d or {}).get("latestTrade") or {}
                if q.get("p"):
                    self.cot[s], self.cot_dia[s] = float(q["p"]), str(q.get("t") or "")[:10]
            de = (self._hoy(), self._cerro_hoy(), tuple(sims))
            if self.velas_de is None or self.velas_de[0] != de or time.time() - self.velas_de[1] > 1800:
                self.velas = api.velas(sims)
                self.velas_de = (de, time.time())
            snap = api.contratos(abiertas) if abiertas else {}
            with self.lock:
                self._salidas(snap)
                self._freno()
                pedir = self._senales()
            for sim, tipo, dia in pedir:
                self._entrar(sim, tipo, dia)
            with self.lock:
                e, v = self.e, self.valor()
                if not e["curva"] or time.time() - e["curva"][-1][0] >= 900 and abs(e["curva"][-1][1] - v) > 0.004:
                    e["curva"].append([time.time(), v])
                    if len(e["curva"]) > 4000:
                        e["curva"] = e["curva"][::2]
                self.guardar()
            self.ultimo_ok, self.error = time.time(), None
            if self.acciones_de:
                try:
                    self.acciones_de.paso()
                    self.acciones_de.error = None
                except Exception as x:
                    traceback.print_exc()
                    self.acciones_de.error = f"{type(x).__name__}: {x}"

    def _salidas(self, snap):
        c, hoy = self.e["cfg"], self._hoy()
        for k, p in list(self.e["posiciones"].items()):
            x = partes(k)
            if k in snap:
                bid, ask, tq = cotiza(snap[k])
                if ask > 0:
                    p.update(bid=bid, ask=ask, tq=tq)
                d = (snap[k].get("greeks") or {}).get("delta")
                if d:
                    p["delta"] = float(d)
            if x["vence"] < hoy:  # venció con el bot apagado: vale lo que diga la acción ese día
                v = [b for b in self.velas.get(x["sim"], []) if b[5] <= x["vence"]]
                if v:
                    S = v[-1][4]
                    self._vender(k, max(0.0, S - x["strike"] if x["tipo"] == "call" else x["strike"] - S), "vencimiento")
                continue
            if not self.reloj["is_open"] or p["tq"] != hoy or k not in snap:
                continue
            bid, ask, r = p["bid"], p["ask"], p["bid"] / p["precio"] - 1
            clara = bid > 0 and ask - bid <= 0.25 * (ask + bid) / 2 + 0.02  # no salir por un precio roto
            v = self.cerradas(x["sim"])
            if dias(x["vence"], hoy) <= c["salir_dias"]:
                self._vender(k, bid, "quedan pocos días")
            elif clara and r <= -c["stop_pct"] / 100:
                self._vender(k, bid, "stop")
            elif clara and r >= p.get("meta", c["meta_pct"]) / 100:
                self._vender(k, bid, "meta")
            elif clara and v and v[-1][5] >= p["dia"] and giro(v, x["tipo"], p.get("giro") or self._regla()["giro"]):
                self._vender(k, bid, "giro de la acción")

    def _freno(self):
        e, v = self.e, self.valor()
        e["pico"] = max(e["pico"], v)
        if not e["freno"] and v <= e["pico"] * (1 - e["cfg"]["caida_max_pct"] / 100):
            e["freno"] = "caida"
            self.evento("Freno: la cuenta de opciones llegó a la caída máxima")

    def _senales(self):
        e = self.e
        if not e["activo"] or e["freno"] or not self.reloj["is_open"] or self._minuto() < 9 * 60 + 45:
            return []  # los primeros 15 minutos las opciones cotizan mal
        out = []
        if e["cfg"]["perfil"] != "prudente":
            libres = int(e["cfg"]["max_abiertas"]) - len(e["posiciones"])
            mias = {partes(k)["sim"] for k in e["posiciones"]}
            for _, s, t, d, ev in self._fuertes():  # cada intento cuesta una consulta: pocos por vuelta y sin repetir en 15 minutos
                if len(out) < min(libres, 5) and s not in mias and s in self.cot and dias(self._hoy(), d) <= 5 and e["vistas"].get(s) != d \
                        and time.time() - self.intentos.get(s, 0) > 900:
                    self.intentos[s] = time.time()
                    self.plan[s] = ev
                    out.append((s, t, d))
            return out
        for s in e["cfg"]["simbolos"]:
            v = self.cerradas(s)
            if not v or s not in self.cot or dias(self._hoy(), v[-1][5]) > 5 or any(partes(k)["sim"] == s for k in e["posiciones"]):
                continue
            tipo = niveles(v)[3]
            if tipo and e["vistas"].get(s) != v[-1][5]:
                out.append((s, tipo, v[-1][5]))
        return out

    def _entrar(self, sim, tipo, dia):
        with self.lock:
            if len(self.e["posiciones"]) >= self.e["cfg"]["max_abiertas"]:
                return self._avisar(sim, f"Señal de {tipo} en {sim}, pero ya están abiertas todas las posiciones permitidas")
            ev = self.plan.get(sim) if self.e["cfg"]["perfil"] == "trader" else None
            pres = self._presupuesto() * (ev["parte"] if ev else 1)
        try:
            if self.resultados:
                self.resultados.revisar(sim)
            if self.noticias:
                self.noticias.revisar(sim, tipo)
            try:
                k = self.elegir(sim, tipo, pres)
            except ValueError:
                if not ev or ev["parte"] == 1:
                    raise
                k = {**self.elegir(sim, tipo, self._presupuesto()), "n": 1}  # un solo contrato, sin pasar del máximo
                ev = {**ev, "parte": 1}
            if k["tq"] != self._hoy():
                raise ValueError("todavía no hay precios de hoy")
            with self.lock:
                if self.e["activo"] and not self.e["freno"]:
                    self._comprar(k, f"{ev['vela']}, {ev['n']} de 5 confirmaciones" if ev else "señal", ev)
                    self.e["vistas"][sim] = dia
        except ValueError as x:
            with self.lock:
                self._avisar(sim, f"Señal de {tipo} en {sim}, sin compra: {x}")

    def _avisar(self, sim, txt):
        if self.avisos.get(sim) != (self._hoy(), txt):
            self.avisos[sim] = (self._hoy(), txt)
            self.evento(txt)

    def ciclo(self):
        while True:
            try:
                self.paso()
            except ValueError as x:
                self.error = str(x)
            except Exception as x:
                self.error = f"{type(x).__name__}: {x}"
                traceback.print_exc()
            abierto = self.reloj and self.reloj["is_open"]
            self.despertar.wait(30 if abierto or self.error else 120)
            self.despertar.clear()

    # ---- panel ----
    def accion(self, a, d):
        if a == "op_claves":
            clave, sec = str(d.get("clave", "")).strip(), str(d.get("secreto", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9]{10,60}", clave) or not re.fullmatch(r"[A-Za-z0-9/+_=-]{20,120}", sec):
                raise ValueError("copia las dos claves completas, sin espacios")
            if clave.startswith("AK"):
                raise ValueError("esa clave es de dinero real. Usa la de Paper Trading, que empieza con PK")
            api = Alpaca(clave, sec)
            api.reloj()
            api.acciones(["SPY"])
            with open(self.ruta_claves, "w", encoding="utf-8") as f:
                json.dump({"clave": clave, "secreto": sec}, f)
            try:
                os.chmod(self.ruta_claves, 0o600)
            except OSError:
                pass
            with self.lock:
                self.api, self.error, self.velas_de = api, None, None
                self.evento("Alpaca conectada")
                self.guardar()
            return self.despertar.set()
        if a == "op_comprar":
            sim, tipo = str(d.get("sim")), d.get("tipo")
            if sim not in self.vigilados() or tipo not in ("call", "put"):
                raise ValueError("contrato no válido")
            self._listo()
            if not self.reloj["is_open"]:
                raise ValueError("el mercado está cerrado; compra cuando abra")
            k = self.elegir(sim, tipo, self._presupuesto())
            if k["tq"] != self._hoy():
                raise ValueError("todavía no hay precios de hoy")
            with self.lock:
                if self.e["freno"]:
                    raise ValueError("el freno está activo")
                if k["contrato"] != d.get("contrato"):
                    self.prop.pop(sim, None)
                    raise ValueError("el precio cambió y ahora conviene otro contrato; míralo y pulsa otra vez")
                if len(self.e["posiciones"]) >= self.e["cfg"]["max_abiertas"] or k["contrato"] in self.e["posiciones"]:
                    raise ValueError("ya tienes ese contrato o todas las posiciones permitidas")
                self._comprar(k, "manual")
                return self.guardar()
        with self.lock:
            e = self.e
            if a == "op_activar":
                if not self.api:
                    raise ValueError("primero conecta Alpaca")
                e["activo"] = True
                self.evento("Opciones simuladas activadas")
                self.despertar.set()
            elif a == "op_pausar":
                e["activo"] = False
                self.evento("Opciones en pausa (stops y metas siguen vigilados)")
            elif a == "op_reanudar":
                e["freno"], e["pico"] = None, self.valor()
                self.evento("Freno quitado a mano")
            elif a == "op_cerrar":
                k = d.get("contrato")
                if k not in e["posiciones"]:
                    raise ValueError("esa posición ya no existe")
                self._listo()
                if not self.reloj["is_open"] or e["posiciones"][k]["tq"] != self._hoy():
                    raise ValueError("el mercado está cerrado; vende cuando abra")
                self._vender(k, e["posiciones"][k]["bid"], "manual")
            elif a == "op_config":
                nuevo = validar(d.get("cfg", {}), e["cfg"])
                if nuevo["capital"] != e["cfg"]["capital"]:
                    raise ValueError("para cambiar el capital, usa Empezar de cero")
                faltan = [s for s in nuevo["simbolos"] if s not in e["cfg"]["simbolos"]]
                if faltan and self.api:
                    hay = self.api.acciones(faltan) or {}
                    malos = [s for s in faltan if not (hay.get(s) or {}).get("latestTrade")]
                    if malos:
                        raise ValueError("Alpaca no conoce " + ", ".join(malos))
                if nuevo["perfil"] != e["cfg"]["perfil"]:
                    self.evento("Opciones usa ahora la regla " + agresivo.NOMBRE[nuevo["perfil"]])
                    self.prop.clear()
                    self.intentos.clear()
                e["cfg"] = nuevo
                self.evento("Ajustes de opciones guardados")
                self.despertar.set()
            elif a == "op_cero":
                cfg = validar({"capital": d.get("capital", e["cfg"]["capital"])}, e["cfg"])
                for n in ("opciones.json", "operaciones_opciones.csv"):  # se archiva, no se borra
                    r = os.path.join(self.carpeta, n)
                    if os.path.exists(r):
                        os.replace(r, os.path.join(self.carpeta, time.strftime("%Y%m%d-%H%M%S-") + n))
                self.e = self._nuevo(cfg)
                self.evento("Cuenta simulada de opciones nueva")
            elif a == "op_desconectar":
                if e["posiciones"] or self.acciones_de and self.acciones_de.e["posiciones"]:
                    raise ValueError("vende primero las posiciones abiertas; sin Alpaca no podría vigilarlas")
                self.api, e["activo"] = None, False
                if os.path.exists(self.ruta_claves):
                    os.remove(self.ruta_claves)
                self.evento("Alpaca desconectada y claves borradas de esta PC")
            else:
                raise ValueError("acción desconocida")
            self.guardar()

    def _listo(self):
        if not self.api:
            raise ValueError("primero conecta Alpaca")
        if not self.reloj or time.time() - (self.ultimo_ok or 0) > 200:
            raise ValueError("no hay precios recientes de Alpaca; espera un momento")

    def contratos(self, sim):
        self._listo()
        if sim not in self.vigilados() or sim not in self.cot:
            raise ValueError("símbolo no válido")
        g = self.prop.get(sim)
        if not g or time.time() - g[0] > 25:
            r = {}
            for tipo in ("call", "put"):
                try:
                    r[tipo] = self.elegir(sim, tipo, self._presupuesto())
                except ValueError as x:
                    r[tipo] = {"error": str(x)}
            g = self.prop[sim] = (time.time(), r)
        return {"sim": sim, **g[1], "precio": self.cot[sim]}

    def grafico(self, sim, k=None, q=50):
        k, q = (k, q) if k else (self._regla()["n"], self._regla()["m"])
        if not self.reloj or sim not in self.vigilados():
            raise ValueError("esperando precios de Alpaca")
        v = self.cerradas(sim)
        if len(v) < 60:
            raise ValueError("todavía no hay suficientes precios de " + sim)
        m, _, _, _ = niveles(v, k, q)
        S, x, n = self.cot.get(sim), v[-1][4], 250
        # el nivel que cuenta para el próximo cierre incluye la última vela cerrada
        alto = [max(b[2] for b in v[max(0, i - k + 1):i + 1]) for i in range(len(v))]
        bajo = [min(b[3] for b in v[max(0, i - k + 1):i + 1]) for i in range(len(v))]
        actual = None
        if S and self.reloj["is_open"]:
            actual = [int(datetime.fromisoformat(self._hoy() + "T18:00:00+00:00").timestamp()), x, max(x, S), min(x, S), S]
        p = S or x
        sube = lambda x: "cumplido" if p > x else f"falta {(x / p - 1) * 100:.1f} %"
        baja = lambda x: "cumplido" if p < x else f"falta {(1 - x / p) * 100:.1f} %"
        with self.lock:
            marcas = [y for o in self.e["operaciones"] if partes(o["contrato"])["sim"] == sim
                      for y in ([o["entrada"], o["a_entrada"], "c"], [o["salida"], o["a_salida"], "v"])]
            marcas += [[x["t"], x["accion"], "c"] for c, x in self.e["posiciones"].items() if partes(c)["sim"] == sim]
        grupos = None
        if self.e["cfg"]["perfil"] == "trader" and k == self._regla()["n"]:
            ev = trader.evaluar(v, trader.alcista(self.cerradas("SPY")))
            grupos = [[ev["tipo"], [f"{ev['vela']}, plan de {ev['plan']}: cumplido"] + [f"{t}: {'cumplido' if ok else 'no cumplido'}" for t, ok in ev["pruebas"]]
                       + [f"Tener {trader.PIDE} de 5 confirmaciones (lleva {ev['n']}): {'cumplido' if ev['vale'] else 'no cumplido'}"]]] if ev else \
                     [["un contrato", ["Una vela de señal en el último cierre: no cumplido"]]]
        return {"par": sim, "op": True, "velas": [b[:5] for b in v[-n:]], "actual": actual, "pos": None,
                "lineas": [[f"Media de {q}", m[-n:]], ["Nivel call", alto[-n:]], ["Nivel put", bajo[-n:]]],
                "grupos": grupos or [["call", [f"Cerrar sobre {alto[-1]:,.2f}: {sube(alto[-1])}", f"Cerrar sobre la media de {q} ({m[-1]:,.2f}): {sube(m[-1])}"]],
                           ["put", [f"Cerrar bajo {bajo[-1]:,.2f}: {baja(bajo[-1])}", f"Cerrar bajo la media de {q} ({m[-1]:,.2f}): {baja(m[-1])}"]]],
                "marcas": [y for y in marcas if y[0] >= v[-n:][0][0]]}

    def _medida(self):
        """Resultado de las operaciones cerradas según lo cara que estaba la prima al comprar."""
        g = {}
        for o in self.e.get("previas", []) + self.e["operaciones"]:
            if o.get("prima"):
                x = g.setdefault(o["prima"]["op"], [0, 0, 0.0])
                x[0], x[1], x[2] = x[0] + 1, x[1] + (o["neto"] > 0), x[2] + o["neto"]
        return [{"op": k, "n": g[k][0], "ganadas": g[k][1], "neto": g[k][2]} for k in ("barata", "normal", "cara") if k in g]

    def estado(self):
        with self.lock:
            e, ops, val, pico, caida = self.e, self.e["operaciones"], self.valor(), 0, 0
            for _, v in e["curva"] + [[0, val]]:
                pico = max(pico, v)
                caida = max(caida, (pico - v) / pico * 100)
            paso, com = max(1, len(e["curva"]) // 400), e["cfg"]["comision"]
            hoy = self._hoy() if self.reloj else str(date.today())
            pos = [{**p, **partes(k), "contrato": k, "nombre": self._nombre(k), "dias": dias(partes(k)["vence"], hoy), "vale": p["n"] * 100 * p["bid"], "resultado": self.resultados.proximo(partes(k)["sim"]) if self.resultados else None,
                    "neto": p["n"] * (100 * p["bid"] - com) - p["costo"] - p["com"]} for k, p in e["posiciones"].items()]
            return {"conectada": bool(self.api), "vigila": agresivo.LISTA if e["cfg"]["perfil"] != "prudente" else None, "medida": self._medida(), "maquina": maquina.medida(e.get("previas", []) + ops, lambda x: 100 * x["neto"] / x["costo"]), "resultados": self.resultados.resumen() if self.resultados else None, "cfg": e["cfg"], "rangos": RANGOS, "ver": self.a_la_vista(), "descripcion": {"agresivo": agresivo.DESC_OPC, "trader": agresivo.DESC_TRA}.get(e["cfg"]["perfil"], DESCRIPCION), "activo": e["activo"], "freno": e["freno"],
                    "valor": val, "efectivo": e["efectivo"], "caida_max": caida, "comisiones": sum(o["comisiones"] for o in ops) + sum(p["com"] for p in pos),
                    "ops_total": len(ops), "ganadas": sum(o["neto"] > 0 for o in ops), "posiciones": pos, "operaciones": ops[-50:][::-1],
                    "curva": e["curva"][::paso] + [[time.time(), val]], "eventos": e["eventos"][:12], "cot": self.cot, "error": self.error,
                    "ultimo_ok": self.ultimo_ok, "abierto": bool(self.reloj and self.reloj["is_open"]), "abre": self.reloj and self.reloj["next_open"]}
