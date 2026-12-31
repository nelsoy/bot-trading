"""Prueba automática de salidas: comprueba que cada cuenta vende cuando debe y no antes, y que nunca gasta lo que no tiene.

Corre en un proceso aparte, con precios inventados y carpetas temporales. De tus cuentas solo lee los ajustes; no escribe nada en ellas."""
import json, os, subprocess, sys, tempfile, time
from datetime import date, timedelta

AQUI = os.path.dirname(os.path.abspath(__file__))
HOY = "2026-03-18"  # un miércoles cualquiera con bolsa


def correr():
    """La llama el panel."""
    r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, timeout=120, cwd=AQUI, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise ValueError("la prueba de salidas falló: " + (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["sin detalle"])[-1][:200])
    return {"t": time.time(), "filas": json.loads(r.stdout)}


def _ajustes(archivo):
    try:
        with open(os.path.join(AQUI, "datos_bot", archivo), encoding="utf-8") as f:
            return json.load(f)["cfg"]
    except (OSError, ValueError, KeyError):
        return {}


def _probar():
    import agresivo, datos, motor, opciones
    from acciones import Acciones
    from daytrading import DayTrading
    from opciones import Opciones
    from simulador import Simulador
    filas = []

    def anota(cuenta, caso, espera, sale):
        filas.append({"cuenta": cuenta, "caso": caso, "espera": espera, "sale": sale, "ok": espera == sale})

    def motivo(ops):
        return "vende: " + ops[-1]["motivo"] if ops else "no vende"

    # ---- Cripto ----
    cfg, P, ahora = _ajustes("estado.json"), "BTC-USD", 1773835200 + 3600
    precio = {}
    datos.cotizacion = lambda p: {"bid": precio["x"], "ask": precio["x"] * 1.0001}

    def cripto(**mas):
        s = Simulador(tempfile.mkdtemp())
        s.e["cfg"].update({k: v for k, v in cfg.items() if k in s.e["cfg"]})
        s.e["cfg"].update(pares=[P], marco="6h", estrategia="tendencia", **mas)
        s.e["posiciones"][P] = {"cant": 0.001, "precio": 100000.0, "usd": 100.0, "com": 0.5, "stop": 93000.0, "t": ahora - 9e4, "ultimo": 100000.0, "estrategia": "tendencia", "marco": "6h", "mano": False}
        return s
    for x, esp in ((93000.0, "vende: stop"), (93001.0, "no vende")):
        s = cripto()
        precio["x"] = x
        s.paso(ahora)
        anota("Cripto", f"stop en 93,000 y precio en {x:,.0f}", esp, motivo(s.e["operaciones"]))
    s = cripto(orden="ya")
    s.e["activo"], cierre = True, ahora // 21600 * 21600
    n = 420 * 6
    vel = [[cierre - (n - i) * 3600, *[100000 + 5 * i - (6000 if i >= n - 6 else 0)] * 4, 1] for i in range(n)]
    s.velas.obtener = lambda p, d: vel
    precio["x"] = 105000.0
    s.paso(cierre + 60)
    anota("Cripto", "la vela cierra bajo el mínimo de las 24 anteriores", "vende: señal", motivo(s.e["operaciones"]))

    # ---- Opciones ----
    cfg = _ajustes("opciones.json")
    plano = [[0, 100.0, 101.0, 99.0, 100.0, (date.fromisoformat(HOY) - timedelta(days=90 - i)).isoformat(), 1] for i in range(90)]

    def cuenta():
        o = Opciones(tempfile.mkdtemp())
        o.e["cfg"].update({k: v for k, v in cfg.items() if k in o.e["cfg"]})
        o.reloj = {"timestamp": HOY + "T11:00:00-04:00", "is_open": True, "next_open": "", "next_close": ""}
        o.velas, o.cot, o.cot_dia = {"XYZ": plano}, {"XYZ": 100.0}, {"XYZ": HOY}
        return o

    def contrato(d, k=100):
        return "XYZ" + (date.fromisoformat(HOY) + timedelta(days=d)).strftime("%y%m%d") + f"C{k * 1000:08d}"

    def opcion(bid, d=30, ask=None, abierto=True, velas=None):
        o, c = cuenta(), contrato(d)
        o.reloj["is_open"] = abierto
        o.velas["XYZ"] = velas or plano
        o.e["efectivo"] -= 500.65
        o.e["posiciones"][c] = {"n": 1, "precio": 5.0, "costo": 500.0, "com": 0.65, "t": 0, "dia": plano[-1][5], "bid": 5.0, "ask": 5.1, "tq": HOY, "delta": .5, "accion": 100.0, "motivo": "señal"}
        o._salidas({c: {"latestQuote": {"bp": bid, "ap": ask or bid + 0.02, "t": HOY + "T15:00:00Z"}}})
        return o
    b = cuenta().e["cfg"]
    sto, met, dd = 5 * (1 - b["stop_pct"] / 100), 5 * (1 + b["meta_pct"] / 100), int(b["salir_dias"])
    sto, met = int(sto * 100 + 1e-6) / 100, -(-int(met * 1000 + .5) // 10) / 100
    for t, o, esp in ((f"pagada a 5.00, baja a {sto:.2f} (stop de {b['stop_pct']:g} %)", opcion(sto), "vende: stop"),
                      (f"pagada a 5.00, baja solo a {sto + .05:.2f}", opcion(sto + .05), "no vende"),
                      (f"pagada a 5.00, sube a {met:.2f} (meta de {b['meta_pct']:g} %)", opcion(met), "vende: meta"),
                      (f"pagada a 5.00, sube solo a {met - .05:.2f}", opcion(met - .05), "no vende"),
                      (f"quedan {dd} días para que venza", opcion(5.0, dd), "vende: quedan pocos días"),
                      (f"quedan {dd + 1} días para que venza", opcion(5.0, dd + 1), "no vende"),
                      ("la acción cierra bajo su mínimo reciente", opcion(4.0, velas=plano[:-1] + [[0, 100.0, 100.0, 90.0, 91.0, plano[-1][5], 1]]), "vende: giro de la acción"),
                      ("precio roto: compra 1.00 y venta 4.00", opcion(1.0, ask=4.0), "no vende"),
                      ("toca el stop con la bolsa cerrada", opcion(sto, abierto=False), "no vende")):
        anota("Opciones", t, esp, motivo(o.e["operaciones"]))
    o, c = cuenta(), contrato(-2, 95)
    o.e["posiciones"][c] = {"n": 1, "precio": 5.0, "costo": 500.0, "com": 0.65, "t": 0, "dia": HOY, "bid": 5.0, "ask": 5.1, "tq": HOY, "delta": .5, "accion": 100.0, "motivo": "señal"}
    o._salidas({})
    anota("Opciones", "venció con la PC apagada; la acción quedó 5.00 sobre el precio pactado", "vende: vencimiento a 5.00", motivo(o.e["operaciones"]) + (f" a {o.e['operaciones'][-1]['p_salida']:.2f}" if o.e["operaciones"] else ""))
    o = opcion(sto)
    esperado = o.e["cfg"]["capital"] - 500.65 + sto * 100 - o.e["cfg"]["comision"]
    anota("Opciones", "efectivo después de vender en el stop", f"{esperado:,.2f} $", f"{o.e['efectivo']:,.2f} $")

    # ---- Efectivo: compra hasta agotar ----
    o, neg, rech = cuenta(), False, 0
    for i in range(12):
        k = {"contrato": contrato(30, 90 + i), "sim": "XYZ", "tipo": "call", "n": 20, "bid": 3.0, "ask": 3.1 + i % 3, "tq": HOY, "delta": .5, "nombre": "XYZ"}
        try:
            o._comprar(k, "prueba")
            o.e["posiciones"][k["contrato"]]["bid"] = 9.0  # las anteriores suben: el permiso por operación crece, el efectivo no
        except ValueError:
            rech += 1
        neg = neg or o.e["efectivo"] < 0
    anota("Opciones", "12 compras seguidas, más de las que se pueden pagar", "rechaza algunas y el efectivo nunca baja de cero", ("rechaza algunas" if rech else "no rechaza") + (" y el efectivo baja de cero" if neg else " y el efectivo nunca baja de cero"))

    # ---- Acciones ----
    cfg = _ajustes("acciones.json")

    def acciones(x):
        o = cuenta()
        a = Acciones(tempfile.mkdtemp(), o)
        a.e["cfg"].update({k: v for k, v in cfg.items() if k in a.e["cfg"]})
        o.cot["XYZ"] = x
        a.e["posiciones"]["XYZ"] = {"cant": 10.0, "precio": 100.0, "usd": 1000.0, "stop": 92.0, "ultimo": 100.0, "t": 0, "dia": plano[-1][5], "motivo": "rotación", "noticia": None}
        return o, a
    for x, esp in ((92.0, "vende: stop"), (92.01, "no vende")):
        o, a = acciones(x)
        a.paso()
        anota("Acciones", f"stop en 92.00 y precio en {x:.2f}", esp, motivo(a.e["operaciones"]))
    o, a = acciones(100.0)
    a.e.update(posiciones={"GE": {**a.e["posiciones"]["XYZ"], "stop": 1.0}}, activo=True)
    a.e["cfg"]["perfil"] = "agresivo"
    for i, s in enumerate(agresivo.LISTA):
        sube = 0.5 - i * 0.02  # GE es la última de la lista: la más débil
        o.velas[s] = [[v[0], 100 + sube * j, 101 + sube * j, 99 + sube * j, 100 + sube * j, v[5], 1] for j, v in enumerate(plano)]
        o.cot[s], o.cot_dia[s] = o.velas[s][-1][4], HOY
    a.paso()
    anota("Acciones", "en la revisión semanal ya no está entre las más fuertes", "vende: perdió fuerza", motivo(a.e["operaciones"]))

    # ---- Day trading ----
    def day(x, m, lado=1, cierre=960, f=HOY, barras=()):
        d = DayTrading(tempfile.mkdtemp(), cuenta())
        d.e["pos"] = {"sim": "QQQ", "lado": lado, "precio": 600.0, "cant": 8.0, "usd": 4800.0, "r": 2.7, "stop": 600 - 2.7 * lado, "meta": 600 + 13.5 * lado, "ultimo": 600.0, "t": 0, "f": f, "min": 580, "visto": m - .1 if f == HOY else 700}
        d._mirar, d._barras = lambda: x, lambda *a: list(barras)
        d._cuidar(HOY, m, cierre)
        return motivo(d.e["operaciones"])
    for t, sale, esp in (("al alza desde 600.00, baja a 597.30 (stop)", day(597.3, 700), "vende: stop"), ("al alza desde 600.00, baja solo a 597.40", day(597.4, 700), "no vende"),
                         ("al alza desde 600.00, sube a 613.50 (meta)", day(613.5, 700), "vende: meta"), ("a la baja desde 600.00, sube a 602.70 (stop)", day(602.7, 700, -1), "vende: stop"),
                         ("son las 15:54 de Nueva York", day(601.0, 954.9), "no vende"), ("son las 15:55 de Nueva York", day(601.0, 955), "vende: fin del día"),
                         ("la bolsa cierra a las 13:00 y son las 12:55", day(601.0, 775, cierre=780), "vende: fin del día"),
                         ("la PC se apagó y el stop se tocó ese día", day(605.0, 600, f="2026-03-17", barras=[(701, 600, 601, 599, 600), (702, 599, 599.5, 596, 597)]), "vende: stop")):
        anota("Day trading", t, esp, sale)
    return filas


if __name__ == "__main__":
    print(json.dumps(_probar()))
