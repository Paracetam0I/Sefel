"""Reglas de validación compartidas entre backend y frontend.

EN SIMPLE
    Es el "reglamento" de qué se puede escribir en los formularios: qué
    caracteres valen en un texto, que los códigos van en MAYÚSCULAS y entre
    qué fechas puede estar un presupuesto. Se revisa dos veces: en el
    navegador (para avisar rápido) y en el servidor (la que de verdad cuenta).

TÉCNICO
Fuente única: los modelos de validación (APUValidacion, PresupuestoValidacion)
llaman a estas funciones en creación y edición, y las plantillas usan
REGLAS_HTML (registrada como global de Jinja) para los atributos pattern/min/max
de los formularios, así ambas capas no divergen.

Texto permitido: letras (con tildes, ñ y de cualquier alfabeto), números,
espacios, guion (-) y guion bajo (_). Cliente y nombre del presupuesto aceptan
además punto y coma, para razones sociales como "Constructora Andes Ltda." o
"Inmobiliaria Maule S.A.".
"""
import re
import unicodedata
from datetime import date, datetime

# Backend (re de Python): \w = letras y números Unicode + "_"
PATRON_TEXTO = re.compile(r"^[\w \-]+$")
PATRON_TEXTO_PUNTUACION = re.compile(r"^[\w \-.,]+$")

# Frontend (atributo pattern de HTML: regex de JavaScript con flag "v")
PATRON_HTML_TEXTO = r"[\p{L}\p{N}_ \-]+"
PATRON_HTML_TEXTO_PUNTUACION = r"[\p{L}\p{N}_ \-.,]+"

AYUDA_TEXTO = "Solo letras, números, espacios, guion (-) y guion bajo (_)."
AYUDA_TEXTO_PUNTUACION = (
    "Solo letras, números, espacios, guion (-), guion bajo (_), punto y coma."
)

# Periodo de los presupuestos: solo el año en curso o el siguiente.
# Se calcula al momento (no es una constante) para que el 1 de enero el rango
# avance solo, sin publicar una versión nueva.
ANIOS_PERMITIDOS = 2   # año actual + el siguiente


def _hoy() -> date:
    """Fecha de hoy. Función aparte para poder fijarla en las pruebas (monkeypatch)."""
    return date.today()


def fechaMinima(hoy: date | None = None) -> date:
    """01/01 del año en curso."""
    return date((hoy or _hoy()).year, 1, 1)


def fechaMaxima(hoy: date | None = None) -> date:
    """31/12 del año siguiente."""
    return date((hoy or _hoy()).year + ANIOS_PERMITIDOS - 1, 12, 31)


class ErrorValidacion(ValueError):
    """Regla incumplida; su mensaje ya está listo para mostrarse al usuario."""


def normalizarTexto(valor: str) -> str:
    """Quita espacios externos y une tildes escritas como dos caracteres (NFC).

    Ej.: "é" puede llegar como "e" + "´" (2 caracteres); NFC lo deja en 1, así
    "café" escrito de dos formas distintas se guarda y compara igual.
    """
    return unicodedata.normalize("NFC", valor).strip()


def validarTexto(valor: str, etiqueta: str, *, puntuacion: bool = False) -> str:
    """Devuelve el texto normalizado o lanza ErrorValidacion.

    `etiqueta` es el nombre del campo con artículo, p. ej. "El código".
    No valida vacíos: eso lo decide cada campo (obligatorio u opcional).
    """
    valor = normalizarTexto(valor)
    patron = PATRON_TEXTO_PUNTUACION if puntuacion else PATRON_TEXTO
    if valor and not patron.match(valor):
        ayuda = AYUDA_TEXTO_PUNTUACION if puntuacion else AYUDA_TEXTO
        raise ErrorValidacion(f"{etiqueta} tiene caracteres no permitidos. {ayuda}")
    return valor


def validarCodigo(valor: str) -> str:
    """Códigos de APU y presupuestos: mismas reglas de texto y siempre en MAYÚSCULAS.

    Se guarda en mayúsculas sin importar cómo se escriba ("pre-01" -> "PRE-01").
    """
    return validarTexto(valor, "El código").upper()


def _comoFecha(valor: date | datetime) -> date:
    """datetime -> date (descarta la hora) para comparar solo días."""
    return valor.date() if isinstance(valor, datetime) else valor


def _fueraDeRango(valor: date | datetime, previa: date | datetime | None) -> bool:
    """True si la fecha no está en el año actual ni en el siguiente.

    `previa` es la fecha ya guardada (al editar): si no se cambió, se acepta
    aunque sea de un año que ya pasó. Así un presupuesto de 2026 se puede seguir
    editando en 2027 sin obligar a cambiar sus fechas.
    """
    if previa is not None and _comoFecha(valor) == _comoFecha(previa):
        return False
    return not (fechaMinima() <= _comoFecha(valor) <= fechaMaxima())


def textoFecha(valor: date) -> str:
    """date -> "dd/mm/aaaa", el formato que ve el usuario en toda la app."""
    return valor.strftime("%d/%m/%Y")


_PATRON_FECHA_TEXTO = re.compile(r"^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s*$")


def fechaIso(valor: str | None) -> str:
    """"dd/mm/aaaa" (lo que escribe el usuario) -> "aaaa-mm-dd" (lo que valida pydantic).

    Solo reordena: si el texto no tiene ese formato se devuelve tal cual (un
    "aaaa-mm-dd" sigue funcionando y una fecha imposible la rechaza la validación).
    """
    coincide = _PATRON_FECHA_TEXTO.match(valor or "")
    if not coincide:
        return valor or ""
    dia, mes, anio = coincide.groups()
    return f"{anio}-{int(mes):02d}-{int(dia):02d}"


def textoDesdeIso(valor: str | None) -> str:
    """"aaaa-mm-dd" -> "dd/mm/aaaa" para mostrarla en el formulario; otro texto, tal cual."""
    coincide = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", valor or "")
    if not coincide:
        return valor or ""
    anio, mes, dia = coincide.groups()
    return f"{dia}/{mes}/{anio}"


def mensajeRangoFechas(etiqueta: str = "La fecha") -> str:
    """Mensaje único del rango permitido, igual en el servidor y en el navegador.

    Ej.: "La fecha de inicio debe estar entre el 01/01/2026 y el 31/12/2027."
    """
    return f"{etiqueta} debe estar {textoRangoFechas()}."


def textoRangoFechas() -> str:
    """"entre el 01/01/2026 y el 31/12/2027" (año actual o siguiente)."""
    return f"entre el {textoFecha(fechaMinima())} y el {textoFecha(fechaMaxima())}"


def _mensajeRango(etiqueta: str) -> str:
    """Atajo: mensaje «la fecha debe estar entre ... y ...» para el campo indicado."""
    return mensajeRangoFechas(etiqueta)


def validarFechaInicio(
    inicio: date | datetime | None, previa: date | datetime | None = None
) -> date | datetime:
    """Obligatoria y dentro del año actual o el siguiente."""
    if inicio is None:
        raise ErrorValidacion("La fecha de inicio es obligatoria.")
    if _fueraDeRango(inicio, previa):
        raise ErrorValidacion(_mensajeRango("La fecha de inicio"))
    return inicio


def validarFechaTermino(
    termino: date | datetime | None,
    inicio: date | datetime | None,
    previa: date | datetime | None = None,
) -> date | datetime:
    """Obligatoria, dentro del año actual o el siguiente y no antes del inicio."""
    if termino is None:
        raise ErrorValidacion("La fecha de término es obligatoria.")
    if _fueraDeRango(termino, previa):
        raise ErrorValidacion(_mensajeRango("La fecha de término"))
    if inicio is not None and _comoFecha(termino) < _comoFecha(inicio):
        raise ErrorValidacion(
            "La fecha de término no puede ser anterior a la fecha de inicio."
        )
    return termino


def convertirCantidad(valor: str | float | int | None, maximo: float = 1_000_000) -> float | None:
    """Texto del formulario -> cantidad decimal > 0, o None si no es válida.

    Acepta coma o punto decimal ("0,35" o "0.35") y hasta 4 decimales
    (los rendimientos de los APU suelen llevar 2 a 4).
    Ej.: "12,5" -> 12.5 · "0" -> None · "abc" -> None.
    """
    if valor is None:
        return None
    texto = str(valor).strip().replace(" ", "")
    # "1.234,5" (miles con punto y coma decimal) -> "1234.5"
    if "," in texto and "." in texto:
        texto = texto.replace(".", "")
    texto = texto.replace(",", ".")
    try:
        numero = float(texto)
    except ValueError:
        return None
    if not (0 < numero <= maximo) or numero != numero:   # numero != numero: NaN
        return None
    numero = round(numero, 4)
    return numero if numero > 0 else None   # 0,00001 redondea a 0


def convertirMonto(valor: str | int | None) -> int | None:
    """Texto del formulario -> monto entero en CLP >= 0, o None si no es válido.

    Acepta separador de miles con punto ("1.250.000") y el signo $.
    """
    if valor is None:
        return None
    texto = str(valor).strip().replace("$", "").replace(" ", "").replace(".", "")
    if not texto:
        return None
    try:
        numero = int(texto)
    except ValueError:
        return None
    return numero if numero >= 0 else None


def mensajeDe(error: dict) -> str | None:
    """Mensaje de una ErrorValidacion dentro de un error de pydantic (o None).

    Técnico: cuando un validador de pydantic lanza ErrorValidacion, pydantic
    lo envuelve en un ValidationError; el original queda en error["ctx"]["error"].
    Esto lo recupera para mostrar nuestro mensaje en español y no el de pydantic.
    """
    causa = (error.get("ctx") or {}).get("error")
    return str(causa) if isinstance(causa, ErrorValidacion) else None


class _ReglasHtml(dict):
    """Para las plantillas: {{ REGLAS_HTML.texto.patron }}, {{ REGLAS_HTML.fecha_min }} ...

    Es un dict, pero fecha_min y fecha_max se calculan en cada lectura (el
    rango de años avanza solo al cambiar de año).
    """

    def __getitem__(self, clave):
        """Permite usar REGLAS_HTML['fecha_min'] en las plantillas.

        Las fechas se calculan al leerlas (no al importar), así el rango se mueve con el año en curso.
        """
        if clave == "fecha_min":
            return fechaMinima().isoformat()        # "2026-01-01" (atributo min)
        if clave == "fecha_max":
            return fechaMaxima().isoformat()        # "2027-12-31" (atributo max)
        if clave == "fecha_min_texto":
            return textoFecha(fechaMinima())        # "01/01/2026" (lo que se lee)
        if clave == "fecha_max_texto":
            return textoFecha(fechaMaxima())        # "31/12/2027"
        if clave == "fecha_inicio_mensaje":
            return mensajeRangoFechas("La fecha de inicio")
        if clave == "fecha_termino_mensaje":
            return mensajeRangoFechas("La fecha de término")
        return super().__getitem__(clave)

    def get(self, clave, defecto=None):
        """Como dict.get(): devuelve `defecto` si la clave no existe."""
        try:
            return self[clave]
        except KeyError:
            return defecto


REGLAS_HTML = _ReglasHtml({
    "texto": {"patron": PATRON_HTML_TEXTO, "ayuda": AYUDA_TEXTO},
    "texto_puntuacion": {
        "patron": PATRON_HTML_TEXTO_PUNTUACION,
        "ayuda": AYUDA_TEXTO_PUNTUACION,
    },
    # Se calculan al leer (ver __getitem__): el rango avanza solo al cambiar de año
    "fecha_min": None,
    "fecha_max": None,
    "fecha_min_texto": None,
    "fecha_max_texto": None,
    "fecha_inicio_mensaje": None,
    "fecha_termino_mensaje": None,
})
