"""Precios públicos de Coinbase Exchange. No usa cuenta ni claves."""
import csv, json, os, time, urllib.error, urllib.request
from datetime import datetime, timezone

BASE = os.environ.get("BOT_API", "https://api.exchange.coinbase.com")
HORA = 3600


def pedir(ruta, intentos=4):
    for i in range(intentos):
        try:
            r = urllib.request.Request(BASE + ruta, headers={"User-Agent": "bot-trading-simulado/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(r, timeout=15) as x:
                return json.loads(x.read())
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500 or i == intentos - 1:
                raise
        except (OSError, ValueError):
            if i == intentos - 1:
                raise
        time.sleep(1.5 * (i + 1))


def cotizacion(par):
    d = pedir(f"/products/{par}/ticker", 2)
    compra, venta = float(d["bid"]), float(d["ask"])
    if not 0 < compra <= venta:
        raise ValueError(f"cotización inválida de {par}")
    return {"bid": compra, "ask": venta, "precio": float(d["price"])}


_cortas = {}


def cortas(par, seg):
    """Las últimas 300 velas de pocos minutos, solo para mirar el gráfico. La última todavía se está formando."""
    t, v = _cortas.get((par, seg), (0, None))
    if time.time() - t > 5:
        v = sorted([int(x[0]), float(x[3]), float(x[2]), float(x[1]), float(x[4]), float(x[5])] for x in pedir(f"/products/{par}/candles?granularity={seg}", 2))
        _cortas[(par, seg)] = (time.time(), v)
    return v


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Velas:
    """Velas cerradas (de 1 h si no se dice otra cosa), guardadas en disco para no descargarlas de nuevo."""

    def __init__(self, carpeta, seg=HORA):
        self.carpeta, self.seg = carpeta, seg
        os.makedirs(carpeta, exist_ok=True)
        self.mem = {}

    def _ruta(self, par):
        return os.path.join(self.carpeta, par + ("-1h.csv" if self.seg == HORA else f"-{self.seg}s.csv"))

    def _leer(self, par):
        if par not in self.mem:
            d = {}
            try:
                with open(self._ruta(par), newline="") as f:
                    for r in csv.reader(f):
                        if len(r) == 6:
                            d[int(r[0])] = [int(r[0])] + [float(x) for x in r[1:]]
            except (FileNotFoundError, ValueError):
                pass
            self.mem[par] = d
        return self.mem[par]

    def _bajar(self, par, desde, hasta, d, avisar=None):
        t = desde
        while t < hasta:
            f = min(t + 299 * self.seg, hasta)
            for v in pedir(f"/products/{par}/candles?granularity={self.seg}&start={_iso(t)}&end={_iso(f)}"):
                ts, lo, hi, op, cl, vol = int(v[0]), *map(float, v[1:6])
                if ts % self.seg == 0 and ts + self.seg <= time.time() and 0 < lo <= min(op, cl) <= max(op, cl) <= hi:
                    d[ts] = [ts, op, hi, lo, cl, vol]
            t = f + self.seg
            if avisar:
                avisar(par, min(1, (t - desde) / max(1, hasta - desde)))
            time.sleep(0.15)

    def obtener(self, par, dias, avisar=None):
        d = dict(self._leer(par))
        ahora = int(time.time()) // self.seg * self.seg
        ini, n = ahora - dias * 86400, len(d)
        if d:
            if min(d) - ini > 2 * 86400:
                self._bajar(par, ini, min(d), d, avisar)
            if max(d) + self.seg < ahora:
                self._bajar(par, max(d) + self.seg, ahora, d, avisar)
        else:
            self._bajar(par, ini, ahora, d, avisar)
        out = [d[k] for k in sorted(d)]
        if len(d) != n:
            tmp = self._ruta(par) + ".tmp"
            with open(tmp, "w", newline="") as f:
                csv.writer(f).writerows(out)
            os.replace(tmp, self._ruta(par))
            self.mem[par] = d
        return [v for v in out if v[0] >= ini]
