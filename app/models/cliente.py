"""
cliente.py — Clientes de los presupuestos.

EN SIMPLE
    Antes el cliente era un texto escrito en cada presupuesto ("Inmobiliaria
    Maule S.A.") y cada vez se podía escribir distinto. Ahora es un registro:
    al armar un presupuesto se busca el cliente por nombre y se elige; si no
    existe, se crea en ese mismo momento.

    Puede haber dos clientes con el mismo nombre (dos "Constructora Andes" con
    RUT distinto): por eso el buscador muestra todas las coincidencias, con su
    RUT, para elegir la correcta.

TÉCNICO
    Tabla "cliente". El nombre NO es único a propósito; rut es opcional y, si
    se ingresa, sí es único (índice parcial: solo filas con rut).
    Presupuesto.id_cliente apunta aquí; Presupuesto.client_name guarda una
    copia del nombre para el listado, el buscador y el PDF.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List

from sqlalchemy import Index, column, func, text
from sqlmodel import Field, Relationship, SQLModel

from app.core.validaciones import ErrorValidacion, validarTexto

if TYPE_CHECKING:
    from app.models.presupuesto import Presupuesto


# El largo del nombre coincide con Presupuesto.client_name
LARGO_NOMBRE_CLIENTE = 50


def validarNombreCliente(valor: str) -> str:
    """Nombre del cliente: obligatorio, con largo máximo y caracteres permitidos."""
    valor = (valor or "").strip()
    if not valor:
        raise ErrorValidacion("El cliente es obligatorio y no puede estar vacío.")
    if len(valor) > LARGO_NOMBRE_CLIENTE:
        raise ErrorValidacion(
            f"El cliente no puede superar los {LARGO_NOMBRE_CLIENTE} caracteres."
        )
    return validarTexto(valor, "El cliente", puntuacion=True)


def validarRut(valor: str | None) -> str | None:
    """RUT opcional: se guarda sin puntos y en mayúsculas (12.345.678-k -> 12345678-K)."""
    valor = (valor or "").strip().replace(".", "").replace(" ", "").upper()
    if not valor:
        return None
    if len(valor) > 12 or not all(c.isdigit() or c in "-K" for c in valor):
        raise ErrorValidacion("El RUT solo puede tener números, guion y K (ej. 76123456-7).")
    return valor


class Cliente(SQLModel, table=True):
    """Un cliente (tabla "cliente")."""
    __tablename__ = "cliente"

    __table_args__ = (
        Index("ix_cliente_nombre_lower", func.lower(column("name"))),
        # RUT único solo cuando existe (varios clientes pueden no tenerlo)
        Index(
            "uq_cliente_rut",
            "rut",
            unique=True,
            sqlite_where=text("rut IS NOT NULL"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=LARGO_NOMBRE_CLIENTE, nullable=False)
    rut: str | None = Field(default=None, max_length=12)
    email: str | None = Field(default=None, max_length=120)
    telefono: str | None = Field(default=None, max_length=30)
    is_active: bool = Field(default=True, nullable=False)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_at: datetime | None = Field(default=None, nullable=True)

    presupuestos: List["Presupuesto"] = Relationship(back_populates="cliente")
