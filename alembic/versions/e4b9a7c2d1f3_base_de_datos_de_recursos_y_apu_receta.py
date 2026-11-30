"""base de datos de recursos y APU como receta

- Nueva tabla `materiales` (pestaña "Base de datos"): recursos con categoría
  FIJA (Materiales, Mano de obra, Equipos, Herramientas) y precio unitario.
- Nueva tabla `detalles_apu`: recursos de cada APU con su cantidad (la receta).
  ON DELETE CASCADE hacia apu; RESTRICT hacia materiales (un recurso no se
  borra, se desactiva).
- `apu` pierde `unit_cost` y `real_unit_cost`: el costo del APU se calcula
  sumando cantidad × precio de sus recursos (app/core/calculos.py).
- `detalle_presupuesto.id_presupuesto` pasa a ON DELETE CASCADE.

Datos existentes (no se pierde nada): cada APU antiguo genera un recurso con
el mismo código, nombre, unidad y precios (categoría "Materiales"), y queda
como receta de 1 × ese recurso. Así su costo calculado es exactamente el que
tenía. Los presupuestos no cambian: guardan una copia de los precios.

Todo se hace con SQL de SQLite (sin modo batch) siguiendo el procedimiento
oficial de SQLite para alterar tablas: crear la tabla nueva, copiar, borrar la
vieja y renombrar. env.py ya apaga las FK durante la migración.

downgrade: recupera las columnas de costo del APU calculándolas desde su
receta y borra las tablas nuevas (los recursos se pierden).

Revision ID: e4b9a7c2d1f3
Revises: 7a3c1e9d2b40
Create Date: 2026-11-24 10:00:00.000000

"""
import re
from typing import Callable, Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e4b9a7c2d1f3'
down_revision: Union[str, Sequence[str], None] = '7a3c1e9d2b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CATEGORIA_POR_DEFECTO = "Materiales"

CREAR_MATERIALES = """
CREATE TABLE materiales (
    id INTEGER NOT NULL,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(150) NOT NULL,
    description VARCHAR(500),
    unit VARCHAR(30) NOT NULL,
    category VARCHAR(50) NOT NULL,
    unit_cost INTEGER NOT NULL,
    real_unit_cost INTEGER DEFAULT '0' NOT NULL,
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME,
    PRIMARY KEY (id),
    CONSTRAINT categoria_recurso CHECK (category IN ('Materiales', 'Mano de obra', 'Equipos', 'Herramientas')),
    CONSTRAINT ck_materiales_unit_cost_no_negativo CHECK (unit_cost >= 0),
    CONSTRAINT ck_materiales_real_unit_cost_no_negativo CHECK (real_unit_cost >= 0)
)
"""

CREAR_DETALLES_APU = """
CREATE TABLE detalles_apu (
    id INTEGER NOT NULL,
    id_apu INTEGER NOT NULL,
    id_material INTEGER NOT NULL,
    unit VARCHAR(30) NOT NULL,
    cantidad FLOAT NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME,
    PRIMARY KEY (id),
    CONSTRAINT uq_detalles_apu_apu_material UNIQUE (id_apu, id_material),
    CONSTRAINT ck_detalles_apu_cantidad_positiva CHECK (cantidad > 0),
    FOREIGN KEY(id_apu) REFERENCES apu (id) ON DELETE CASCADE,
    FOREIGN KEY(id_material) REFERENCES materiales (id) ON DELETE RESTRICT
)
"""

# APU sin costos (versión nueva). {tabla}: se crea con nombre temporal.
CREAR_APU_RECETA = """
CREATE TABLE {tabla} (
    id INTEGER NOT NULL,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(150) NOT NULL,
    description VARCHAR,
    unit VARCHAR(30) NOT NULL,
    category VARCHAR(100),
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME,
    PRIMARY KEY (id)
)
"""

# APU con costos (versión anterior, para el downgrade)
CREAR_APU_CON_COSTOS = """
CREATE TABLE {tabla} (
    id INTEGER NOT NULL,
    code VARCHAR(50) NOT NULL,
    name VARCHAR(150) NOT NULL,
    description VARCHAR,
    unit VARCHAR(30) NOT NULL,
    category VARCHAR(100),
    unit_cost INTEGER NOT NULL,
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME,
    real_unit_cost INTEGER DEFAULT '0' NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_apu_unit_cost_non_negative CHECK (unit_cost >= 0),
    CONSTRAINT ck_apu_real_unit_cost_non_negative CHECK (real_unit_cost >= 0)
)
"""

COLUMNAS_APU = (
    "id", "code", "name", "description", "unit", "category",
    "is_active", "created_at", "updated_at",
)

# Costo del APU calculado desde su receta (para el downgrade)
_COSTO_RECETA = (
    "COALESCE((SELECT CAST(SUM(ROUND(d.cantidad * m.{columna})) AS INTEGER) "
    "FROM detalles_apu d JOIN materiales m ON m.id = d.id_material "
    "WHERE d.id_apu = apu.id), 0)"
)

# FK detalle_presupuesto.id_presupuesto -> presupuesto.id_presupuesto
_FK_PRESUPUESTO = (
    r'FOREIGN KEY\s*\(\s*"?id_presupuesto"?\s*\)\s*'
    r'REFERENCES\s*"?presupuesto"?\s*\(\s*"?id_presupuesto"?\s*\)'
)
_CABECERA_TABLA = r'^\s*CREATE TABLE\s+(?:"[^"]+"|\w+)'

Ejecutar = Callable[..., object]


# Utilidades
# ==========================================

def _filas(ejecutar: Ejecutar, sql: str, parametros: tuple = ()) -> list:
    return list(ejecutar(sql, parametros).fetchall())


def _recrearTabla(
    ejecutar: Ejecutar,
    tabla: str,
    crear_sql: str,
    columnas: dict[str, str],
) -> None:
    """Recrea `tabla` con `crear_sql` (que lleva {tabla}) y copia los datos.

    columnas: {columna destino: expresión origen}. Conserva los índices.
    Procedimiento de https://www.sqlite.org/lang_altertable.html (sección 7).
    """
    indices = [
        fila[0] for fila in _filas(
            ejecutar,
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
            (tabla,),
        )
    ]
    temporal = f"_nueva_{tabla}"
    ejecutar(f"DROP TABLE IF EXISTS {temporal}")
    ejecutar(crear_sql.format(tabla=temporal))
    ejecutar(
        f"INSERT INTO {temporal} ({', '.join(columnas)}) "
        f"SELECT {', '.join(columnas.values())} FROM {tabla}"
    )
    ejecutar(f"DROP TABLE {tabla}")
    ejecutar(f"ALTER TABLE {temporal} RENAME TO {tabla}")
    for sql in indices:
        ejecutar(sql)


def _sqlTabla(ejecutar: Ejecutar, tabla: str) -> str:
    filas = _filas(
        ejecutar,
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (tabla,),
    )
    return filas[0][0]


def _columnas(ejecutar: Ejecutar, tabla: str) -> dict[str, str]:
    nombres = [fila[1] for fila in _filas(ejecutar, f"PRAGMA table_info({tabla})")]
    return {nombre: nombre for nombre in nombres}


def _cambiarFkPresupuesto(ejecutar: Ejecutar, *, cascada: bool) -> None:
    """Agrega o quita ON DELETE CASCADE en detalle_presupuesto.id_presupuesto."""
    sql = _sqlTabla(ejecutar, "detalle_presupuesto")
    if cascada:
        nuevo = re.sub(
            rf"({_FK_PRESUPUESTO})(?!\s*ON DELETE)", r"\1 ON DELETE CASCADE",
            sql, flags=re.I,
        )
    else:
        nuevo = re.sub(
            rf"({_FK_PRESUPUESTO})\s*ON DELETE CASCADE", r"\1", sql, flags=re.I,
        )
    if nuevo == sql:
        return   # ya estaba como se pide (p. ej. BD creada con create_all)

    crear = re.sub(_CABECERA_TABLA, "CREATE TABLE {tabla}", nuevo, count=1)
    # Las llaves del SQL original no son marcadores de format()
    crear = crear.replace("{", "{{").replace("}", "}}").replace("{{tabla}}", "{tabla}")
    _recrearTabla(
        ejecutar, "detalle_presupuesto", crear,
        _columnas(ejecutar, "detalle_presupuesto"),
    )


# Pasos (reciben `ejecutar(sql, parametros=())`, para poder probarlos sin Alembic)
# ==========================================

def aplicarUpgrade(ejecutar: Ejecutar) -> None:
    # 1) Tablas nuevas
    ejecutar(CREAR_MATERIALES)
    ejecutar("CREATE UNIQUE INDEX uq_materiales_code_lower ON materiales (lower(code))")
    ejecutar(CREAR_DETALLES_APU)
    ejecutar("CREATE INDEX ix_detalles_apu_id_material ON detalles_apu (id_material)")

    # 2) Cada APU antiguo pasa a ser un recurso + una receta de 1 × ese recurso
    ejecutar(
        "INSERT INTO materiales (code, name, description, unit, category, "
        "unit_cost, real_unit_cost, is_active, created_at, updated_at) "
        "SELECT code, name, description, unit, ?, unit_cost, real_unit_cost, "
        "is_active, created_at, updated_at FROM apu ORDER BY id",
        (CATEGORIA_POR_DEFECTO,),
    )
    ejecutar(
        "INSERT INTO detalles_apu (id_apu, id_material, unit, cantidad, created_at) "
        "SELECT a.id, m.id, a.unit, 1, a.created_at "
        "FROM apu a JOIN materiales m ON lower(m.code) = lower(a.code) "
        "ORDER BY a.id"
    )

    # 3) El APU deja de guardar costos
    _recrearTabla(
        ejecutar, "apu", CREAR_APU_RECETA,
        {columna: columna for columna in COLUMNAS_APU},
    )

    # 4) Borrar un presupuesto borra sus líneas también en la base
    _cambiarFkPresupuesto(ejecutar, cascada=True)


def aplicarDowngrade(ejecutar: Ejecutar) -> None:
    _cambiarFkPresupuesto(ejecutar, cascada=False)

    columnas = {columna: columna for columna in COLUMNAS_APU}
    columnas["unit_cost"] = _COSTO_RECETA.format(columna="unit_cost")
    columnas["real_unit_cost"] = _COSTO_RECETA.format(columna="real_unit_cost")
    _recrearTabla(ejecutar, "apu", CREAR_APU_CON_COSTOS, columnas)

    ejecutar("DROP TABLE detalles_apu")
    ejecutar("DROP TABLE materiales")


def _ejecutorAlembic() -> Ejecutar:
    conexion = op.get_bind()

    def ejecutar(sql: str, parametros: tuple = ()):
        if parametros:
            return conexion.exec_driver_sql(sql, parametros)
        return conexion.exec_driver_sql(sql)

    return ejecutar


def upgrade() -> None:
    """Upgrade schema."""
    aplicarUpgrade(_ejecutorAlembic())


def downgrade() -> None:
    """Downgrade schema."""
    aplicarDowngrade(_ejecutorAlembic())
