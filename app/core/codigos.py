"""Códigos correlativos que asigna el sistema.

EN SIMPLE
    Nadie escribe a mano el código de un recurso ni de un presupuesto: el
    sistema toma el último y le suma uno.
      - Recursos de la Base de Datos: correlativo por categoría
        MAT-0001, MAT-0002 ... RH-0001 ... MAQ-0001 ... PROV-0001
      - APU (si al crearlo se deja el código vacío): APU-0001, APU-0002 ...
      - Presupuestos: correlativo por año: PRE-2026-001, PRE-2026-002 ...

TÉCNICO
    siguienteCodigo() busca los códigos con el prefijo, extrae la parte
    numérica y devuelve max + 1 (los códigos que no siguen el formato, p. ej.
    los de datos antiguos, se ignoran).
    Si dos personas guardan a la vez, ambas podrían calcular el mismo número:
    el índice único de la tabla rechaza al segundo (IntegrityError) y el
    router reintenta con conGuardadoReintentando().
"""
import re
from datetime import date
from typing import Callable

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models.apu import APU
from app.models.material import PREFIJOS_CATEGORIA, CategoriaRecurso, Material
from app.models.presupuesto import Presupuesto

DIGITOS_MATERIAL = 4
DIGITOS_APU = 4
DIGITOS_PRESUPUESTO = 3
PREFIJO_APU = "APU"
PREFIJO_PRESUPUESTO = "PRE"
REINTENTOS = 5


def _siguiente(codigos: list[str], prefijo: str, digitos: int) -> str:
    """De ['MAT-0001', 'MAT-0007', 'X'] y 'MAT' -> 'MAT-0008'."""
    patron = re.compile(rf"^{re.escape(prefijo)}-(\d+)$", re.IGNORECASE)
    numeros = [int(m.group(1)) for c in codigos if (m := patron.match(c or ""))]
    return f"{prefijo}-{(max(numeros, default=0) + 1):0{digitos}d}"


def _codigosConPrefijo(session: Session, modelo, prefijo: str) -> list[str]:
    """Todos los códigos guardados que empiezan con «PREFIJO-» (p. ej. MAT-...).

    _siguiente() los recorre para encontrar el número más alto y sumarle 1.
    """
    return list(session.exec(
        select(modelo.code).where(modelo.code.startswith(f"{prefijo}-"))
    ).all())


def siguienteCodigoMaterial(session: Session, categoria: CategoriaRecurso | str) -> str:
    """Próximo código de recurso según su categoría (MAT-0005, RH-0003, MAQ-0002...).

    En simple: cada categoría lleva su propio contador.
    """
    prefijo = PREFIJOS_CATEGORIA[getattr(categoria, "value", categoria)]
    return _siguiente(_codigosConPrefijo(session, Material, prefijo), prefijo, DIGITOS_MATERIAL)


def siguienteCodigoApu(session: Session) -> str:
    """Próximo código de APU automático (se usa si el usuario no escribe uno)."""
    return _siguiente(_codigosConPrefijo(session, APU, PREFIJO_APU), PREFIJO_APU, DIGITOS_APU)


def siguienteCodigoPresupuesto(session: Session, hoy: date | None = None) -> str:
    """Próximo código de presupuesto del año: PRE-2026-001, PRE-2026-002...

    El contador vuelve a 001 cada año porque el año es parte del prefijo.
    `hoy` se puede pasar en los tests para simular otra fecha.
    """
    prefijo = f"{PREFIJO_PRESUPUESTO}-{(hoy or date.today()).year}"
    return _siguiente(
        _codigosConPrefijo(session, Presupuesto, prefijo), prefijo, DIGITOS_PRESUPUESTO,
    )


def conGuardadoReintentando(
    session: Session,
    registro,
    asignarCodigo: Callable[[], str],
    *,
    reintentos: int = REINTENTOS,
) -> bool:
    """Asigna el código y hace commit; si choca con otro guardado simultáneo, reintenta.

    Devuelve True si se guardó. Un IntegrityError que no se resuelve al
    reintentar (p. ej. un nombre duplicado) devuelve False y deja la sesión
    limpia (rollback).
    """
    for _ in range(reintentos):
        registro.code = asignarCodigo()
        session.add(registro)
        try:
            session.commit()
            return True
        except IntegrityError:
            session.rollback()
    return False
