"""Bot de trading SIMULADO. Abre el panel en el navegador."""
import json, os, secrets, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from urllib.parse import parse_qs, urlsplit

import actualizar
from opciones import Opciones
from simulador import Simulador
from telefono import Telefono

AQUI = os.path.dirname(os.path.abspath(__file__))
PUERTO = int(os.environ.get("BOT_PUERTO", "8790"))
CLAVE = secrets.token_urlsafe(24)
ANFITRIONES = {f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}"}


class Servidor(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # en Windows evita abrir dos copias a la vez
    daemon_threads = True


class Panel(BaseHTTPRequestHandler):
    def _enviar(self, cod, cuerpo, tipo="application/json; charset=utf-8"):
        b = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(cod)
        for k, v in {"Content-Type": tipo, "Content-Length": str(len(b)), "Cache-Control": "no-store",
                     "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; font-src data:"}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _remoto(self):
        """Lo que llega por Tailscale trae estas cabeceras; el navegador de esta PC no."""
        return "X-Forwarded-For" in self.headers or "Tailscale-User-Login" in self.headers

    def _permitido(self, clave=True):
        ok = TEL.permite(self.headers) if self._remoto() else self.headers.get("Host") in ANFITRIONES
        return ok and (not clave or secrets.compare_digest(self.headers.get("X-Clave", "").encode("latin-1", "replace"), CLAVE.encode()))

    def do_GET(self):
        if self.path == "/" and self._permitido(False):
            with open(os.path.join(AQUI, "web", "index.html"), encoding="utf-8") as f:
                pagina = f.read().replace("__CLAVE__", CLAVE)
            try:
                with open(os.path.join(AQUI, "web", "fuentes.html"), encoding="utf-8") as f:
                    pagina = pagina.replace("<!--FUENTES-->", f.read())
            except OSError:
                pass  # sin las fuentes, el panel usa las de Windows
            return self._enviar(200, pagina.encode(), "text/html; charset=utf-8")
        if self.path == "/api/estado" and self._permitido():
            return self._enviar(200, {**SIM.estado(), "op": OPC.estado(), "tel": {"estado": "remoto"} if self._remoto() else TEL.e})
        if self.path.startswith("/api/grafico?") and self._permitido():
            q = parse_qs(urlsplit(self.path).query)
            try:
                return self._enviar(200, SIM.grafico(q.get("par", [""])[0], q.get("marco", [""])[0]))
            except Exception as x:
                return self._enviar(503, {"error": str(x)})
        if self.path.startswith(("/api/opciones/grafico?", "/api/opciones/contratos?")) and self._permitido():
            u = urlsplit(self.path)
            sim = parse_qs(u.query).get("sim", [""])[0]
            try:
                return self._enviar(200, OPC.grafico(sim) if u.path.endswith("grafico") else OPC.contratos(sim))
            except Exception as x:
                return self._enviar(503, {"error": str(x)})
        if self.path == "/" and self._remoto():
            return self._enviar(403, "Este panel solo abre con la misma cuenta de Tailscale de la PC del bot.".encode(), "text/plain; charset=utf-8")
        self._enviar(404, {"error": "no encontrado"})

    def do_POST(self):
        if not self._permitido():
            return self._enviar(403, {"error": "recarga la página del panel"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n < 10000:
                raise ValueError("petición no válida")
            d = json.loads(self.rfile.read(n))
            if d.get("accion") in ("tel_conectar", "tel_quitar"):
                if self._remoto():
                    raise ValueError("eso solo se cambia desde la PC")
                TEL.conectar() if d["accion"] == "tel_conectar" else TEL.quitar()
            elif str(d.get("accion")).startswith("op_"):
                if self._remoto() and d["accion"] in ("op_claves", "op_desconectar"):
                    raise ValueError("eso solo se cambia desde la PC")
                OPC.accion(d["accion"], d)
            else:
                SIM.accion(d.get("accion"), d)
            self._enviar(200, {"ok": True})
        except (ValueError, TypeError, KeyError) as x:
            self._enviar(400, {"error": str(x)})
        except OSError as x:
            self._enviar(500, {"error": str(x)})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PUERTO}/"
    srv = None
    for _ in range(60 if os.path.exists(actualizar.PENDIENTE) else 1):  # tras actualizar, Windows puede tardar en soltar el puerto
        try:
            srv = Servidor(("127.0.0.1", PUERTO), Panel)
            break
        except OSError:
            time.sleep(0.5)
    if not srv:
        print("El bot ya está abierto. Abriendo el panel:", url)
        webbrowser.open(url)
        sys.exit(0)
    SIM = Simulador(os.path.join(AQUI, "datos_bot"))
    TEL = Telefono(os.path.join(AQUI, "datos_bot"), PUERTO)
    OPC = Opciones(os.path.join(AQUI, "datos_bot"))
    threading.Thread(target=SIM.ciclo, daemon=True).start()
    threading.Thread(target=OPC.ciclo, daemon=True).start()
    threading.Thread(target=SIM.vigilar_version, daemon=True).start()
    print("Bot de trading SIMULADO en marcha:", url)
    print("Deja esta ventana abierta. Para apagarlo, ciérrala.")
    OPC.estado()
    SIM.estado()  # si la versión nueva está rota, falla aquí y el lanzador vuelve a la anterior
    with open(os.path.join(AQUI, "web", "index.html"), encoding="utf-8") as f:
        if "__CLAVE__" not in f.read():
            sys.exit(1)
    if actualizar.confirmar():
        SIM.evento(f"Versión {actualizar.instalada()} instalada")
        print("Actualizado a la versión", actualizar.instalada())
    if "--sin-navegador" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
