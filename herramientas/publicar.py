"""Uso: python herramientas/publicar.py 1.2.0 "nota" "nota"   (después: git commit y push)"""
import hashlib, json, os, sys
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, R)
sys.dont_write_bytecode = True
import actualizar as a
rutas = [f for f in os.listdir(R) + ["web/" + x for x in os.listdir(R + "/web")] if a.VALIDO.fullmatch(f) and f not in a.FIJOS]
a.numero(sys.argv[1])
m = {"version": sys.argv[1], "notas": sys.argv[2:],
     "archivos": {f: hashlib.sha256(open(os.path.join(R, f), "rb").read()).hexdigest() for f in sorted(rutas)}}
json.dump(m, open(os.path.join(R, "version.json"), "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=1)
print(m["version"], len(rutas), "archivos")
