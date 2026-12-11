"""
material.py — Base de Datos de recursos (materiales, mano de obra, maquinaria...).

EN SIMPLE
    Es la "lista de precios" de la empresa (hoja BASE DE DATOS del Excel): cada
    fila es un insumo con su unidad y su costo unitario, por ejemplo
    "MAT-0001 · Cemento especial saco 25 kg · saco · $ 6.490".
    Los APU (asignación de recursos) se arman combinando estos recursos.

    Reglas:
      - La categoría es una lista FIJA (no se escribe a mano).
      - El código se asigna solo y es correlativo por categoría (MAT-0001,
        MAT-0002, RH-0001...).
      - No puede haber dos recursos con el mismo nombre en la misma categoría.
      - Una vez creado, el código, el nombre y la categoría NO se modifican:
        así un APU siempre apunta al mismo insumo. Se puede cambiar el precio,
        la unidad y la descripción.
      - No se borra: se desactiva (los APU que ya lo usan lo siguen usando).

TÉCNICO
    - CategoriaRecurso: enum guardado como texto (VARCHAR + CHECK).
    - Material (table=True): tabla "material".
        * código único sin distinguir mayúsculas (índice sobre lower(code)).
        * (category, lower(name)) único: impide el duplicado incluso si dos
          personas guardan a la vez.
        * unit_cost >= 0.
    - MaterialValidacion: valida el formulario de creación.
    - MaterialEdicionValidacion: valida el formulario de edición (solo los
      campos que se pueden cambiar).
"""
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, List

from pydantic import field_validator
from sqlalchemy import CheckConstraint, Column, Enum as SQLAlchemyEnum, Index, column, func
from sqlmodel import Field, Relationship, SQLModel

from app.core.validaciones import ErrorValidacion, validarTexto

if TYPE_CHECKING:
    from app.models.detalle_apu import DetalleAPU


class CategoriaRecurso(str, Enum):
    """Categorías fijas de la Base de Datos (hoja BASE DE DATOS del Excel)."""
    MATERIALES = "MATERIALES"
    RECURSO_HUMANO = "RECURSO_HUMANO"
    MAQUINARIA_EQUIPO = "MAQUINARIA_EQUIPO"
    PROVEEDORES = "PROVEEDORES"   # subcontratos y servicios de terceros


# Texto que se muestra en pantalla para cada categoría
ETIQUETAS_CATEGORIA = {
    CategoriaRecurso.MATERIALES.value: "Materiales",
    CategoriaRecurso.RECURSO_HUMANO.value: "Recurso humano",
    CategoriaRecurso.MAQUINARIA_EQUIPO.value: "Maquinaria y equipo",
    CategoriaRecurso.PROVEEDORES.value: "Proveedores y subcontratos",
}

# Prefijo del código correlativo de cada categoría (MAT-0001, RH-0001, ...)
PREFIJOS_CATEGORIA = {
    CategoriaRecurso.MATERIALES.value: "MAT",
    CategoriaRecurso.RECURSO_HUMANO.value: "RH",
    CategoriaRecurso.MAQUINARIA_EQUIPO.value: "MAQ",
    CategoriaRecurso.PROVEEDORES.value: "PROV",
}


# Recurso humano: no se trata como un material. Se registra el cargo o
# especialidad y su valor por unidad de TIEMPO (hora hombre, día o mes), así
# que la unidad se elige de esta lista en vez de escribirse a mano.
UNIDADES_RECURSO_HUMANO = {
    "hh": "Hora hombre (HH)",
    "día": "Día (jornada)",
    "mes": "Mes",
}


def esRecursoHumano(categoria) -> bool:
    """¿La categoría (enum o texto) es Recurso humano?"""
    return getattr(categoria, "value", categoria) == CategoriaRecurso.RECURSO_HUMANO.value


def validarUnidadRecursoHumano(unidad: str, actual: str | None = None) -> str | None:
    """Mensaje de error si la unidad no sirve para un recurso humano (None si está bien).

    `actual` es la unidad ya guardada (al editar): se acepta aunque no esté en la
    lista, para no obligar a cambiar recursos creados antes de esta regla.
    """
    unidad = (unidad or "").strip()
    if unidad in UNIDADES_RECURSO_HUMANO or (actual is not None and unidad == actual):
        return None
    return "Para un recurso humano la unidad debe ser hora hombre (HH), día o mes."


def etiquetaCategoria(categoria) -> str:
    """CategoriaRecurso (o su texto) -> 'Materiales', 'Recurso humano', ..."""
    clave = getattr(categoria, "value", categoria)
    return ETIQUETAS_CATEGORIA.get(clave, str(clave or "—"))


def _validarNombre(valor: str) -> str:
    """Nombre del recurso: obligatorio; admite puntuación porque suele llevar medidas."""
    valor = (valor or "").strip()
    if not valor:
        raise ErrorValidacion("El nombre es obligatorio y no puede estar vacío.")
    # Los insumos suelen llevar medidas: "Fierro 8 mm.", "Tubo 1/2, PVC".
    return validarTexto(valor, "El nombre", puntuacion=True)


def _validarUnidad(valor: str) -> str:
    """Unidad obligatoria (kg, m3, hh, día...)."""
    valor = (valor or "").strip()
    if not valor:
        raise ErrorValidacion("La unidad es obligatoria y no puede estar vacía.")
    return valor


def _limpiarDescripcion(valor: str | None) -> str | None:
    """Descripción opcional: vacía -> None (NULL en la BD)."""
    return (valor or "").strip() or None


class MaterialValidacion(SQLModel):
    """Formulario de creación de un recurso (el código lo asigna el sistema)."""
    name: str = Field(max_length=150)
    category: CategoriaRecurso
    unit: str = Field(max_length=30)
    unit_cost: int = Field(ge=0)
    description: str | None = None

    @field_validator("name")
    @classmethod
    def validar_nombre(cls, valor: str) -> str:
        """Ver _validarNombre."""
        return _validarNombre(valor)

    @field_validator("unit")
    @classmethod
    def validar_unidad(cls, valor: str) -> str:
        """Ver _validarUnidad."""
        return _validarUnidad(valor)

    @field_validator("description")
    @classmethod
    def limpiar_descripcion(cls, valor: str | None) -> str | None:
        """Ver _limpiarDescripcion."""
        return _limpiarDescripcion(valor)


class MaterialEdicionValidacion(SQLModel):
    """Formulario de edición: código, nombre y categoría NO se pueden cambiar."""
    unit: str = Field(max_length=30)
    unit_cost: int = Field(ge=0)
    description: str | None = None

    @field_validator("unit")
    @classmethod
    def validar_unidad(cls, valor: str) -> str:
        """Ver _validarUnidad."""
        return _validarUnidad(valor)

    @field_validator("description")
    @classmethod
    def limpiar_descripcion(cls, valor: str | None) -> str | None:
        """Ver _limpiarDescripcion."""
        return _limpiarDescripcion(valor)


class Material(SQLModel, table=True):
    """Un recurso de la Base de Datos (tabla "material")."""
    __tablename__ = "material"

    __table_args__ = (
        Index("uq_material_code_lower", func.lower(column("code")), unique=True),
        # Mismo nombre en la misma categoría = duplicado (sin distinguir mayúsculas)
        Index(
            "uq_material_categoria_nombre",
            "category",
            func.lower(column("name")),
            unique=True,
        ),
        CheckConstraint("unit_cost >= 0", name="ck_material_unit_cost_non_negative"),
    )

    id: int | None = Field(default=None, primary_key=True)

    # Correlativo por categoría, asignado por app/core/codigos.py
    code: str = Field(max_length=20, nullable=False)
    name: str = Field(max_length=150, nullable=False)
    description: str | None = Field(default=None)

    category: CategoriaRecurso = Field(
        sa_column=Column(
            SQLAlchemyEnum(
                CategoriaRecurso,
                name="categoria_recurso",
                native_enum=False,
                create_constraint=True,
                length=20,
                values_callable=lambda enum_class: [c.value for c in enum_class],
            ),
            nullable=False,
            index=True,
        )
    )

    unit: str = Field(max_length=30, nullable=False)
    # Costo unitario vigente (CLP enteros)
    unit_cost: int = Field(ge=0, nullable=False)

    # Borrado lógico: un recurso inactivo no se puede agregar a asignaciones de recursos nuevas
    is_active: bool = Field(default=True, nullable=False)

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), nullable=False,
    )
    updated_at: datetime | None = Field(default=None, nullable=True)

    # En qué asignaciones de recursos (APU) se usa este recurso
    detalles_apu: List["DetalleAPU"] = Relationship(back_populates="material")

    @property
    def categoria_etiqueta(self) -> str:
        """Nombre legible de la categoría (MATERIAL -> «Materiales»)."""
        return etiquetaCategoria(self.category)
