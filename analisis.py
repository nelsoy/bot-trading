"""Lo que Claude sacó de cada enlace. Se publica con cada versión y sale en la página Actualizaciones online.

Para añadir uno: url (tal como la mandó el usuario), titulo, veredicto (anadido, prueba, idea o no), que, bueno, malo y hecho; prueba: clave de una prueba de Pruebas, si la hay.
El repositorio es público: aquí no van datos personales ni claves."""

ANALISIS = [
    {"url": "https://www.instagram.com/reels/DgWXXYPxyXV/", "fecha": "2027-01-02", "titulo": "Tres preguntas antes de operar: perfil de volumen", "veredicto": "idea",
     "que": "Método para el Nasdaq: primero hacia dónde va el mercado, luego en qué zonas operar y al final cuándo entrar. Las zonas salen de los precios donde más se negoció el día anterior.",
     "bueno": "El bot no tiene zonas por volumen y se pueden calcular gratis con los precios que ya descarga. También sirve su regla de no operar si el precio no llega a la zona.",
     "malo": "La entrada depende de ver órdenes grandes y posiciones de opciones en vivo, datos que normalmente se pagan. Enseña un solo día de ejemplo, y eso no demuestra que gane.",
     "hecho": "Nada todavía. Lo que se puede probar es la parte gratis: las zonas de volumen del día anterior en QQQ."},
    {"url": "https://www.instagram.com/reels/DhqgghOSDpD/", "fecha": "2027-01-02", "titulo": "Estrategia para el oro: rango de las 9:30, order block y CHoCH", "veredicto": "prueba", "prueba": "oro",
     "que": "Marca la primera vela de 15 minutos tras abrir la bolsa. Si otra cierra fuera, espera que el precio vuelva a la última vela contraria y cambie de rumbo. Entra con meta del doble del riesgo.",
     "bueno": "Tiene reglas claras de entrada, stop y meta, así que se puede medir. El bot no tenía esta combinación ni ninguna regla de un día para el oro.",
     "malo": "Promete 500 dólares al día sin enseñar resultados: el propio video dice que la operación es ilustrativa, y termina invitando a sus grupos.",
     "hecho": "Se añadió como prueba con siete años de precios, en Pruebas, Bolsa. El bot no compra con ella."},
    {"url": "https://github.com/asavinov/intelligent-trading-bot", "fecha": "2027-01-02", "titulo": "intelligent-trading-bot", "veredicto": "anadido",
     "que": "Programa libre que entrena modelos con precios viejos para predecir los siguientes.",
     "bueno": "Se examina muchas veces: aprende con el pasado, se prueba con lo que sigue y vuelve a empezar.",
     "malo": "Es difícil de instalar y su página principal no muestra ganancias comprobadas.",
     "hecho": "Se tomó su forma de probar: es el Examen repetido de la página Pruebas."},
    {"url": "https://tbot.augustwheel.com/research", "fecha": "2027-01-02", "titulo": "tbot, laboratorio de estrategias", "veredicto": "anadido",
     "que": "Página que publica las pruebas de un bot de cripto, también las que salen mal.",
     "bueno": "Explica por qué 5 operaciones no demuestran nada, aunque acierte el 60 %.",
     "malo": "Su regla de tres días al alza con más volumen perdió dinero y no demostró ventaja.",
     "hecho": "Se añadió a Inicio el contador de cuántas operaciones faltan para saber si cada cuenta funciona."},
    {"url": "https://www.instagram.com/reels/DhpdryIP8JN/", "fecha": "2027-01-01", "titulo": "Terminal Zero, datos de mercado gratis", "veredicto": "idea",
     "que": "Panel gratis con precios, noticias y calendario económico de muchos países.",
     "bueno": "El calendario económico avisaría antes de una decisión de la Fed o del dato de inflación.",
     "malo": "Sus precios de acciones no son oficiales y no trae opciones de empresas.",
     "hecho": "Nada todavía. Lo más útil para el bot sería el calendario económico."},
]
