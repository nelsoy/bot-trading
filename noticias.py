"""Agente de noticias: lee titulares de las empresas (Alpaca) y del mundo (RSS), los clasifica y opina sobre cada compra simulada.

Clasifica por palabras del titular: es transparente, pero no entiende ironía ni contexto. Por eso anota su opinión en cada compra y mide si acertó."""
import json, os, re, threading, time, traceback, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import opciones

CRIPTO = {"BTCUSD": "BTC", "ETHUSD": "ETH", "SOLUSD": "SOL"}
MUNDO = json.loads(os.environ["BOT_RSS"]) if "BOT_RSS" in os.environ else {
    "BBC Mundo (inglés)": "https://feeds.bbci.co.uk/news/world/rss.xml", "BBC Negocios": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "CNBC": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "Reserva Federal": "https://www.federalreserve.gov/feeds/press_all.xml"}
R = lambda *x: [(re.compile(p, re.I), t, n) for p, t, n in x]
REGLAS = R(
    (r"\b(cuts?|lowers?|slash(es)?|withdraws?|reduces?)\b.*\b(guidance|outlook|forecast)\b", "Bajó sus previsiones", -3),
    (r"\b(raises?|lifts?|boosts?|hikes?)\b.*\b(guidance|outlook|forecast)\b", "Subió sus previsiones", 3),
    (r"\brestat(es?|ed|ing|ements?)\b.*\b(financials?|results|earnings|statements?|filings?)\b|no longer be relied|non-?reliance|\bmaterial weakness", "Corrige sus estados financieros", -3),
    (r"\bdelist", "Puede salir de la bolsa", -3), (r"\b(impairment|write-?downs?|write-?offs?|writes? (down|off))\b", "Pérdida contable grande", -2),
    (r"^(?!.*\b(initial public|ipo)\b).*\b(public|secondary|stock|shares?|equity|registered direct|at-the-market|convertible notes?)\b.{0,30}\boffering\b", "Emite acciones nuevas", -2),
    (r"\b(ceo|cfo|chief (executive|financial))\b.{0,60}\b(resign(s|ed|ation)?|steps? down|stepping down|ousted|(is|was) fired|departs?(?! from)|to leave)\b|\b(ousts?|fires)\b.{0,30}\b(ceo|cfo)\b", "Se va un directivo principal", -2),
    (r"\b(fraud|accounting irregularit|bankruptcy|chapter 11)", "Fraude o quiebra", -3),
    (r"\bmiss(es|ed)?\b.*\b(estimates?|expectations?|views?|consensus|eps|revenue|sales)\b", "Resultados por debajo de lo esperado", -2),
    (r"\b(beats?|tops?|exceeds?)\b.*\b(estimates?|expectations?|views?|consensus|eps|revenue|sales)\b", "Resultados mejores de lo esperado", 2),
    (r"\bdowngrad", "Le bajaron la recomendación", -2), (r"\bupgrad", "Le subieron la recomendación", 2),
    (r"\b(investigation|probe|subpoena|antitrust)\b", "Investigación oficial", -2), (r"\brecalls?\b", "Retiro de productos", -2),
    (r"\b(data breach|cyberattack|hacked)\b", "Ataque informático", -2), (r"\bfda\b.*\bapprov", "Aprobación de la FDA", 3),
    (r"\bfda\b.*\breject|\b(fails?|halts?)\b.*\btrial\b", "Revés de un medicamento", -3),
    (r"\b(wins?|awarded|secures?)\b.*\b(contract|deal|order)\b", "Ganó un contrato", 2), (r"\brecord (revenue|sales|profit|quarter|deliveries)\b", "Cifras récord", 2),
    (r"\b(cuts?|lowers?|reduces?)\b.*\b(price target|pt)\b", "Le bajaron el precio objetivo", -1), (r"\b(raises?|lifts?|hikes?|boosts?)\b.*\b(price target|pt)\b", "Le subieron el precio objetivo", 1),
    (r"\b(lawsuit|sued)\b", "Demanda", -1), (r"\b(layoffs?|job cuts)\b", "Despidos", -1), (r"\b(tariffs?|export (ban|curbs?|restrictions?)|sanctions?)\b", "Aranceles o sanciones", -1),
    (r"\b(buyback|repurchase)\b", "Recompra de acciones", 1), (r"\bpartner(s|ship)\b", "Alianza", 1),
    (r"\b(plunges?|plummets?|tumbles?|slumps?|sinks?|shares (are )?(fall|falling|drop|down|trading lower))\b", "La acción cae", -1),
    (r"\b(surges?|soars?|jumps?|rall(y|ies)|shares (are )?(rise|rising|up|trading higher))\b", "La acción sube", 1))
RUIDO = re.compile(r"law firm|shareholder alert|class action|investors? (are )?(encouraged|reminded)|deadline|here'?s how much|if you invested|\$1,?000 invested", re.I)
TEMAS = R((r"\bfed(eral reserve)?\b|interest rate|rate (cut|hike)|\bfomc\b|central bank", "Tasas de interés", 0), (r"inflation|\bcpi\b|consumer prices|\bjobs report\b|unemployment|payrolls", "Inflación y empleo", 0),
          (r"tariff|trade (war|deal|talks)|sanction|export", "Comercio y aranceles", 0), (r"\boil\b|opec|crude|\bgas prices\b|energy", "Petróleo y energía", 0),
          (r"\bwar\b|missile|invasion|airstrike|ceasefire|troops|attack", "Conflictos", 0), (r"stocks?|markets?|wall street|recession|economy|\bgdp\b|bank", "Mercados y economía", 0),
          (r"bitcoin|crypto", "Cripto", 0), (r"\bchips?\b|nvidia|\bai\b|artificial intelligence", "Tecnología", 0))
# No dicen si subirá o bajará, pero pueden hacer saltar el precio: avisan tanto en calls como en puts
RIESGOS = R((r"^(?!.*\bresum).*(\btrading\b.{0,25}\b(halt(s|ed)?|suspend(s|ed)?|suspension|paused?)\b|\b(halt(s|ed)?|suspend(s|ed)?)\b.{0,20}\btrading\b|\b(shares|stock) (are |were )?halted\b)", "Acción suspendida", 0),
            (r"\b(to be acquired|agrees? to be (bought|acquired)|takeover (bid|offer|interest|target|talks)|buyout (bid|offer|talks)|merger (talks|rumou?rs?|speculation|mania|agreement|deal)|in talks to (merge|be acquired))\b", "Posible compra o fusión", 0))
VENTANA, LIMITE, RECIENTE, MUEVE = 72 * 3600, 1.5, 24 * 3600, 3.0  # MUEVE: % contra el cierre de ayer


def clasificar(titular):
    if RUIDO.search(titular):
        return 0, None
    x = [(n, t) for p, t, n in REGLAS if p.search(titular)]
    return max(x, key=lambda q: abs(q[0])) if x else (0, None)


def riesgo(titular):
    return None if RUIDO.search(titular) else next((t for p, t, _ in RIESGOS if p.search(titular)), None)


def _t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


class Noticias:
    def __init__(self, carpeta, opc, acc):
        self.archivo, self.opc, self.acc = os.path.join(carpeta, "noticias.json"), opc, acc
        self.lock, self.error, self.ok, self.mundo, self.fallas, self.leidos = threading.RLock(), None, None, [], [], set()
        self.e = {"frena": False, "art": {}, "mov": {}}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e.update(json.load(f))
        except (FileNotFoundError, ValueError):
            pass
        opc.noticias = self

    def guardar(self):
        with self.lock:
            txt = json.dumps(self.e, ensure_ascii=False)
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            f.write(txt)
        for _ in range(20):
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.1)

    # ---- leer ----
    def _empresas(self):
        ahora = time.time()
        sims = self.opc.vigilados() + list(CRIPTO)
        if not set(sims) <= self.leidos:  # hay empresas nuevas: se leen los tres días completos
            desde = ahora - VENTANA
        else:
            desde = max([ahora - VENTANA] + [a["t"] - 3600 for a in self.e["art"].values()])  # solo lo nuevo, con una hora de margen
        q = {"symbols": ",".join(sims), "limit": 50, "sort": "desc", "start": datetime.fromtimestamp(desde, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        pag, nuevas = None, {}
        for _ in range(30):
            d = self.opc.api.pedir(opciones.DATOS, "/v1beta1/news", **q, **({"page_token": pag} if pag else {}))
            for n in d.get("news") or []:
                tit, url = str(n.get("headline") or "")[:300], str(n.get("url") or "")
                p, tema = clasificar(tit)
                nuevas[str(n["id"])] = {"t": _t(n.get("created_at") or n["updated_at"]), "tit": tit, "url": url if url.startswith("https://") else "", "sim": list(n.get("symbols") or [])[:30], "p": p, "tema": tema, "r": riesgo(tit)}
            pag = d.get("next_page_token")
            if not pag:
                break
        self.leidos = set(sims)
        with self.lock:
            self.e["art"] = {k: a for k, a in {**self.e["art"], **nuevas}.items() if a["t"] > ahora - VENTANA}

    def _rss(self):
        out, mal = [], []
        for fuente, url in MUNDO.items():
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 bot-trading-simulado"}), timeout=15) as r:
                    b = r.read(2_000_000)
                if b"<!ENTITY" in b:
                    raise ValueError("formato no admitido")
                for i in ET.fromstring(b).iter("item"):
                    tit, link, f = (i.findtext("title") or "").strip()[:300], (i.findtext("link") or "").strip(), i.findtext("pubDate")
                    t = parsedate_to_datetime(f).timestamp() if f else time.time()
                    tema = next((x for p, x, _ in TEMAS if p.search(tit)), "Comunicado oficial" if fuente == "Reserva Federal" else None)
                    if tit and tema and time.time() - t < (7 * 86400 if fuente == "Reserva Federal" else 2 * 86400):
                        out.append({"t": t, "tit": tit, "url": link if link.startswith("https://") else "", "fuente": fuente, "tema": tema})
            except Exception as x:
                mal.append(f"{fuente} ({type(x).__name__})")
        self.fallas = mal
        if out or not mal:
            self.mundo = sorted({a["tit"]: a for a in out}.values(), key=lambda a: -a["t"])[:40]

    def ciclo(self):
        time.sleep(15)
        while True:
            try:
                self._rss()
                if self.opc.api and self.opc.reloj:
                    self._empresas()
                    self.ok, self.error = time.time(), None
                    self.guardar()
            except Exception as x:
                self.error = str(x)
                if not isinstance(x, ValueError):
                    traceback.print_exc()
            for _ in range(10 if self.opc.reloj and self.opc.reloj["is_open"] else 30):
                try:
                    self.mover()
                except Exception:
                    traceback.print_exc()
                time.sleep(30)

    # ---- movimientos ----
    def cambio(self, sim):
        """% contra el cierre anterior, solo con un precio de hoy. None si no se sabe."""
        o = self.opc
        if not o.reloj or sim not in o.cot or o.cot_dia.get(sim) != o._hoy():
            return None
        v = [b for b in o.velas.get(sim, []) if b[5] < o._hoy()]
        return (o.cot[sim] / v[-1][4] - 1) * 100 if v and opciones.dias(o._hoy(), v[-1][5]) <= 5 else None

    def mover(self):
        """Guarda la primera vez del día que algo comprado se mueve 3 % o más, para avisar una sola vez."""
        if not self.opc.reloj or not self.opc.reloj["is_open"]:
            return
        hoy, nuevo = self.opc._hoy(), False
        with self.lock:
            for s in {s for _, s, _, _ in self._mias()}:
                x = self.cambio(s)
                if x is not None and abs(x) >= MUEVE and f"{hoy}|{s}" not in self.e["mov"]:
                    self.e["mov"][f"{hoy}|{s}"], nuevo = {"t": time.time(), "pct": round(x, 2)}, True
            if nuevo:
                self.e["mov"] = {k: m for k, m in self.e["mov"].items() if m["t"] > time.time() - VENTANA}
        if nuevo:
            self.guardar()

    def _riesgo(self, sim):
        """La noticia de riesgo más nueva de las últimas 24 horas que hable de esa empresa."""
        with self.lock:
            x = [a for a in self.e["art"].values() if a.get("r") and sim in a["sim"] and len(a["sim"]) <= 3 and time.time() - a["t"] < RECIENTE]
        return max(x, key=lambda a: a["t"]) if x else None

    # ---- opinar ----
    def puntos(self, sim):
        """Suma de temas distintos: pesa más lo reciente y lo que habla solo de esa empresa."""
        mejor, ahora = {}, time.time()
        with self.lock:
            for a in self.e["art"].values():
                if a["p"] and sim in a["sim"]:
                    x = a["p"] * 0.5 ** ((ahora - a["t"]) / 86400) * (1 if len(a["sim"]) <= 2 else 0.5 if len(a["sim"]) <= 5 else 0.2)
                    if abs(x) > abs(mejor.get(a["tema"], (0,))[0]):
                        mejor[a["tema"]] = (x, a)
        top = max(mejor.values(), key=lambda q: abs(q[0]))[1] if mejor else None
        return round(sum(x for x, _ in mejor.values()), 2), top

    def para(self, sim, tipo="call"):
        """Opinión para una compra que gana si sube (call o acción) o si baja (put)."""
        p, a = self.puntos(sim)
        q, r = p if tipo == "call" else -p, self._riesgo(sim)
        if r and q > -LIMITE:
            return {"op": "riesgo", "puntos": p, "tema": r["r"], "tit": r["tit"], "url": r["url"], "t": r["t"]}
        return {"op": "a favor" if q >= LIMITE else "en contra" if q <= -LIMITE else "neutral", "puntos": p, **({"tema": a["tema"], "tit": a["tit"], "url": a["url"], "t": a["t"]} if a else {})}

    def revisar(self, sim, tipo="call"):
        """Solo detiene una compra automática si el dueño lo activó."""
        if self.e["frena"]:
            o = self.para(sim, tipo)
            if o["op"] in ("en contra", "riesgo"):
                raise ValueError(f"noticias {'en contra' if o['op'] == 'en contra' else 'de riesgo'} ({o['tema']})")

    def _mias(self):
        return [("opciones", opciones.partes(k)["sim"], opciones.partes(k)["tipo"], p) for k, p in list(self.opc.e["posiciones"].items())] + \
               [("acciones", s, "call", p) for s, p in list(self.acc.e["posiciones"].items())]

    def alertas(self):
        """Noticias en contra o de riesgo, y movimientos fuertes, de algo que ya está comprado; solo lo posterior a la compra."""
        out = []
        for cuenta, s, tipo, p in self._mias():
            o = self.para(s, tipo)
            if o["op"] in ("en contra", "riesgo") and o["t"] > p["t"]:
                out.append({"id": f"{cuenta}|{s}|{o['t']:.0f}|n", "clase": "noticia", "cuenta": cuenta, "que": s, "sim": s, "t": o["t"], "precio": None, "invertido": None, "neto": None,
                            "motivo": o["tema"], "detalle": None, "tit": o["tit"], "url": o["url"], "op": o["op"]})
            with self.lock:
                mov = [(k, m) for k, m in self.e["mov"].items() if k.endswith("|" + s) and m["t"] > p["t"]]
            for k, m in mov:
                out.append({"id": f"{cuenta}|{k}|m", "clase": "movimiento", "cuenta": cuenta, "que": s, "sim": s, "t": m["t"], "precio": None, "invertido": None, "neto": None,
                            "pct": m["pct"], "motivo": f"{s} {'subió' if m['pct'] > 0 else 'bajó'} {abs(m['pct']):.1f} % contra el cierre anterior", "detalle": None})
        return out

    # ---- panel ----
    def accion(self, a):
        if a not in ("no_avisa", "no_frena"):
            raise ValueError("acción desconocida")
        with self.lock:
            self.e["frena"] = a == "no_frena"
        self.guardar()

    def resumen(self):
        with self.lock:
            sims = {s for a in self.e["art"].values() if a["p"] or a.get("r") for s in a["sim"]} & set(self.opc.vigilados() + list(CRIPTO))
            total = len(self.e["art"])
        fuertes = [{"sim": CRIPTO.get(s, s), **self.para(s)} for s in sims]
        mueve = [{"sim": s, "pct": x, **self.para(s)} for s in self.opc.vigilados() for x in [self.cambio(s)] if x is not None and abs(x) >= MUEVE]
        g = {}
        for o in [y for c in (self.opc.e, self.acc.e) for y in c.get("previas", []) + c["operaciones"]]:
            if o.get("noticia"):
                x = g.setdefault(o["noticia"]["op"], [0, 0, 0.0])
                x[0], x[1], x[2] = x[0] + 1, x[1] + (o["neto"] > 0), x[2] + o["neto"]
        return {"frena": self.e["frena"], "ok": self.ok, "error": self.error, "conectada": bool(self.opc.api), "leidas": total, "desde": min((a["t"] for a in self.e["art"].values()), default=None), "fallas": self.fallas,
                "mias": [{"cuenta": c, "sim": s, "tipo": t if c == "opciones" else "acción", **self.para(s, t)} for c, s, t, _ in self._mias()],
                "fuertes": sorted((x for x in fuertes if abs(x["puntos"]) >= LIMITE or x["op"] == "riesgo"), key=lambda x: (x["op"] != "riesgo", -abs(x["puntos"])))[:12], "mueve": sorted(mueve, key=lambda x: -abs(x["pct"])), "mundo": self.mundo[:20],
                "medida": [{"op": k, "n": v[0], "ganadas": v[1], "neto": v[2]} for k, v in sorted(g.items())]}
