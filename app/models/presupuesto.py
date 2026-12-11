# app/models/presupuesto.py
"""
presupuesto.py — Presupuestos (cotizaciones) y su validación.

EN SIMPLE
    Un presupuesto es una cotización para un cliente: código (lo asigna el
    sistema), cliente, fechas, estado, sus ítems (APU con cantidad) y los
    porcentajes de gastos generales, utilidad e IVA. Los totales se guardan ya
    calculados para mostrarlos rápido.

    Estados (ciclo de vida):
      En elaboración (DRAFT) -> Aprobado -> En ejecución -> Terminado
      - En elaboración: se agregan/quitan ítems y los precios siguen a las
        asignaciones de recursos (si sube un recurso, sube el presupuesto).
      - Al aprobarlo, los precios quedan CONGELADOS (RN-06 del informe) y se
        habilita el Control de Seguimiento (valor real y saldo por ítem).

    El código y el nombre no se cambian después de crear el presupuesto.

TÉCNICO
    - StatusPresupuestos: enum guardado como texto (VARCHAR + CHECK).
    - TRANSICIONES: a qué estado se puede pasar desde cada estado.
    - Presupuesto (table=True): tabla "presupuesto". Relación 1..N con
      DetallePresupuesto (cascade "all, delete-orphan" + ON DELETE CASCADE en
      la BD), N..1 con User y N..1 con Cliente.
    - PresupuestoValidacion / PresupuestoEdicionValidacion: formularios de
      crear y editar. Las fechas ya guardadas se pasan como contexto
      (`previas`) para no exigir el rango de años a una fecha que no cambió.
    - PorcentajesValidacion: formulario de porcentajes.
    Los campos monto_* y total_* los recalcula app/core/calculos.py.
"""
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from pydantic import BaseModel, Field as CampoValidacion, NaiveDatetime, ValidationInfo, field_validator
from sqlalchemy import CheckConstraint, Column, Enum as SQLAlchemyEnum, Index, column, func
from sqlmodel import Field, Relationship, SQLModel

from app.core.validaciones import (
    validarFechaInicio,
    validarFechaTermino,
    validarTexto,
)

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.detalle_presupuesto import DetallePresupuesto
    from app.models.user import User


class StatusPresupuestos(str, Enum):
    """Estado del presupuesto. Hereda de str para guardarse/compararse como texto."""
    DRAFT = "DRAFT"              # en elaboración (valor por defecto)
    APPROVED = "APPROVED"        # aprobado: precios congelados
    IN_PROGRESS = "IN_PROGRESS"  # en ejecución
    FINISHED = "FINISHED"        # terminado


ETIQUETAS_ESTADO = {
    StatusPresupuestos.DRAFT.value: "En elaboración",
    StatusPresupuestos.APPROVED.value: "Aprobado",
    StatusPresupuestos.IN_PROGRESS.value: "En ejecución",
    StatusPresupuestos.FINISHED.value: "Terminado",
}

# Estados con Control de Seguimiento (valor real y saldo)
ESTADOS_SEGUIMIENTO = (
    StatusPresupuestos.APPROVED,
    StatusPresupuestos.IN_PROGRESS,
    StatusPresupuestos.FINISHED,
)

# Desde cada estado, a cuáles se puede pasar. Volver a "En elaboración" solo
# se permite desde "Aprobado" (antes de empezar la obra) y vuelve a tomar los
# precios vigentes de las asignaciones de recursos.
TRANSICIONES = {
    StatusPresupuestos.DRAFT: (StatusPresupuestos.APPROVED,),
    StatusPresupuestos.APPROVED: (StatusPresupuestos.IN_PROGRESS, StatusPresupuestos.DRAFT),
    StatusPresupuestos.IN_PROGRESS: (StatusPresupuestos.FINISHED,),
    StatusPresupuestos.FINISHED: (StatusPresupuestos.IN_PROGRESS,),
}


def etiquetaEstado(estado) -> str:
    """StatusPresupuestos (o su texto) -> 'Aprobado', 'En ejecución', ..."""
    clave = getattr(estado, "value", estado)
    return ETIQUETAS_ESTADO.get(clave, str(clave))


# Rango válido de los porcentajes (GG, IVA, utilidad)
PCT_MINIMO = 0
PCT_MAXIMO = 100


class Presupuesto(SQLModel, table=True):
    """Cabecera del presupuesto: datos generales, porcentajes y totales."""
    __tablename__ = "presupuesto"

    __table_args__ = (
        # El código (PRE-2026-001) es único sin distinguir mayúsculas
        Index("uq_presupuesto_code_lower", func.lower(column("code")), unique=True),
        CheckConstraint(
            "pct_gastos_generales >= 0 AND pct_gastos_generales <= 100",
            name="ck_presupuesto_pct_gastos_generales_rango",
        ),
        CheckConstraint(
            "pct_iva >= 0 AND pct_iva <= 100",
            name="ck_presupuesto_pct_iva_rango",
        ),
        CheckConstraint(
            "pct_utilidad >= 0 AND pct_utilidad <= 100",
            name="ck_presupuesto_pct_utilidad_rango",
        ),
        CheckConstraint("costo_neto >= 0", name="ck_presupuesto_costo_neto_no_negativo"),
        CheckConstraint("total_cotizado >= 0", name="ck_presupuesto_total_cotizado_no_negativo"),
        CheckConstraint("total_real >= 0", name="ck_presupuesto_total_real_no_negativo"),
    )

    # PK
    id_presupuesto: Optional[int] = Field(default=None, primary_key=True)

    # FK (Clave Foránea): Apunta a la tabla 'user' y a su columna 'id'
    id_usuario: int = Field(foreign_key="user.id", nullable=False, index=True)

    # Cliente del presupuesto. Nullable solo por compatibilidad con datos
    # antiguos: la app siempre lo asigna (ver routers/presupuestos.py).
    id_cliente: int | None = Field(
        default=None, foreign_key="cliente.id", nullable=True, index=True,
    )

    # Correlativo PRE-<año>-<NNN>, asignado por app/core/codigos.py
    code: str = Field(max_length=50, nullable=False)
    # Copia del nombre del cliente (listado, buscador y PDF)
    client_name: str = Field(max_length=50, nullable=False)

    status: StatusPresupuestos = Field(
        default=StatusPresupuestos.DRAFT,
        sa_column=Column(
            SQLAlchemyEnum(
                StatusPresupuestos,
                name="status_presupuestos",
                native_enum=False,
                create_constraint=True,
                values_callable=lambda enum_class: [
                    estado.value for estado in enum_class
                ],
            ),
            nullable=False,
            server_default=StatusPresupuestos.DRAFT.value,
        ))

    # Ingreso estimado que se espera obtener del proyecto (CLP). Ya NO se pide al
    # crear (0 = sin dato); se puede completar después al editar. El costo
    # estimado del proyecto es total_cotizado (suma de los APU).
    estimate_income: int = Field(default=0, nullable=False)

    start_date: NaiveDatetime = Field(default=None)
    end_date: NaiveDatetime = Field(default=None)

    description: str = Field(max_length=500, nullable=False)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: datetime = Field(default=None, nullable=True)

    # Precio neto fijo acordado con el cliente (opcional). Si es > 0
    # reemplaza al neto calculado; el IVA se aplica sobre este valor.
    # (Los antiguos "costo directo" e "indirecto" manuales se eliminaron:
    # el costo directo es la suma de los APU y el indirecto, los GG.)
    costo_neto: int = Field(default=0, nullable=False, ge=0, sa_column_kwargs={"server_default": "0"})

    # --- Porcentajes de gastos (0–100) ---
    pct_gastos_generales: float = Field(
        default=0, nullable=False, ge=PCT_MINIMO, le=PCT_MAXIMO,
        sa_column_kwargs={"server_default": "0"},
    )
    pct_iva: float = Field(
        default=0, nullable=False, ge=PCT_MINIMO, le=PCT_MAXIMO,
        sa_column_kwargs={"server_default": "0"},
    )
    pct_utilidad: float = Field(
        default=0, nullable=False, ge=PCT_MINIMO, le=PCT_MAXIMO,
        sa_column_kwargs={"server_default": "0"},
    )

    # --- Totales calculados (se recalculan con app.core.calculos) ---
    # total_cotizado = costo directo = suma de (cantidad x valor del APU)
    # total_real     = suma de los valores reales del seguimiento
    total_cotizado: int = Field(default=0, nullable=False, ge=0, sa_column_kwargs={"server_default": "0"})
    total_real: int = Field(default=0, nullable=False, ge=0, sa_column_kwargs={"server_default": "0"})
    monto_gastos_generales: int = Field(default=0, nullable=False, sa_column_kwargs={"server_default": "0"})
    monto_iva: int = Field(default=0, nullable=False, sa_column_kwargs={"server_default": "0"})
    monto_utilidad: int = Field(default=0, nullable=False, sa_column_kwargs={"server_default": "0"})
    monto_costo_neto: int = Field(default=0, nullable=False, sa_column_kwargs={"server_default": "0"})
    # Total de la cotización = neto + IVA
    monto_total: int = Field(default=0, nullable=False, sa_column_kwargs={"server_default": "0"})

    ruta_reporte: str | None = Field(default=None, max_length=75)

    detalles: List["DetallePresupuesto"] = Relationship(
        back_populates="presupuesto",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    usuario: Optional["User"] = Relationship(back_populates="presupuestos")
    cliente: Optional["Cliente"] = Relationship(back_populates="presupuestos")

    # @property: se lee como atributo (presupuesto.neto) pero se calcula al
    # vuelo; no es columna de la BD. Lo usan las plantillas y el PDF.
    @property
    def base_calculo(self) -> int:
        """Costo directo: base sobre la que se aplican los porcentajes."""
        return self.total_cotizado

    @property
    def costo_indirecto(self) -> int:
        """Costos indirectos calculados (gastos generales)."""
        return self.monto_gastos_generales

    @property
    def saldo(self) -> int:
        """Seguimiento: valor de los APU menos lo gastado realmente."""
        return self.total_cotizado - self.total_real

    @property
    def etiqueta_estado(self) -> str:
        """Estado legible: DRAFT -> «En elaboración», APPROVED -> «Aprobado»..."""
        return etiquetaEstado(self.status)

    @property
    def es_editable(self) -> bool:
        """Ítems y cantidades solo se cambian mientras está en elaboración."""
        return self.status == StatusPresupuestos.DRAFT

    @property
    def tiene_seguimiento(self) -> bool:
        """True si aparece en Seguimiento: Aprobado, En ejecución o Terminado.

        En elaboración no: sus precios aún cambian, no hay estimado fijo contra el cual comparar.
        """
        return self.status in ESTADOS_SEGUIMIENTO

    @property
    def transiciones(self) -> tuple:
        """Estados a los que se puede pasar desde el actual (ver TRANSICIONES)."""
        return TRANSICIONES.get(self.status, ())

    @property
    def neto(self) -> int:
        """Neto sobre el que se calcula el IVA: el fijo si se ingresó."""
        return self.costo_neto if self.costo_neto else self.monto_costo_neto

    @property
    def monto_final(self) -> int:
        """Monto final del presupuesto (total con IVA)."""
        return self.monto_total


def _previa(info: ValidationInfo, campo: str):
    """Fecha ya guardada (al editar), recibida en el contexto de validación."""
    return ((info.context or {}).get("previas") or {}).get(campo)


class _FechasValidacion(BaseModel):
    """Fechas de inicio y término: obligatorias y del año actual o el siguiente."""
    # validate_default: también fallan cuando no se envían
    start_date: datetime | None = CampoValidacion(default=None, validate_default=True)
    end_date: datetime | None = CampoValidacion(default=None, validate_default=True)

    @field_validator("start_date")
    @classmethod
    def _inicio(cls, v: datetime | None, info: ValidationInfo) -> datetime:
        """Fecha de inicio opcional; si viene, debe estar en el rango permitido."""
        return validarFechaInicio(v, _previa(info, "start_date"))

    @field_validator("end_date")
    @classmethod
    def _termino(cls, v: datetime | None, info: ValidationInfo) -> datetime:
        """Fecha de término opcional; si viene, no puede ser anterior a la de inicio."""
        # info.data tiene los campos ya validados (start_date va antes)
        return validarFechaTermino(
            v, info.data.get("start_date"), _previa(info, "end_date"),
        )


class PresupuestoValidacion(_FechasValidacion):
    """Creación. En pantalla, `description` se llama "Nombre".

    El código lo asigna el sistema y el cliente se valida aparte
    (routers/presupuestos.py: _resolverCliente). El ingreso estimado no se pide
    al crear: queda en 0.
    """
    description: str = Field(min_length=1, max_length=500)

    @field_validator("description")
    @classmethod
    def _nombre(cls, v: str) -> str:
        """Nombre (description) obligatorio y con caracteres permitidos."""
        if not v.strip():
            raise ValueError("campo vacío")
        return validarTexto(v, "El nombre del presupuesto", puntuacion=True)


class PresupuestoEdicionValidacion(_FechasValidacion):
    """Edición: código y nombre no se cambian; el estado tiene su propio botón.

    El ingreso estimado es opcional: vacío = 0 (el router lo convierte).
    """
    estimate_income: int = Field(default=0, ge=0)


class PorcentajesValidacion(BaseModel):
    """Valida el formulario de porcentajes y montos fijos del presupuesto."""

    pct_gastos_generales: float = Field(ge=PCT_MINIMO, le=PCT_MAXIMO)
    pct_iva: float = Field(ge=PCT_MINIMO, le=PCT_MAXIMO)
    pct_utilidad: float = Field(ge=PCT_MINIMO, le=PCT_MAXIMO)
    costo_neto: int = Field(ge=0)

    # mode="before": corre ANTES de convertir a float/int, así se puede
    # arreglar el texto crudo del formulario ("" o "19,5").
    @field_validator("pct_gastos_generales", "pct_iva", "pct_utilidad", mode="before")
    @classmethod
    def _porcentajeVacioEsCero(cls, v):
        """Porcentajes: acepta coma decimal («19,5») y trata el campo vacío como 0."""
        # Acepta coma decimal ("19,5") y trata los campos vacíos como 0
        if isinstance(v, str):
            v = v.strip().replace(",", ".")
            return v or 0
        return 0 if v is None else v

    @field_validator("costo_neto", mode="before")
    @classmethod
    def _montoVacioEsCero(cls, v):
        """Neto fijo (precio acordado): vacío = 0 = «calcularlo automáticamente»."""
        if isinstance(v, str):
            return v.strip() or 0
        return 0 if v is None else v
