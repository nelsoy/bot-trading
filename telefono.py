"""Panel en el teléfono con Tailscale. Solo entra la misma cuenta de Tailscale de esta PC; nada queda público."""
import json, os, re, shutil, subprocess, threading

import qrcodegen


class Falla(Exception):
    pass


def _programa():
    fijo = os.environ.get("BOT_TAILSCALE")
    if fijo:
        return fijo if os.path.exists(fijo) else None
    for r in (os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe"),
              "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):
        if os.path.exists(r):
            return r
    return shutil.which("tailscale")


def _correr(*args, espera=25):
    try:
        p = subprocess.run([_programa(), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=espera, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as x:  # pide un permiso en la web y se queda esperando
        return 1, (x.stdout or b"").decode("utf-8", "replace")
    except OSError as x:
        return 1, str(x)


def _qr(txt):
    q = qrcodegen.QrCode.encode_text(txt, qrcodegen.QrCode.Ecc.MEDIUM)
    n = q.get_size()
    return {"n": n, "d": "".join(f"M{x} {y}h1v1h-1z" for y in range(n) for x in range(n) if q.get_module(x, y))}


class Telefono:
    def __init__(self, carpeta, puerto):
        self.archivo, self.puerto, self.lock = os.path.join(carpeta, "telefono.json"), puerto, threading.Lock()
        self.e = {"estado": "apagado"}
        self.host = self.cuenta = None
        try:
            with open(self.archivo, encoding="utf-8") as f:
                d = json.load(f)
            self._listo(d["host"], d["cuenta"])
        except (OSError, ValueError, KeyError):
            pass

    def _listo(self, host, cuenta):
        self.host, self.cuenta = host, cuenta
        url = f"https://{host}/"
        self.e = {"estado": "listo", "url": url, "cuenta": cuenta, "qr": _qr(url)}

    def permite(self, cabeceras):
        """Tailscale agrega la cuenta de quien entra y borra la que mande el navegador."""
        quien = cabeceras.get("Tailscale-User-Login", "").strip().lower()
        host = (cabeceras.get("X-Forwarded-Host") or cabeceras.get("Host", "")).lower()
        return bool(self.host and quien) and host == self.host and quien == self.cuenta.lower()

    def conectar(self):
        if self.e["estado"] == "conectando":
            raise ValueError("ya se está conectando")
        self.e = {"estado": "conectando"}
        threading.Thread(target=self._conectar, daemon=True).start()

    def _conectar(self):
        with self.lock:
            try:
                if not _programa():
                    self.e = {"estado": "instalar"}
                    return
                cod, txt = _correr("status", "--json")
                try:
                    d = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
                except ValueError:
                    raise Falla("Tailscale no responde. Ábrelo en esta PC y prueba otra vez.") from None
                if d.get("BackendState") != "Running":
                    raise Falla("Tailscale está apagado o sin sesión. Ábrelo en esta PC, conéctalo y prueba otra vez.")
                nombre = d["Self"]["DNSName"].rstrip(".").lower()
                cuenta = d["User"][str(d["Self"]["UserID"])]["LoginName"]
                if not re.fullmatch(r"[a-z0-9.-]+\.ts\.net", nombre) or "@" not in cuenta:
                    raise Falla("No pude leer el nombre de esta PC en Tailscale.")
                cod, txt = _correr("serve", "--bg", f"--https={self.puerto}", f"http://127.0.0.1:{self.puerto}")
                if cod:
                    link = re.search(r"https://login\.tailscale\.com/[\w./?=&%-]+", txt)
                    if link:
                        self.e = {"estado": "permiso", "link": link.group()}
                        return
                    raise Falla("Tailscale no aceptó la conexión: " + (" ".join(txt.split())[:200] or "sin detalles"))
                self._listo(f"{nombre}:{self.puerto}", cuenta)
                with open(self.archivo, "w", encoding="utf-8") as f:
                    json.dump({"host": self.host, "cuenta": cuenta}, f)
            except Falla as x:
                self.e = {"estado": "error", "texto": str(x)}
            except Exception as x:
                self.e = {"estado": "error", "texto": f"No se pudo conectar ({type(x).__name__})."}

    def quitar(self):
        with self.lock:
            self.host = self.cuenta = None  # desde aquí el bot ya no acepta al teléfono
            if os.path.exists(self.archivo):
                os.remove(self.archivo)
            cod, txt = _correr("serve", f"--https={self.puerto}", "off") if _programa() else (0, "")
            self.e = {"estado": "apagado"}
