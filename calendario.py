"""Datos económicos de Estados Unidos que suelen mover los precios. Fechas oficiales de la Reserva Federal y de la Oficina de Estadísticas Laborales (BLS).

Las fechas pueden cambiar: la Fed movió las suyas en noviembre de 2026. Para otro año hay que añadirlas aquí."""
from datetime import date, datetime, timedelta, timezone

from apertura import _verano

FED = "La Fed decide las tasas", "Sube, baja o deja igual el costo del dinero. Suele mover todo el mercado en minutos.", 14 * 60
INFLACION = "Dato de inflación (CPI)", "Dice cuánto subieron los precios. Si sorprende, la bolsa abre con salto.", 510
EMPLEO = "Informe de empleo", "Dice cuántos trabajos se crearon. Sale antes de abrir la bolsa.", 510
FECHAS = {FED: "01-27 03-17 04-28 06-09 07-28 09-15 11-17", INFLACION: "01-13 02-11 03-10 04-13 05-12 06-10 07-14 08-11 09-14 10-14 11-10 12-10",
          EMPLEO: "01-08 02-05 03-05 04-02 05-07 06-04 07-02 08-06 09-03 10-08 11-05 12-03"}
EVENTOS = sorted((f"2027-{d}", h, t, q) for (t, q, h), ds in FECHAS.items() for d in ds.split())


def proximos(ahora=None, n=4):
    """Los siguientes datos, con la hora de Nueva York en minutos y los días que faltan."""
    ahora = ahora or datetime.now(timezone.utc)
    ny = ahora - timedelta(minutes=240 if _verano(ahora.date()) else 300)
    hoy, m = ny.date(), ny.hour * 60 + ny.minute
    return [{"f": f, "hora": h, "titulo": t, "que": q, "faltan": (date.fromisoformat(f) - hoy).days} for f, h, t, q in EVENTOS if f > hoy.isoformat() or f == hoy.isoformat() and h + 30 > m][:n]
