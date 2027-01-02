"""Bot de trading SIMULADO. Abre el panel en el navegador."""
import calendario, json, os, secrets, sys, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

AQUI = os.path.dirname(os.path.abspath(__file__))
ERRORES = os.path.join(AQUI, "datos_bot", "error_inicio.txt")


def anotar():
    """Guarda el error de arranque; el panel lo muestra cuando el bot logra abrir."""
    traceback.print_exc()
    try:
        os.makedirs(os.path.dirname(ERRORES), exist_ok=True)
        with open(ERRORES, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
    except OSError:
        pass


def insistir(f, veces=20):
    """Windows (antivirus o copia en la nube) puede retener un archivo recién escrito unos segundos."""
    for i in range(veces):
        try:
            return f()
        except Exception as x:
            if i == 0 or i == veces - 1:
                anotar()
            if i == veces - 1 or not isinstance(x, (OSError, ImportError, ValueError)):
                raise
            time.sleep(0.5)


def _modulos():
    global actualizar, avisos, Acciones, DayTrading, Diario, Enlaces, Escalper, INTRADIA, Investigador, Maquina, Noticias, Opciones, Practicas, REGLAS, Reinicio, Resultados, Simulador, Telefono
    import actualizar
    import avisos
    from acciones import Acciones
    from daytrading import DayTrading
    from diario import Diario
    from enlaces import Enlaces
    from investigador import INTRADIA
    from escalper import REGLAS, Escalper
    from investigador import Investigador
    from maquina import Maquina
    from noticias import Noticias
    from opciones import Opciones
    from practicas import Practicas
    from reinicio import Reinicio
    from resultados import Resultados
    from simulador import Simulador
    from telefono import Telefono


# Se cortó la luz a mitad de una copia: se le pasa al lanzador para que restaure el respaldo
_a_medias = os.path.join(AQUI, "datos_bot", "actualizacion_copiando.json")
if __name__ == "__main__" and os.path.exists(_a_medias) and os.environ.get("BOT_LANZADOR"):
    os.replace(_a_medias, _a_medias.replace("_copiando", ""))
    os._exit(1)

insistir(_modulos)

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
                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self' wss://ws-feed.exchange.coinbase.com; img-src data:; font-src data:"}.items():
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
            for marca, archivo in (("<!--FUENTES-->", "fuentes.html"), ("<!--GRAFICOS-->", "graficos.html")):
                try:
                    with open(os.path.join(AQUI, "web", archivo), encoding="utf-8") as f:
                        pagina = pagina.replace(marca, f.read())
                except OSError:
                    pass  # sin las fuentes, el panel usa las de Windows
            return self._enviar(200, pagina.encode(), "text/html; charset=utf-8")
        if self.path == "/api/estado" and self._permitido():
            c, o, a = SIM.estado(), OPC.estado(), ACC.estado()
            return self._enviar(200, {**c, "op": o, "ac": a, "dt": DAY.estado(), "sc": ESC.estado(), "etapas": REI.etapas[-6:], "cuentan": REI.cuentan(), "avisos": avisos.juntar(c, o, a, c["cfg"], NOT.alertas() + DAY.avisos()), "tel": {"estado": "remoto"} if self._remoto() else TEL.e})
        if self.path.startswith("/api/grafico?") and self._permitido():
            q = parse_qs(urlsplit(self.path).query)
            try:
                return self._enviar(200, SIM.grafico(q.get("par", [""])[0], q.get("marco", [""])[0]))
            except Exception as x:
                return self._enviar(503, {"error": str(x)})
        if self.path.startswith(("/api/opciones/grafico?", "/api/opciones/contratos?", "/api/acciones/grafico?")) and self._permitido():
            u = urlsplit(self.path)
            sim = parse_qs(u.query).get("sim", [""])[0]
            try:
                return self._enviar(200, ACC.grafico(sim) if "acciones" in u.path else OPC.grafico(sim) if u.path.endswith("grafico") else OPC.contratos(sim))
            except Exception as x:
                return self._enviar(503, {"error": str(x)})
        if self.path.startswith(("/api/day/grafico", "/api/scalping/")) and self._permitido():
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if "day" in u.path:
                    return self._enviar(200, DAY.grafico())
                return self._enviar(200, ESC.detalle(q.get("k", "control")) if u.path.endswith("detalle") else
                                    ESC.grafico(q.get("k", "control"), q.get("sim", "QQQ"), q.get("dia", ""), int(q.get("mover", 0))))
            except Exception as x:
                return self._enviar(503, {"error": str(x)})
        if self.path == "/api/enlaces" and self._permitido():
            return self._enviar(200, {**ENL.resumen(), "pruebas": INV.e.get("intradia", {}), "practicas": PRA.resumen(), "falla": PRA.error})
        if self.path == "/api/diario" and self._permitido():
            return self._enviar(200, DIA.resumen())
        if self.path == "/api/noticias" and self._permitido():
            return self._enviar(200, {**NOT.resumen(), "calendario": calendario.proximos()})
        if self.path.startswith("/api/pruebas") and self._permitido():
            u = urlsplit(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                return self._enviar(200, INV.detalle(q.get("k"), q.get("id")) if u.path.endswith("detalle") else INV.resumen(q.get("k"), q.get("orden")))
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
            elif d.get("accion") == "en_aplicar":
                PRA.poner(d.get("prueba"), bool(d.get("si")))
            elif str(d.get("accion")).startswith("di_"):
                DIA.accion(d["accion"], d)
            elif str(d.get("accion")).startswith("en_"):
                ENL.accion(d["accion"], d, self._remoto())
            elif d.get("accion") == "todo_cero":
                REI.todo(d.get("capital"))
            elif str(d.get("accion")).startswith("op_"):
                if self._remoto() and d["accion"] in ("op_claves", "op_desconectar"):
                    raise ValueError("eso solo se cambia desde la PC")
                if d["accion"] == "op_correo":
                    RES.poner_correo(d.get("correo"))
                else:
                    OPC.accion(d["accion"], d)
            elif str(d.get("accion")).startswith("no_"):
                NOT.accion(d["accion"])
            elif str(d.get("accion")).startswith("pr_"):
                INV.accion(d["accion"])
            elif str(d.get("accion")).startswith("ac_"):
                ACC.accion(d["accion"], d)
            elif str(d.get("accion")).startswith("dt_"):
                DAY.accion(d["accion"], d)
            elif str(d.get("accion")).startswith("sc_"):
                ESC.accion(d["accion"])
            else:
                SIM.accion(d.get("accion"), d)
            DIA.despues(d.get("accion"))
            self._enviar(200, {"ok": True})
        except (ValueError, TypeError, KeyError) as x:
            self._enviar(400, {"error": str(x)})
        except OSError as x:
            self._enviar(500, {"error": str(x)})

    def log_message(self, *a):
        pass


def _notas():
    try:
        with open(os.path.join(AQUI, "version.json"), encoding="utf-8") as f:
            return json.load(f)["notas"]
    except (OSError, ValueError, KeyError):
        return []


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
    SIM = insistir(lambda: Simulador(os.path.join(AQUI, "datos_bot")))
    TEL = insistir(lambda: Telefono(os.path.join(AQUI, "datos_bot"), PUERTO))
    OPC = insistir(lambda: Opciones(os.path.join(AQUI, "datos_bot")))
    SIM.bolsa = lambda s, dias: OPC.api.historia(s, dias, OPC.api.reloj()) if OPC.api else None
    ACC = insistir(lambda: Acciones(os.path.join(AQUI, "datos_bot"), OPC))
    SIM.regla_acciones = lambda: ACC.e["cfg"]["perfil"]
    INV = insistir(lambda: Investigador(os.path.join(AQUI, "datos_bot"), SIM))
    threading.Thread(target=SIM.ciclo, daemon=True).start()
    threading.Thread(target=INV.ciclo, daemon=True).start()
    INV.api = lambda: OPC.api
    NOT = insistir(lambda: Noticias(os.path.join(AQUI, "datos_bot"), OPC, ACC))
    threading.Thread(target=NOT.ciclo, daemon=True).start()
    RES = insistir(lambda: Resultados(os.path.join(AQUI, "datos_bot"), OPC))
    threading.Thread(target=RES.ciclo, daemon=True).start()
    DAY = insistir(lambda: DayTrading(os.path.join(AQUI, "datos_bot"), OPC))
    threading.Thread(target=DAY.ciclo, daemon=True).start()
    ESC = insistir(lambda: Escalper(os.path.join(AQUI, "datos_bot"), OPC, DAY))
    ENL = insistir(lambda: Enlaces(os.path.join(AQUI, "datos_bot")))
    PRA = Practicas(ENL, INTRADIA, lambda: OPC.api)
    threading.Thread(target=PRA.ciclo, daemon=True).start()
    REI = insistir(lambda: Reinicio(os.path.join(AQUI, "datos_bot"), SIM, ACC, OPC, DAY, ESC))
    DIA = insistir(lambda: Diario(os.path.join(AQUI, "datos_bot"), {"cripto": SIM, "ac": ACC, "op": OPC, "dt": DAY, "sc": ESC}, REGLAS, actualizar.instalada(), _notas()))
    threading.Thread(target=ESC.ciclo, daemon=True).start()
    threading.Thread(target=OPC.ciclo, daemon=True).start()
    threading.Thread(target=Maquina(OPC, ACC).ciclo, daemon=True).start()
    threading.Thread(target=SIM.vigilar_version, daemon=True).start()
    print("Bot de trading SIMULADO en marcha:", url)
    print("Deja esta ventana abierta. Para apagarlo, ciérrala.")
    insistir(OPC.estado)
    insistir(ACC.estado)
    insistir(DAY.estado)
    insistir(ESC.estado)
    insistir(SIM.estado)  # si la versión nueva está rota, falla aquí y el lanzador vuelve a la anterior

    def _pagina():
        with open(os.path.join(AQUI, "web", "index.html"), encoding="utf-8") as f:
            return f.read()
    if "__CLAVE__" not in insistir(_pagina):
        sys.exit(1)
    if insistir(actualizar.confirmar):
        SIM.evento(f"Versión {actualizar.instalada()} instalada")
        print("Actualizado a la versión", actualizar.instalada())
    try:
        with open(ERRORES, encoding="utf-8") as f:
            causas = [x for x in f.read().splitlines() if x and not x.startswith((" ", "Traceback", "20", "During", "The above"))]
        os.replace(ERRORES, ERRORES[:-4] + "_visto.txt")
        for x in list(dict.fromkeys(causas))[-3:]:
            SIM.evento("Problema al arrancar, ya superado: " + x[:200])
    except OSError:
        pass
    if "--sin-navegador" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
