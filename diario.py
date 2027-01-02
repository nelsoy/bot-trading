"""Diario del bot: anota solo cada cambio de regla, guarda el motivo que escriba el usuario y mide qué pasó después. No compra ni vende."""
import json, os, secrets, threading, time, traceback

TOPE = 600  # letras por nota
ACTIVO = "activo"
REINICIA = {"cero": "cripto", "ac_cero": "ac", "op_cero": "op", "dt_cero": "dt", "sc_cero": "sc", "todo_cero": None}
FRENO = {"reanudar": "cripto", "ac_reanudar": "ac", "op_reanudar": "op", "dt_reanudar": "dt"}
NUEVE = ["control", "rup2", "rupmovil", "giro", "alligator", "toque", "tresvelas", "cuatromedias", "momentum"]  # las que había antes del Diario
# Cambios importantes de antes de que existiera el Diario, sacados de las notas de cada versión. De estos no se mide el resultado
ANTES = [
    ("2026-12-27", "ac", "Cuenta nueva de Acciones", "Empezó la cuenta simulada de acciones, aparte de la de opciones."),
    ("2026-12-27", "cripto", "Órdenes que esperan en cripto", "Para pagar menos comisión. Si la orden no se llena, sale al instante."),
    ("2026-12-28", "op", "Regla agresiva en Acciones y Opciones", "Se elige en Ajustes. Vigila 40 empresas."),
    ("2026-12-28", "op", "Regla Trader en Opciones", "Combina la vela del día con varias confirmaciones."),
    ("2026-12-29", "op", "Opciones evita los resultados de las empresas", "No compra si la empresa está por publicar sus resultados."),
    ("2026-12-30", "dt", "Cuenta nueva de Day trading", "Rango de 9:00 a 9:30 de Nueva York en QQQ, una operación al día."),
    ("2026-12-31", "dt", "Day trading decide a las 8:47 de Texas", "A esa hora el rango ya está completo con los precios gratis."),
    ("2026-12-31", "sc", "Cuenta nueva de Scalping", "Nueve reglas en papel, comparadas con la de Day trading."),
]


class Diario:
    def __init__(self, carpeta, cuentas, reglas, version, notas):
        """cuentas: {"cripto": objeto con .e, ...}; reglas: las de scalping."""
        self.archivo, self.cuentas, self.reglas, self.lock = os.path.join(carpeta, "diario.json"), cuentas, reglas, threading.RLock()
        self.e = {"entradas": [], "foto": None, "version": None}
        try:
            with open(self.archivo, encoding="utf-8") as f:
                self.e.update(json.load(f))
        except FileNotFoundError:
            pass
        except ValueError:  # archivo dañado: se aparta y se empieza otro; el bot tiene que poder abrir
            os.replace(self.archivo, self.archivo + time.strftime(".%Y%m%d-%H%M%S.danado"))
        if self.e["foto"] is None:
            self.e["foto"] = {**self.foto(), "reglas": NUEVE}
            for dia, c, titulo, texto in ANTES:
                self._anota("antes", c, titulo, time.mktime(time.strptime(dia + " 12:00", "%Y-%m-%d %H:%M")), porque=texto)
        if self.e["version"] != version:
            self._anota("version", None, f"Versión {version} instalada", lineas=notas)
            self.e["version"] = version
        self.revisar()
        self.guardar()

    def guardar(self):
        with self.lock:
            with open(self.archivo + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.e, f, ensure_ascii=False)
            for i in range(20):  # el antivirus de Windows puede retener el archivo un instante
                try:
                    return os.replace(self.archivo + ".tmp", self.archivo)
                except PermissionError:
                    if i == 19:
                        raise
                    time.sleep(0.1)

    def _anota(self, tipo, cuenta, titulo, t=None, **mas):
        self.e["entradas"].append({"id": secrets.token_hex(6), "t": t or time.time(), "tipo": tipo, "cuenta": cuenta, "titulo": titulo, "porque": "", **mas})

    def foto(self):
        """Las reglas y ajustes de ahora."""
        # por JSON, para comparar igual lo que se leyó del archivo y lo que está en memoria
        return json.loads(json.dumps({"cuentas": {k: {**x.e.get("cfg", {}), ACTIVO: bool(x.e.get(ACTIVO))} for k, x in self.cuentas.items()}, "reglas": list(self.reglas)}))

    def revisar(self, accion=None):
        """Compara con la última foto y anota lo que cambió. Se llama al abrir y después de cada botón del panel."""
        with self.lock:
            vieja, nueva, n = self.e["foto"], self.foto(), len(self.e["entradas"])
            if accion in REINICIA:
                self._anota("cero", REINICIA[accion], "Empezaste de nuevo " + ("en todas las cuentas" if REINICIA[accion] is None else "en esta cuenta"),
                            capital=next((c["capital"] for k, c in nueva["cuentas"].items() if "capital" in c and REINICIA[accion] in (k, None)), None))
            if accion in FRENO:
                self._anota("freno", FRENO[accion], "Quitaste el freno")
            for k, c in nueva["cuentas"].items():
                a = vieja["cuentas"].get(k, c)
                d = [[q, a[q], v] for q, v in c.items() if q in a and a[q] != v and not (q == "capital" and accion in REINICIA)]
                if [x for x in d if x[0] != ACTIVO]:
                    self._anota("ajuste", k, "Ajustes adaptados a la cantidad nueva" if accion in REINICIA else "Cambiaste los ajustes", cambios=[x for x in d if x[0] != ACTIVO])
                if c[ACTIVO] != a.get(ACTIVO, c[ACTIVO]):
                    self._anota("activo", k, "Activaste la cuenta" if c[ACTIVO] else "Pusiste la cuenta en pausa")
            for r in nueva["reglas"]:
                if r not in vieja["reglas"]:
                    x = self.reglas[r]
                    self._anota("regla", "sc", "Regla nueva: " + x.nombre, regla=r, porque=getattr(x, "porque", ""), lineas=[x.texto])
            self.e["foto"] = nueva
            if accion and len(self.e["entradas"]) != n:
                self.guardar()

    def despues(self, accion):
        """Un fallo del Diario no puede estropear el botón que se pulsó."""
        try:
            self.revisar(accion)
        except Exception:
            traceback.print_exc()

    def accion(self, a, d):
        texto = str(d.get("texto") or "").strip()[:TOPE]
        with self.lock:
            x = next((x for x in self.e["entradas"] if x["id"] == d.get("id")), None)
            if a == "di_nota":
                if not texto:
                    raise ValueError("escribe algo en la nota")
                self._anota("nota", None, "Tu nota", porque=texto)
            elif a == "di_porque" and x:
                x["porque"] = texto
            elif a == "di_borrar" and x and x["tipo"] == "nota":  # solo se borran las notas propias; los cambios quedan
                self.e["entradas"].remove(x)
            else:
                raise ValueError("esa anotación no existe")
            self.guardar()

    def _ops(self, cuenta, regla=None):
        e = self.cuentas[cuenta].e
        cs = ([e["cuentas"][regla]] if regla else list(e["cuentas"].values())) if cuenta == "sc" else [e]
        return [o for c in cs for o in c.get("previas", []) + c["operaciones"]]

    def _resultado(self, x, hasta):
        """Lo que ganó o perdió lo comprado desde este cambio hasta el siguiente de la misma cuenta."""
        o = [o["neto"] for o in self._ops(x["cuenta"], x.get("regla")) if x["t"] <= o["entrada"] < (hasta or 9e12)]
        r = {"n": len(o), "ganadas": sum(y > 0 for y in o), "neto": sum(o), "hasta": hasta}
        if x.get("regla"):
            p = ((self.cuentas["sc"].e.get("prueba") or {}).get("reglas") or {}).get(x["regla"])
            r["prueba"] = p and {k: {"n": p[k]["n"], "cuenta_pct": p[k].get("cuenta_pct")} for k in ("antes", "reciente")}
        return r

    def resumen(self):
        with self.lock:
            out, sig = [], {}
            for x in sorted(self.e["entradas"], key=lambda x: -x["t"]):
                y = dict(x)
                if x["tipo"] in ("ajuste", "regla"):
                    y["res"] = self._resultado(x, None if x.get("regla") else sig.get(x["cuenta"]))
                if x["tipo"] == "ajuste":
                    sig[x["cuenta"]] = x["t"]
                out.append(y)
            return {"entradas": out}
