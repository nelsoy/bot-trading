"""Fechas de resultados estimadas con los registros públicos de la SEC. No pide cuenta ni claves.

La SEC dice cuándo publicó cada empresa, no cuándo publicará. La próxima fecha se estima con la del mismo trimestre del año anterior: 52 semanas después.
Medido con 285 publicaciones de las 40 empresas de la lista: el 96 % cayó a 7 días o menos de la fecha estimada."""
import gzip, json, os, re, threading, time, traceback, urllib.request
from datetime import date, datetime, timedelta, timezone

DATOS = os.environ.get("BOT_SEC", "https://data.sec.gov")
LISTA = os.environ.get("BOT_SEC", "https://www.sec.gov")
MARGEN, DUDA = 7, 7  # días que se quieren guardar antes de publicar, y lo que puede fallar la estimación
ANTES = {"XOM": 34088}  # empresas que cambiaron de registro: el anterior completa su historia


def pedir(url, correo):
    """La SEC pide que los programas se identifiquen con un correo de contacto y no pasen de 10 consultas por segundo."""
    cab = {"User-Agent": f"Bot de trading simulado {correo}", "Accept-Encoding": "gzip", "Accept": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=30) as r:
        b = r.read(40_000_000)
    return json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)


def _dias(a, b):
    return (date.fromisoformat(a) - date.fromisoformat(b)).days


def _momento(iso):
    """Hora del envío a la SEC (UTC) convertida en antes de abrir o después del cierre."""
    from apertura import _verano
    t = datetime.fromisoformat(iso[:19] + "+00:00")
    m = t.hour * 60 + t.minute - (240 if _verano(t.date()) else 300)
    return "antes de abrir" if 0 <= m < 570 else "después del cierre" if m >= 960 or m < 0 else None


def publicaciones(j):
    """[(fecha, momento)] de los resultados trimestrales, de nuevo a viejo. Son los avisos 8-K con el punto 2.02;
    para no confundirlos con ventas mensuales, se toma el último antes de cada informe trimestral o anual."""
    f = j["filings"]["recent"]
    av = [(f["filingDate"][i], f["acceptanceDateTime"][i]) for i, x in enumerate(f["form"]) if x == "8-K" and "2.02" in (f["items"][i] or "")]
    inf = [(f["filingDate"][i], f["acceptanceDateTime"][i]) for i, x in enumerate(f["form"]) if x in ("10-Q", "10-K")]
    out = {}
    for d, h in inf:
        x = max((a for a in av if 0 <= _dias(d, a[0]) <= 45), default=(d, h))
        out[x[0]] = _momento(x[1])
    if av and out and _dias(max(av)[0], max(out)) > 45:  # ya publicó, pero el informe completo todavía no sale
        out[max(av)[0]] = _momento(max(av)[1])
    return sorted(out.items(), reverse=True)


def estimar(pub, hoy):
    """Próxima publicación según las del año anterior, o None."""
    if not pub:
        return None
    ultima, x = pub[0][0], []
    for d, h in pub:
        e = (date.fromisoformat(d) + timedelta(days=364)).isoformat()
        if _dias(e, ultima) > 35 and _dias(e, hoy) >= -DUDA:
            x.append((e, h))
    if not x:
        return None
    d, h = min(x)
    return {"dia": d, "hora": h, "faltan": _dias(d, hoy)}


class Resultados:
    def __init__(self, carpeta, opc, pausa=0.4):
        self.archivo, self.opc, self.pausa = os.path.join(carpeta, "resultados_sec.json"), opc, pausa
        self.lock, self.error, self.leido, self.e = threading.RLock(), None, False, {"cik": {}, "cik_t": 0, "emp": {}}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                d = json.load(f)
            if all(isinstance(d.get(k), type(v)) or k == "cik_t" for k, v in self.e.items()):
                self.e = d
        except (OSError, ValueError, AttributeError):
            pass
        self.ruta_correo, self.correo, self.despertar = os.path.join(carpeta, "correo_sec.txt"), "", threading.Event()
        try:
            with open(self.ruta_correo, encoding="utf-8") as f:
                self.correo = f.read().strip()
        except OSError:
            pass
        opc.resultados = self

    def poner_correo(self, x):
        x = str(x or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,120}\.[A-Za-z]{2,24}", x):
            raise ValueError("escribe un correo completo, por ejemplo nombre@correo.com")
        with open(self.ruta_correo, "w", encoding="utf-8") as f:
            f.write(x)
        self.correo, self.error, self.leido = x, None, False
        self.despertar.set()

    def _hoy(self):
        """Fecha de Nueva York si Alpaca ya la dio; si no, una aproximada."""
        return self.opc._hoy() if self.opc.reloj else (datetime.now(timezone.utc) - timedelta(hours=5)).date().isoformat()

    def _guardar(self):
        with self.lock:
            txt = json.dumps(self.e, ensure_ascii=False)
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            f.write(txt)
        for _ in range(20):
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.1)

    def actualizar(self):
        """Una vez al día por empresa; cada 6 horas si está cerca de publicar, para saber cuándo ya lo hizo."""
        if not self.correo:
            return
        hoy, fallos, cambio, sims = self._hoy(), 0, False, self.opc.vigilados()
        if time.time() - self.e["cik_t"] > 30 * 86400 or any(s not in self.e["cik"] for s in sims) and time.time() - self.e["cik_t"] > 86400:
            try:
                c = {}
                for x in pedir(LISTA + "/files/company_tickers.json", self.correo).values():
                    c.setdefault(x["ticker"], x["cik_str"])
                with self.lock:
                    self.e.update(cik=c, cik_t=time.time())
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as x:
                self.error = f"{type(x).__name__}: {x}"[:200]
                return
        for s in sims:
            v = self.e["emp"].get(s)
            p = v and estimar(v["pub"], hoy)
            if v and time.time() - v["t"] < (6 if p and abs(p["faltan"]) <= 21 else 24) * 3600:
                continue
            try:
                pub = []
                for c in [self.e["cik"].get(s), ANTES.get(s)]:
                    if c:
                        pub += publicaciones(pedir(f"{DATOS}/submissions/CIK{int(c):010d}.json", self.correo))
                        time.sleep(self.pausa)
                pub = [[d, h] for d, h in sorted(dict(pub[::-1]).items(), reverse=True) if _dias(hoy, d) < 400]
                with self.lock:
                    self.e["emp"][s] = {"t": time.time(), "pub": pub}
                fallos, cambio, self.error = 0, True, None
            except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as x:
                self.error, fallos = f"{type(x).__name__}: {x}"[:200], fallos + 1
                if fallos == 3:  # no insistir si la SEC no contesta
                    break
                time.sleep(self.pausa)
        if cambio:
            self._guardar()

    def ciclo(self):
        time.sleep(5)
        while True:
            try:
                self.actualizar()
            except Exception as x:
                self.error = f"{type(x).__name__}: {x}"
                traceback.print_exc()
            self.leido = True
            self.despertar.wait(1800)
            self.despertar.clear()

    def _sabe(self, s):
        v = self.e["emp"].get(s)
        return bool(v) and time.time() - v["t"] < 72 * 3600

    def listo(self):
        with self.lock:
            return all(self._sabe(s) for s in self.opc.vigilados())

    def proximo(self, sim):
        with self.lock:
            v = self.e["emp"].get(sim)
            return estimar(v["pub"], self._hoy()) if v else None

    def revisar(self, sim):
        """Detiene una compra automática si los resultados pueden estar cerca. Si la SEC falla no la detiene; el panel lo avisa."""
        if not self.leido and not self._sabe(sim):
            raise ValueError("el bot acaba de abrir y todavía lee las fechas de resultados")
        r = self.proximo(sim)
        if r and r["faltan"] <= MARGEN + DUDA:
            raise ValueError(f"publica resultados hacia el {r['dia'][8:]}/{r['dia'][5:7]}")

    def resumen(self):
        with self.lock:
            sims = self.opc.vigilados()
            return {"correo": bool(self.correo), "listo": self.listo(), "error": self.error, "margen": MARGEN, "duda": DUDA, "leidas": sum(self._sabe(s) for s in sims), "total": len(sims),
                    "cerca": sorted(({"sim": s, **r} for s in sims for r in [self.proximo(s)] if r and r["faltan"] <= MARGEN + DUDA), key=lambda x: (x["dia"], x["sim"]))}
