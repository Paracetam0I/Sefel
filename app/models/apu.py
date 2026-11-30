"""
apu.py — APU: Análisis de Precio Unitario, ahora como RECETA de recursos.

EN SIMPLE
    Un APU es una "partida" reutilizable, por ejemplo "Radier e=10 cm, m2".
    Ya no tiene un precio escrito a mano: su costo sale de su receta
    (DetalleAPU), que dice qué recursos de la Base de Datos lleva y cuánto de
    cada uno. Si sube el precio del cemento, sube el costo de todos los APU
    que lo usan.

    Reglas:
      - El código y el nombre NO se cambian después de crear el APU.
      - Si al crear se deja el código vacío, el sistema asigna el siguiente
        correlativo (APU-0001, APU-0002...).
      - No se borra: se desactiva (presupuestos antiguos lo referencian).

TÉCNICO
    - APUValidacion: formulario de creación (código opcional, nombre, unidad,
      categoría, descripción).
    - APUEdicionValidacion: formulario de edición (sin código ni nombre).
    - APU (table=True): tabla "apu". Código único sin distinguir mayúsculas
      (índice sobre lower(code)). Relación 1..N con DetalleAPU con cascade
      "all, delete-orphan" + passive_deletes (la BD también tiene ON DELETE
      CASCADE).
    - El costo unitario se calcula en app/core/calculos.py (costoApu,
      costosApus); no es columna.
"""
from typing import TYPE_CHECKING, List
from datetime import datetime, timezone

from sqlalchemy import Index, column, func
from sqlmodel import Field, SQLModel, Relationship
from pydantic import field_validator

from app.core.validaciones import validarCodigo, validarTexto

if TYPE_CHECKING:
    from app.models.detalle_apu import DetalleAPU
    from app.models.detalle_presupuesto import DetallePresupuesto


def _validarUnidad(valor: str) -> str:
    valor = (valor or "").strip()
    if not valor:
        raise ValueError("La unidad es obligatoria.")
    return valor


def _validarCategoria(valor: str | None) -> str | None:
    if valor is None or not valor.strip():
        return None
    return validarTexto(valor, "La categoría")


def _limpiarDescripcion(valor: str | None) -> str | None:
    # Texto vacío o solo espacios -> None (se guarda NULL, no "")
    return valor.strip() or None if valor is not None else None


class APUValidacion(SQLModel):
    """Valida y limpia el formulario de CREACIÓN de un APU.

    code puede venir vacío: el router asigna el siguiente correlativo.
    """
    code: str | None = Field(default=None, max_length=50)
    name: str = Field(max_length=150)
    unit: str = Field(max_length=30)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = None

    @field_validator("code")
    @classmethod
    def validar_codigo(cls, valor: str | None) -> str | None:
        valor = (valor or "").strip()
        if not valor:
            return None                 # se autoasigna
        return validarCodigo(valor)     # siempre en mayúsculas

    @field_validator("name")
    @classmethod
    def validar_nombre(cls, valor: str) -> str:
        valor = valor.strip()
        if not valor:
            raise ValueError("El nombre es obligatorio.")
        return validarTexto(valor, "El nombre")

    @field_validator("unit")
    @classmethod
    def validar_unidad(cls, valor: str) -> str:
        return _validarUnidad(valor)

    @field_validator("category")
    @classmethod
    def validar_categoria(cls, valor: str | None) -> str | None:
        return _validarCategoria(valor)

    @field_validator("description")
    @classmethod
    def limpiar_opcionales(cls, valor: str | None) -> str | None:
        return _limpiarDescripcion(valor)


class APUEdicionValidacion(SQLModel):
    """Formulario de EDICIÓN: código y nombre no se pueden cambiar."""
    unit: str = Field(max_length=30)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = None

    @field_validator("unit")
    @classmethod
    def validar_unidad(cls, valor: str) -> str:
        return _validarUnidad(valor)

    @field_validator("category")
    @classmethod
    def validar_categoria(cls, valor: str | None) -> str | None:
        return _validarCategoria(valor)

    @field_validator("description")
    @classmethod
    def limpiar_opcionales(cls, valor: str | None) -> str | None:
        return _limpiarDescripcion(valor)


class APU(SQLModel, table=True):
    """Fila del catálogo de APU (tabla "apu")."""
    __tablename__ = "apu"

    __table_args__ = (
        # "OG-01" y "og-01" cuentan como el mismo código
        Index(
            "uq_apu_code_lower",
            func.lower(column("code")),
            unique=True,
        ),
    )

    id: int | None = Field(default=None, primary_key=True)

    code: str = Field(max_length=50, nullable=False)
    name: str = Field(max_length=150, nullable=False)
    description: str | None = Field(default=None)
    unit: str = Field(max_length=30, nullable=False)
    # Agrupación libre de partidas (Obra gruesa, Terminaciones...). Se usa
    # para los totales por categoría del presupuesto.
    category: str | None = Field(default=None, max_length=100)

    # Borrado lógico: False = oculto del catálogo, pero sigue en la BD
    is_active: bool = Field(default=True, nullable=False)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: datetime | None = Field(default=None, nullable=True)

    # Receta: recursos que lleva y su cantidad
    detalles: List["DetalleAPU"] = Relationship(
        back_populates="apu",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "passive_deletes": True,
        },
    )

    # Relación 1..N: en qué líneas de presupuestos se usa este APU
    detalles_presupuesto: List["DetallePresupuesto"] = Relationship(
        back_populates="apu",
    )
