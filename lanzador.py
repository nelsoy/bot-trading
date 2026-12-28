"""Abre el bot, lo reinicia tras una actualización y la deshace si la versión nueva no arranca."""
import json, os, shutil, subprocess, sys, time

AQUI = os.path.dirname(os.path.abspath(__file__))
PENDIENTE = os.path.join(AQUI, "datos_bot", "actualizacion.json")
FALLO = os.path.join(AQUI, "datos_bot", "actualizacion_fallida.txt")


def deshacer():
    with open(PENDIENTE, encoding="utf-8") as f:
        p = json.load(f)
    for ruta in p["nuevos"]:
        viejo, actual = os.path.join(p["respaldo"], ruta), os.path.join(AQUI, ruta)
        if os.path.exists(viejo):
            shutil.copy2(viejo, actual)
        elif os.path.exists(actual):
            os.remove(actual)
    os.remove(PENDIENTE)
    with open(FALLO, "w", encoding="utf-8") as f:
        f.write("La actualización no arrancó y se volvió a la versión anterior.")
    print("La versión nueva no arrancó. Volviendo a la anterior...")


def main():
    if os.path.exists(PENDIENTE):  # se cortó la luz a mitad de una actualización
        deshacer()
    extra = sys.argv[1:]
    while True:
        env = {**os.environ, "BOT_LANZADOR": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        p = subprocess.Popen([sys.executable, os.path.join(AQUI, "bot.py"), *extra], env=env)
        t = time.time()
        try:
            while p.poll() is None:
                time.sleep(0.5)
                # si la versión nueva no se confirma en 90 s, está colgada
                if os.path.exists(PENDIENTE) and time.time() - t > 90 and p.poll() is None:
                    p.kill()
                    p.wait()
        except KeyboardInterrupt:
            p.wait()
            return 0
        if p.returncode == 75:
            print("Reiniciando con la versión nueva...")
        elif os.path.exists(PENDIENTE):
            deshacer()
        else:
            return p.returncode
        extra = ["--sin-navegador"]


if __name__ == "__main__":
    sys.exit(main())
