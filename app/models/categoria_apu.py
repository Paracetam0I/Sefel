"""
categoria_apu.py — Categorías (partidas) para agrupar los APU.

EN SIMPLE
    El campo "Categoría" del APU se elige de un desplegable. La lista tiene:
      1. Las categorías base de la construcción (CATEGORIAS_BASE), que siempre están.
      2. Las que alguien agregó con la opción "Otro…" (tabla categoria_apu).
      3. Las que ya tengan APU antiguos, aunque no estén en 1 ni 2.
    Agregar una categoría no crea un APU: solo la deja disponible en la lista.

TÉCNICO
    - El APU sigue guardando la categoría como TEXTO (apu.category), no como FK:
      los totales por categoría del presupuesto y los datos antiguos no cambian.
    - Nombre único sin distinguir mayúsculas (índice sobre lower(nombre)), igual
      que los códigos de APU: "Obra gruesa" y "obra gruesa" son la misma.
"""
from datetime import datetime, timezone

from sqlalchemy import Index, column, func
from sqlmodel import Field, Session, SQLModel, select

# Partidas típicas de un presupuesto de obra (mismas que usa el seed de APU)
CATEGORIAS_BASE: tuple[str, ...] = (
    "Obras preliminares",
    "Movimiento de tierra",
    "Obra gruesa",
    "Pavimentos",
    "Terminaciones",
    "Instalaciones",
    "Obras finales",
)

LARGO_MAXIMO = 100   # igual que apu.category


class CategoriaAPU(SQLModel, table=True):
    """Categoría agregada por un usuario con "Otro…" (tabla "categoria_apu")."""
    __tablename__ = "categoria_apu"

    __table_args__ = (
        Index("uq_categoria_apu_nombre_lower", func.lower(column("nombre")), unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    nombre: str = Field(max_length=LARGO_MAXIMO, nullable=False)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


def listarCategorias(session: Session) -> list[str]:
    """Base + agregadas + las que ya usan los APU, sin repetir (sin distinguir mayúsculas).

    Las base van primero, en su orden; el resto, alfabético.
    """
    from app.models.apu import APU   # import local: apu.py no depende de este módulo

    vistas: dict[str, str] = {nombre.casefold(): nombre for nombre in CATEGORIAS_BASE}
    extras: dict[str, str] = {}
    otras = list(session.exec(select(CategoriaAPU.nombre)).all())
    otras += [c for c in session.exec(select(APU.category).distinct()).all() if c]
    for nombre in otras:
        clave = nombre.casefold()
        if clave not in vistas and clave not in extras:
            extras[clave] = nombre
    return list(CATEGORIAS_BASE) + sorted(extras.values(), key=str.casefold)


def buscarCategoria(session: Session, nombre: str) -> str | None:
    """Nombre ya existente que coincide con `nombre` (sin distinguir mayúsculas), o None."""
    clave = nombre.casefold()
    return next((c for c in listarCategorias(session) if c.casefold() == clave), None)
