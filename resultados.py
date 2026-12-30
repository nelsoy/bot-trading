"""Calendario de resultados: cuándo publica ganancias cada empresa. Lee el calendario público de Nasdaq; no pide cuenta ni claves.

Las fechas lejanas suelen ser estimadas y pueden cambiar, por eso se vuelven a leer."""
import gzip, json, os, re, threading, time, traceback, urllib.request
from datetime import date, datetime, timedelta, timezone

BASE = os.environ.get("BOT_NASDAQ", "https://api.nasdaq.com")
MARGEN = 7  # no se compra una opción si la empresa publica dentro de estos días
HORIZONTE = 45
HORAS = {"time-pre-market": "antes de abrir", "time-after-hours": "después del cierre"}


def leer_dia(dia):
    """{símbolo: momento} de las empresas que publican ese día. Avisa con ValueError si la respuesta no es la esperada."""
    r = urllib.request.Request(f"{BASE}/api/calendar/earnings?date={dia}", headers={"User-Agent": "Mozilla/5.0 bot-trading-simulado", "Accept": "application/json"})
    with urllib.request.urlopen(r, timeout=20) as x:
        b = x.read(5_000_000)
    d = json.loads(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)
    if not isinstance(d, dict) or (d.get("status") or {}).get("rCode") != 200:
        raise ValueError("Nasdaq no dio el calendario")
    d = d.get("data") or {}
    if d.get("asOf") and datetime.strptime(d["asOf"], "%a, %b %d, %Y").date().isoformat() != dia:
        raise ValueError("Nasdaq respondió otro día")
    return {str(f["symbol"]).strip().upper(): HORAS.get(f.get("time")) for f in d.get("rows") or [] if f.get("symbol")}


class Resultados:
    def __init__(self, carpeta, opc, pausa=1.0):
        self.archivo, self.opc, self.pausa = os.path.join(carpeta, "resultados.json"), opc, pausa
        self.lock, self.error, self.dias, self.leido = threading.RLock(), None, {}, False
        try:
            with open(self.archivo, encoding="utf-8") as f:
                d = json.load(f)
            self.dias = {k: v for k, v in d.items() if re.fullmatch(r"\d{4}-\d\d-\d\d", k) and isinstance(v["t"], (int, float)) and isinstance(v["emp"], dict)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        opc.resultados = self

    def _hoy(self):
        """Fecha de Nueva York si Alpaca ya la dio; si no, una aproximada."""
        return self.opc._hoy() if self.opc.reloj else (datetime.now(timezone.utc) - timedelta(hours=5)).date().isoformat()

    @staticmethod
    def _habiles(hoy, n):
        h = date.fromisoformat(hoy)
        return [x.isoformat() for x in (h + timedelta(days=i) for i in range(n + 1)) if x.weekday() < 5]

    def _guardar(self):
        with self.lock:
            txt = json.dumps(self.dias, ensure_ascii=False)
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            f.write(txt)
        for _ in range(20):
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.1)

    def actualizar(self):
        """Lee lo que falta o está viejo: lo cercano cada 12 horas, lo lejano cada 3 días."""
        hoy, cerca, fallos, cambio = self._hoy(), set(self._habiles(self._hoy(), MARGEN + 3)), 0, False
        with self.lock:
            self.dias = {k: v for k, v in self.dias.items() if k >= hoy}
        for d in self._habiles(hoy, HORIZONTE):
            if time.time() - self.dias.get(d, {"t": 0})["t"] < (12 if d in cerca else 72) * 3600:
                continue
            try:
                emp = leer_dia(d)
                with self.lock:
                    self.dias[d] = {"t": time.time(), "emp": emp}
                fallos, cambio, self.error = 0, True, None
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as x:
                self.error, fallos = f"{type(x).__name__}: {x}"[:200], fallos + 1
                if fallos == 3:  # no insistir si Nasdaq no contesta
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
            time.sleep(1800)

    def listo(self):
        """El calendario de los próximos días está completo y no tiene más de dos días."""
        with self.lock:
            return all(time.time() - self.dias.get(d, {"t": 0})["t"] < 48 * 3600 for d in self._habiles(self._hoy(), MARGEN))

    def proximo(self, sim):
        """Próxima publicación conocida, o None. Lo que salió hoy antes de abrir ya no cuenta."""
        hoy = self._hoy()
        with self.lock:
            for d in sorted(self.dias):
                if d >= hoy and sim in self.dias[d]["emp"]:
                    hora = self.dias[d]["emp"][sim]
                    if d == hoy and hora == HORAS["time-pre-market"]:
                        continue
                    return {"dia": d, "hora": hora, "faltan": (date.fromisoformat(d) - date.fromisoformat(hoy)).days}

    def revisar(self, sim):
        """Detiene una compra automática si los resultados están cerca. Si Nasdaq falla no la detiene; el panel lo avisa."""
        if not self.leido and not self.listo():
            raise ValueError("el bot acaba de abrir y todavía lee el calendario de resultados")
        r = self.proximo(sim)
        if r and r["faltan"] <= MARGEN:
            raise ValueError(f"publica resultados el {r['dia'][8:]}/{r['dia'][5:7]}")

    def resumen(self):
        with self.lock:
            return {"listo": self.listo(), "error": self.error, "margen": MARGEN,
                    "cerca": sorted(({"sim": s, **r} for s in self.opc.vigilados() for r in [self.proximo(s)] if r and r["faltan"] <= MARGEN), key=lambda x: (x["dia"], x["sim"]))}
