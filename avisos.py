"""Tablero de avisos: junta las compras y ventas simuladas de las tres cuentas, de la más nueva a la más vieja."""


def _una(cuenta, que, t, p, invertido, motivo, neto, abierta, salida=None, precio_v=None, motivo_v=None, sim=None, det=None, nota=None, maq=None):
    base = {"cuenta": cuenta, "que": que, "sim": sim, "invertido": invertido, "nota": nota, "maq": maq}
    out = [{**base, "id": f"{cuenta}|{que}|{t:.0f}|c", "clase": "compra", "t": t, "precio": p, "motivo": motivo, "abierta": abierta,
            "neto": neto if abierta else None, "detalle": det}]
    if not abierta:
        out.append({**base, "id": f"{cuenta}|{que}|{salida:.0f}|v", "clase": "venta", "t": salida, "precio": precio_v, "motivo": motivo_v, "neto": neto})
    return out


def juntar(cri, opc, acc, cfg, extra=(), cuantos=80):
    """Recibe los estados que ya arma cada cuenta. Lo invertido va sin comisiones; el resultado sí las descuenta."""
    a, des, com = [], 1 - cfg["deslizamiento_pct"] / 100, 1 - cfg["comision_pct"] / 100
    for k, p in cri["posiciones"].items():
        a += _una("cripto", k.split("-")[0], p["t"], p["precio"], p["usd"], "a mano" if p.get("mano") else None,
                  p["cant"] * p["ultimo"] * des * com - p["usd"] - p["com"], True, sim=k)
    for o in cri["operaciones"]:
        a += _una("cripto", o["par"].split("-")[0], o["entrada"], o["p_entrada"], o["usd"], None, o["neto"], False,
                  o["salida"], o["p_salida"], o["motivo"], o["par"])
    for p in acc["posiciones"]:
        a += _una("acciones", p["sim"], p["t"], p["precio"], p["usd"], p["motivo"], p["neto"], True, sim=p["sim"], nota=p.get("noticia"), maq=p.get("maq"))
    for o in acc["operaciones"]:
        a += _una("acciones", o["accion"], o["entrada"], o["p_entrada"], o["usd"], None, o["neto"], False, o["salida"], o["p_salida"], o["motivo"], o["accion"], nota=o.get("noticia"), maq=o.get("maq"))
    for p in opc["posiciones"]:
        a += _una("opciones", f"{p['n']} × {p['nombre']}", p["t"], p["precio"], p["costo"], p["motivo"], p["neto"], True, sim=p["sim"], det=p.get("razones"), nota=p.get("noticia"), maq=p.get("maq"))
    for o in opc["operaciones"]:
        a += _una("opciones", f"{o['cantidad']} × {o['nombre']}", o["entrada"], o["p_entrada"], o["costo"], None, o["neto"], False,
                  o["salida"], o["p_salida"], o["motivo"], o["nombre"].split()[0], o.get("razones"), o.get("noticia"), o.get("maq"))
    for k, o in cri.get("pendientes", {}).items():
        a.append({"id": f"cripto|{k}|{o['t']:.0f}|e", "clase": "orden", "cuenta": "cripto", "que": k.split("-")[0], "sim": k, "t": o["t"], "precio": o["limite"],
                  "motivo": "Orden de " + o["lado"] + " esperando su precio", "neto": None, "invertido": None})
    return sorted(a + list(extra), key=lambda x: -x["t"])[:cuantos]
