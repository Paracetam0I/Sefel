"""
detalle_apu.py — Asignación de Materiales y Recursos de un APU: qué recursos lleva y en qué cantidad.

EN SIMPLE
    Un APU ya no tiene un precio escrito a mano: es una ASIGNACIÓN DE RECURSOS. Por ejemplo,
    "Radier e=10 cm (m2)" lleva 0,10 m3 de hormigón, 0,8 h de jornal y 1 m2 de
    polietileno. Cada una de esas líneas es un DetalleAPU.

    Costo de la línea = cantidad x costo unitario del recurso.
    Costo del APU     = suma de sus líneas (app/core/calculos.py).

TÉCNICO
    Tabla intermedia "detalle_apu" entre apu (1..N) y material (1..N).
      - id_apu -> apu.id con ON DELETE CASCADE: si se borra el APU, se borra
        su asignación de recursos.
      - id_material -> material.id con ON DELETE RESTRICT: un recurso que está
        en una asignación de recursos no se puede borrar (se desactiva, RN-07 del informe).
      - (id_apu, id_material) único: un recurso aparece una sola vez por
        asignación de recursos; para usar más se cambia la cantidad.
      - cantidad es decimal (REAL) y > 0: los rendimientos suelen ser 0,35.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey, Integer, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.apu import APU
    from app.models.material import Material


# Límite razonable para una cantidad de asignación de recursos (evita errores de tipeo enormes)
CANTIDAD_MAXIMA = 1_000_000


class DetalleAPU(SQLModel, table=True):
    """Una línea de la asignación de recursos: recurso + cantidad."""
    __tablename__ = "detalle_apu"

    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_detalle_apu_cantidad_positiva"),
        UniqueConstraint("id_apu", "id_material", name="uq_detalle_apu_material"),
    )

    id: int | None = Field(default=None, primary_key=True)

    id_apu: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("apu.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    id_material: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("material.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )

    # Rendimiento: cuánto del recurso lleva una unidad del APU
    cantidad: float = Field(gt=0, nullable=False)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_at: datetime | None = Field(default=None, nullable=True)

    apu: Optional["APU"] = Relationship(back_populates="detalles")
    material: Optional["Material"] = Relationship(back_populates="detalles_apu")
