# app/models/detalle_presupuesto.py
"""
detalle_presupuesto.py — Ítems (líneas) de un presupuesto.

EN SIMPLE
    Si el presupuesto es una boleta, cada DetallePresupuesto es una línea:
    "Radier e=10 cm — 120,5 m2 — $ 18.340 c/u — subtotal $ 2.209.970".
    Une un Presupuesto con un APU (asignación de recursos).

    - Valor del APU (estimated_unit_cost): mientras el presupuesto está "En
      elaboración" se actualiza solo con el costo de la asignación de recursos. Al aprobarlo
      queda CONGELADO (RN-06): si después sube un recurso, el presupuesto
      aprobado no cambia.
    - Valor real (real_subtotal): lo ingresa SEFEL en el Control de
      Seguimiento con lo que realmente costó ese ítem.
    - Saldo = valor del APU (subtotal) - valor real.

TÉCNICO
    Tabla intermedia con datos propios entre presupuesto (N) y apu (N).
      - id_presupuesto -> presupuesto con ON DELETE CASCADE.
      - id_apu -> apu con ON DELETE RESTRICT (un APU usado no se borra).
    cantidad es decimal (REAL) y > 0. Los subtotales los calcula
    calcularSubtotales() en app/core/calculos.py.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.apu import APU
    from app.models.presupuesto import Presupuesto


class DetallePresupuesto(SQLModel, table=True):
    """Una línea del presupuesto: qué APU, cuántas unidades, su valor y lo gastado."""
    __tablename__ = "detalle_presupuesto"

    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_detalle_cantidad_positiva"),
        CheckConstraint(
            "estimated_unit_cost >= 0", name="ck_detalle_costo_estimado_no_negativo"
        ),
        CheckConstraint("subtotal >= 0", name="ck_detalle_subtotal_no_negativo"),
        CheckConstraint(
            "real_subtotal >= 0", name="ck_detalle_subtotal_real_no_negativo"
        ),
        Index("ix_detalle_id_presupuesto", "id_presupuesto"),
        Index("ix_detalle_id_apu", "id_apu"),
    )

    id: int | None = Field(default=None, primary_key=True)

    # --- FKs ---
    id_presupuesto: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("presupuesto.id_presupuesto", ondelete="CASCADE"),
            nullable=False,
        )
    )
    id_apu: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("apu.id", ondelete="RESTRICT"),
            nullable=False,
        )
    )
    # --- Datos de la línea ---
    unit: str = Field(max_length=30, nullable=False)   # copia de APU.unit
    cantidad: float = Field(default=1, nullable=False, gt=0)

    # Valor unitario del APU (costo de la asignación de recursos; congelado al aprobar)
    estimated_unit_cost: int = Field(nullable=False, ge=0)
    subtotal: int = Field(nullable=False, ge=0)             # cantidad * estimated_unit_cost

    # Valor real total del ítem (Control de Seguimiento). 0 = aún sin registrar.
    real_subtotal: int = Field(
        default=0,
        nullable=False,
        ge=0,
        sa_column_kwargs={"server_default": "0"},
    )

    descripcion: str | None = Field(default=None, max_length=500)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: datetime | None = Field(default=None, nullable=True)

    # --- Relaciones ---
    presupuesto: Optional["Presupuesto"] = Relationship(back_populates="detalles")
    apu: Optional["APU"] = Relationship(back_populates="detalles_presupuesto")

    @property
    def saldo(self) -> int:
        """Valor del APU menos lo gastado realmente (negativo = sobrecosto)."""
        return self.subtotal - self.real_subtotal
