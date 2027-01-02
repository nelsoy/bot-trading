"""Enlaces que el usuario guarda para que Claude los analice. El bot no los abre ni los lee: solo los guarda en esta PC."""
import json, os, re, threading, time
from urllib.parse import parse_qsl, urlencode, urlsplit

import analisis

MAXIMO, LARGO = 200, 600
RASTREO = re.compile(r"utm_|igsh|fbclid|gclid|^si$|^feature$|^ref$")


def clave(u):
    """La misma página, aunque llegue con otros adornos en el enlace."""
    p = urlsplit(u)
    h, c = (p.hostname or "").removeprefix("www.").removeprefix("m."), p.path.rstrip("/")
    ig = re.search(r"/(?:reels?|p|tv)/([\w-]+)", c)
    if h == "instagram.com" and ig:
        return "instagram:" + ig[1]
    q = sorted((k, v) for k, v in parse_qsl(p.query) if not RASTREO.search(k))
    if h == "youtu.be" or h == "youtube.com":
        v = c.strip("/") if h == "youtu.be" else dict(q).get("v") or c.rsplit("/", 1)[-1]
        return "youtube:" + v
    return h + (c.lower() if h == "github.com" else c) + ("?" + urlencode(q) if q else "")


def sacar(texto):
    """Los enlaces que haya en un texto pegado, sin repetir."""
    out = {}
    for u in re.findall(r"https?://[^\s<>\"'`]+", str(texto)):
        u = u.rstrip(".,;:!?)]}»”")
        try:
            if len(u) <= LARGO and "." in (urlsplit(u).hostname or ""):
                out.setdefault(clave(u), u)
        except ValueError:
            pass
    return out


class Enlaces:
    def __init__(self, carpeta):
        self.archivo, self.lock = os.path.join(carpeta, "enlaces.json"), threading.RLock()
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.lista = json.load(f)
        except FileNotFoundError:
            self.lista = []
        self.hechos = {clave(a["url"]): a for a in analisis.ANALISIS}

    def guardar(self):
        with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.lista, f, ensure_ascii=False)
        for _ in range(10):  # el antivirus de Windows puede retener el archivo un instante
            try:
                return os.replace(self.archivo + ".tmp", self.archivo)
            except PermissionError:
                time.sleep(0.1)
        raise OSError("no pude guardar los enlaces")

    def accion(self, a, d, remoto=False):
        with self.lock:
            if a == "en_agregar":
                nuevos, nota = sacar(d.get("texto", "")), " ".join(str(d.get("nota") or "").split())[:300]
                if not nuevos:
                    raise ValueError("no encontré ningún enlace; debe empezar con https://")
                hay = {x["id"] for x in self.lista}
                faltan = {k: u for k, u in nuevos.items() if k not in hay and k not in self.hechos}
                if not faltan:
                    raise ValueError("ya está analizado, míralo más abajo" if any(k in self.hechos for k in nuevos) else "ese enlace ya estaba guardado")
                if len(self.lista) + len(faltan) > MAXIMO:
                    raise ValueError(f"caben {MAXIMO} enlaces; borra alguno antes de añadir más")
                self.lista += [{"id": k, "url": u, "nota": nota, "t": time.time(), "de": "teléfono" if remoto else "PC", "copiado": None} for k, u in faltan.items()]
            elif a == "en_borrar":
                self.lista = [x for x in self.lista if x["id"] != d.get("id")]
            elif a == "en_copiado":
                for x in self.lista:
                    if x["id"] in (d.get("ids") or []):
                        x["copiado"] = time.time()
            else:
                raise ValueError("acción desconocida")
            self.guardar()

    def resumen(self):
        with self.lock:
            return {"pendientes": [x for x in reversed(self.lista) if x["id"] not in self.hechos], "hechos": analisis.ANALISIS}
