"""Actualización desde GitHub: descarga, verifica, respalda y reemplaza. Nunca toca datos_bot."""
import hashlib, json, os, re, shutil, time, urllib.error, urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
FUENTE = os.environ.get("BOT_FUENTE", "https://raw.githubusercontent.com/nelsoy/bot-trading/main/")
DATOS = os.path.join(AQUI, "datos_bot")
PENDIENTE = os.path.join(DATOS, "actualizacion.json")
# Mientras se copia se usa otro nombre: si el lanzador ve PENDIENTE con el bot abierto hace más de 90 s, lo cree colgado y lo cierra
COPIANDO = os.path.join(DATOS, "actualizacion_copiando.json")
REINICIAR = 75  # código de salida que le pide al lanzador abrir de nuevo
# lanzador.py e INICIAR.bat no se tocan: son los que pueden deshacer una actualización mala
VALIDO = re.compile(r"(web/)?[a-z_]+\.(py|html)|LEEME\.txt")
FIJOS = {"lanzador.py"}


def numero(v):
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(v)):
        raise ValueError("número de versión no válido")
    return tuple(map(int, v.split(".")))


def instalada():
    try:
        with open(os.path.join(AQUI, "version.json"), encoding="utf-8") as f:
            return json.load(f)["version"]
    except (OSError, ValueError, KeyError):
        return "0.0.0"


def _bajar(ruta):
    r = urllib.request.Request(FUENTE + ruta, headers={"User-Agent": "bot-trading", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(r, timeout=20) as x:
        b = x.read(2_000_001)
    if len(b) > 2_000_000:
        raise ValueError(f"{ruta} es demasiado grande")
    return b


def buscar():
    """Devuelve el manifiesto si hay una versión más nueva; si no, None."""
    try:
        crudo = _bajar("version.json")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("todavía no hay actualizaciones publicadas") from None
        raise
    except OSError:
        raise ValueError("no pude conectar con GitHub") from None
    m = json.loads(crudo)
    if numero(m["version"]) <= numero(instalada()):
        return None
    for ruta, h in m["archivos"].items():
        if not VALIDO.fullmatch(ruta) or ruta in FIJOS or not re.fullmatch(r"[0-9a-f]{64}", h):
            raise ValueError(f"archivo no permitido en la actualización: {ruta}")
    m["_crudo"] = crudo
    return m


def preparar(m):
    """Descarga y verifica todo antes de cambiar nada."""
    nuevos = {}
    for ruta, h in m["archivos"].items():
        b = _bajar(ruta)
        if hashlib.sha256(b).hexdigest() != h:
            raise ValueError(f"{ruta} no coincide con lo publicado; espera 5 minutos y prueba otra vez")
        if ruta.endswith(".py"):
            compile(b, ruta, "exec")
        nuevos[ruta] = b
    nuevos["version.json"] = m["_crudo"]
    return nuevos


def aplicar(nuevos):
    respaldo = os.path.join(DATOS, "respaldo-" + instalada())
    shutil.rmtree(respaldo, ignore_errors=True)
    for ruta in nuevos:
        viejo = os.path.join(AQUI, ruta)
        if os.path.exists(viejo):
            os.makedirs(os.path.dirname(os.path.join(respaldo, ruta)), exist_ok=True)
            shutil.copy2(viejo, os.path.join(respaldo, ruta))
    with open(COPIANDO, "w", encoding="utf-8") as f:
        json.dump({"respaldo": respaldo, "nuevos": list(nuevos)}, f)
    for ruta, b in nuevos.items():
        destino = os.path.join(AQUI, ruta)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino + ".tmp", "wb") as f:
            f.write(b)
        for i in range(20):  # el antivirus de Windows puede retener el archivo un instante
            try:
                os.replace(destino + ".tmp", destino)
                break
            except PermissionError:
                if i == 19:
                    raise
                time.sleep(0.25)


def entregar():
    """Copia terminada: avisa al lanzador. Hay que cerrar el programa justo después."""
    os.replace(COPIANDO, PENDIENTE)


def confirmar():
    """La versión nueva arrancó bien."""
    if os.path.exists(PENDIENTE):
        os.remove(PENDIENTE)
        return True
    return False
