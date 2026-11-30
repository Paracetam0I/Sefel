"""recetas de APU, base de datos de recursos, clientes y seguimiento

Cambio de paradigma: el APU deja de tener un precio escrito a mano y pasa a
ser una RECETA de recursos de la Base de Datos.

Esquema
  + material          Base de Datos de recursos (categoría fija, código correlativo).
  + detalle_apu       Receta: APU (ON DELETE CASCADE) x material (RESTRICT) x cantidad.
  + cliente           Clientes (el nombre puede repetirse; el RUT, si existe, no).
  ~ apu               - unit_cost, - real_unit_cost (el costo sale de la receta).
  ~ presupuesto       + id_cliente; - costo_directo, - costo_indirecto (manuales);
                      estados DRAFT / APPROVED / IN_PROGRESS / FINISHED;
                      código único (índice sobre lower(code)).
  ~ detalle_presupuesto
                      - real_unit_cost, - costo_directo, - costo_indirecto;
                      cantidad pasa a decimal; + updated_at;
                      id_presupuesto con ON DELETE CASCADE, id_apu con RESTRICT.

Datos (para no perder lo que ya existe)
  1. Cada APU con costo > 0 recibe un recurso "<nombre> (<código>)" en la
     categoría MATERIALES con su costo cotizado, y una receta de 1 unidad de
     ese recurso. Así el costo de cada APU queda IGUAL que antes; después se
     puede reemplazar por la receta real (cemento, jornal, etc.).
  2. Un cliente por cada nombre distinto (sin distinguir mayúsculas) de los
     presupuestos, y cada presupuesto queda enlazado al suyo.
  3. Estados: DRAFT -> DRAFT, ACTIVE -> IN_PROGRESS, CLOSE -> FINISHED.
  4. Valor real (seguimiento): se conserva en los presupuestos que estaban
     activos o cerrados; en los que estaban en borrador queda en 0 (ahí el
     "real" era solo una copia del cotizado).
  5. Códigos de presupuesto repetidos (no debería haber) reciben "-<id>"
     para poder crear el índice único.
  6. Se recalculan los montos con la nueva base: costo directo = suma de los
     valores de los APU (antes era el costo real o un costo directo fijo).

Por qué SQL a mano y no batch_alter_table
  Hay que cambiar el CHECK del estado y varias FK con ON DELETE; el modo batch
  de Alembic no siempre copia los CHECK de SQLite. Se recrea cada tabla de
  forma explícita: crear "_nuevo_X", copiar, borrar X y renombrar. env.py
  apaga las FK mientras migra y al final revisa que no queden referencias
  rotas.

Revision ID: b8d4f2a61c37
Revises: 7a3c1e9d2b40
Create Date: 2026-11-30 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b8d4f2a61c37'
down_revision: Union[str, Sequence[str], None] = '7a3c1e9d2b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CATEGORIAS = ("MATERIALES", "RECURSO_HUMANO", "MAQUINARIA_EQUIPO", "PROVEEDORES")
ESTADOS = ("DRAFT", "APPROVED", "IN_PROGRESS", "FINISHED")
ESTADOS_ANTIGUOS = ("ACTIVE", "CLOSE", "DRAFT")


def _lista(valores) -> str:
    return ", ".join(f"'{v}'" for v in valores)


# --------------------------------------------------------------------------
# Tablas nuevas
# --------------------------------------------------------------------------
CREAR_TABLAS_NUEVAS = [
    f"""
    CREATE TABLE material (
        id INTEGER NOT NULL,
        code VARCHAR(20) NOT NULL,
        name VARCHAR(150) NOT NULL,
        description VARCHAR,
        category VARCHAR(20) NOT NULL,
        unit VARCHAR(30) NOT NULL,
        unit_cost INTEGER NOT NULL,
        is_active BOOLEAN NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        PRIMARY KEY (id),
        CONSTRAINT ck_material_unit_cost_non_negative CHECK (unit_cost >= 0),
        CONSTRAINT categoria_recurso CHECK (category IN ({_lista(CATEGORIAS)}))
    )
    """,
    "CREATE UNIQUE INDEX uq_material_code_lower ON material (lower(code))",
    "CREATE UNIQUE INDEX uq_material_categoria_nombre ON material (category, lower(name))",
    "CREATE INDEX ix_material_category ON material (category)",
    """
    CREATE TABLE cliente (
        id INTEGER NOT NULL,
        name VARCHAR(50) NOT NULL,
        rut VARCHAR(12),
        email VARCHAR(120),
        telefono VARCHAR(30),
        is_active BOOLEAN NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        PRIMARY KEY (id)
    )
    """,
    "CREATE INDEX ix_cliente_nombre_lower ON cliente (lower(name))",
    "CREATE UNIQUE INDEX uq_cliente_rut ON cliente (rut) WHERE rut IS NOT NULL",
    """
    CREATE TABLE detalle_apu (
        id INTEGER NOT NULL,
        id_apu INTEGER NOT NULL,
        id_material INTEGER NOT NULL,
        cantidad FLOAT NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        PRIMARY KEY (id),
        CONSTRAINT ck_detalle_apu_cantidad_positiva CHECK (cantidad > 0),
        CONSTRAINT uq_detalle_apu_material UNIQUE (id_apu, id_material),
        FOREIGN KEY(id_apu) REFERENCES apu (id) ON DELETE CASCADE,
        FOREIGN KEY(id_material) REFERENCES material (id) ON DELETE RESTRICT
    )
    """,
    "CREATE INDEX ix_detalle_apu_id_apu ON detalle_apu (id_apu)",
    "CREATE INDEX ix_detalle_apu_id_material ON detalle_apu (id_material)",
]

# --------------------------------------------------------------------------
# Datos: APU con precio -> recurso + receta de 1 unidad
# --------------------------------------------------------------------------
MIGRAR_COSTOS_APU = [
    # Correlativo MAT-0001... en el orden de creación de los APU
    """
    CREATE TEMPORARY TABLE _mapa_apu_material AS
    SELECT
        a.id AS id_apu,
        printf('MAT-%04d', (
            SELECT COUNT(*) FROM apu a2 WHERE a2.unit_cost > 0 AND a2.id <= a.id
        )) AS codigo
    FROM apu a
    WHERE a.unit_cost > 0
    """,
    """
    INSERT INTO material (code, name, description, category, unit, unit_cost,
                          is_active, created_at, updated_at)
    SELECT m.codigo,
           substr(a.name || ' (' || a.code || ')', 1, 150),
           'Recurso creado al migrar el costo del APU ' || a.code
               || '. Reemplázalo por la receta real del APU.',
           'MATERIALES', a.unit, a.unit_cost, 1, a.created_at, NULL
    FROM _mapa_apu_material m
    JOIN apu a ON a.id = m.id_apu
    """,
    """
    INSERT INTO detalle_apu (id_apu, id_material, cantidad, created_at, updated_at)
    SELECT m.id_apu, mat.id, 1.0, mat.created_at, NULL
    FROM _mapa_apu_material m
    JOIN material mat ON mat.code = m.codigo
    """,
    "DROP TABLE _mapa_apu_material",
]

# --------------------------------------------------------------------------
# apu sin costos fijos
# --------------------------------------------------------------------------
RECREAR_APU = [
    """
    CREATE TABLE _nuevo_apu (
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
    """,
    """
    INSERT INTO _nuevo_apu (id, code, name, description, unit, category,
                            is_active, created_at, updated_at)
    SELECT id, code, name, description, unit, category,
           is_active, created_at, updated_at
    FROM apu
    """,
    "DROP TABLE apu",
    "ALTER TABLE _nuevo_apu RENAME TO apu",
    "CREATE UNIQUE INDEX uq_apu_code_lower ON apu (lower(code))",
]

# --------------------------------------------------------------------------
# Clientes a partir de los nombres escritos en los presupuestos
# --------------------------------------------------------------------------
MIGRAR_CLIENTES = [
    """
    INSERT INTO cliente (name, rut, email, telefono, is_active, created_at, updated_at)
    SELECT MIN(trim(client_name)), NULL, NULL, NULL, 1, MIN(created_at), NULL
    FROM presupuesto
    WHERE trim(coalesce(client_name, '')) <> ''
    GROUP BY lower(trim(client_name))
    """,
    # Códigos repetidos (sin distinguir mayúsculas): todos menos el primero
    # reciben "-<id>" para poder crear el índice único.
    """
    UPDATE presupuesto
    SET code = substr(code, 1, 40) || '-' || id_presupuesto
    WHERE id_presupuesto NOT IN (
        SELECT MIN(id_presupuesto) FROM presupuesto GROUP BY lower(code)
    )
    """,
]

# --------------------------------------------------------------------------
# presupuesto: cliente, estados nuevos, sin costos manuales
# --------------------------------------------------------------------------
RECREAR_PRESUPUESTO = [
    f"""
    CREATE TABLE _nuevo_presupuesto (
        id_presupuesto INTEGER NOT NULL,
        id_usuario INTEGER NOT NULL,
        id_cliente INTEGER,
        code VARCHAR(50) NOT NULL,
        client_name VARCHAR(50) NOT NULL,
        status VARCHAR(11) DEFAULT 'DRAFT' NOT NULL,
        estimate_income INTEGER NOT NULL,
        start_date DATETIME,
        end_date DATETIME,
        description VARCHAR(500) NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        costo_neto INTEGER DEFAULT '0' NOT NULL,
        pct_gastos_generales FLOAT DEFAULT '0' NOT NULL,
        pct_iva FLOAT DEFAULT '0' NOT NULL,
        pct_utilidad FLOAT DEFAULT '0' NOT NULL,
        total_cotizado INTEGER DEFAULT '0' NOT NULL,
        total_real INTEGER DEFAULT '0' NOT NULL,
        monto_gastos_generales INTEGER DEFAULT '0' NOT NULL,
        monto_iva INTEGER DEFAULT '0' NOT NULL,
        monto_utilidad INTEGER DEFAULT '0' NOT NULL,
        monto_costo_neto INTEGER DEFAULT '0' NOT NULL,
        monto_total INTEGER DEFAULT '0' NOT NULL,
        ruta_reporte VARCHAR(75),
        PRIMARY KEY (id_presupuesto),
        CONSTRAINT ck_presupuesto_pct_gastos_generales_rango
            CHECK (pct_gastos_generales >= 0 AND pct_gastos_generales <= 100),
        CONSTRAINT ck_presupuesto_pct_iva_rango CHECK (pct_iva >= 0 AND pct_iva <= 100),
        CONSTRAINT ck_presupuesto_pct_utilidad_rango
            CHECK (pct_utilidad >= 0 AND pct_utilidad <= 100),
        CONSTRAINT ck_presupuesto_costo_neto_no_negativo CHECK (costo_neto >= 0),
        CONSTRAINT ck_presupuesto_total_cotizado_no_negativo CHECK (total_cotizado >= 0),
        CONSTRAINT ck_presupuesto_total_real_no_negativo CHECK (total_real >= 0),
        CONSTRAINT status_presupuestos CHECK (status IN ({_lista(ESTADOS)})),
        FOREIGN KEY(id_usuario) REFERENCES "user" (id),
        FOREIGN KEY(id_cliente) REFERENCES cliente (id)
    )
    """,
    """
    INSERT INTO _nuevo_presupuesto (
        id_presupuesto, id_usuario, id_cliente, code, client_name, status,
        estimate_income, start_date, end_date, description, created_at, updated_at,
        costo_neto, pct_gastos_generales, pct_iva, pct_utilidad,
        total_cotizado, total_real, monto_gastos_generales, monto_iva,
        monto_utilidad, monto_costo_neto, monto_total, ruta_reporte
    )
    SELECT
        p.id_presupuesto, p.id_usuario,
        (SELECT c.id FROM cliente c WHERE lower(c.name) = lower(trim(p.client_name))),
        p.code,
        coalesce(
            (SELECT c.name FROM cliente c WHERE lower(c.name) = lower(trim(p.client_name))),
            trim(p.client_name)
        ),
        CASE upper(p.status)
            WHEN 'ACTIVE' THEN 'IN_PROGRESS'
            WHEN 'CLOSE' THEN 'FINISHED'
            ELSE 'DRAFT'
        END,
        p.estimate_income, p.start_date, p.end_date, p.description,
        p.created_at, p.updated_at,
        coalesce(p.costo_neto, 0), p.pct_gastos_generales, p.pct_iva, p.pct_utilidad,
        p.total_cotizado, p.total_real, p.monto_gastos_generales, p.monto_iva,
        p.monto_utilidad, p.monto_costo_neto, p.monto_total, p.ruta_reporte
    FROM presupuesto p
    """,
    "DROP TABLE presupuesto",
    "ALTER TABLE _nuevo_presupuesto RENAME TO presupuesto",
    "CREATE INDEX ix_presupuesto_id_usuario ON presupuesto (id_usuario)",
    "CREATE INDEX ix_presupuesto_id_cliente ON presupuesto (id_cliente)",
    "CREATE UNIQUE INDEX uq_presupuesto_code_lower ON presupuesto (lower(code))",
]

# --------------------------------------------------------------------------
# detalle_presupuesto: cantidad decimal, valor real del seguimiento
# --------------------------------------------------------------------------
RECREAR_DETALLE_PRESUPUESTO = [
    """
    CREATE TABLE _nuevo_detalle_presupuesto (
        id INTEGER NOT NULL,
        id_presupuesto INTEGER NOT NULL,
        id_apu INTEGER NOT NULL,
        unit VARCHAR(30) NOT NULL,
        cantidad FLOAT NOT NULL,
        estimated_unit_cost INTEGER NOT NULL,
        subtotal INTEGER NOT NULL,
        real_subtotal INTEGER DEFAULT '0' NOT NULL,
        descripcion VARCHAR(500),
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        PRIMARY KEY (id),
        CONSTRAINT ck_detalle_cantidad_positiva CHECK (cantidad > 0),
        CONSTRAINT ck_detalle_costo_estimado_no_negativo CHECK (estimated_unit_cost >= 0),
        CONSTRAINT ck_detalle_subtotal_no_negativo CHECK (subtotal >= 0),
        CONSTRAINT ck_detalle_subtotal_real_no_negativo CHECK (real_subtotal >= 0),
        FOREIGN KEY(id_presupuesto) REFERENCES presupuesto (id_presupuesto) ON DELETE CASCADE,
        FOREIGN KEY(id_apu) REFERENCES apu (id) ON DELETE RESTRICT
    )
    """,
    """
    INSERT INTO _nuevo_detalle_presupuesto (
        id, id_presupuesto, id_apu, unit, cantidad, estimated_unit_cost,
        subtotal, real_subtotal, descripcion, created_at, updated_at
    )
    SELECT
        d.id, d.id_presupuesto, d.id_apu, d.unit, CAST(d.cantidad AS REAL),
        d.estimated_unit_cost, d.subtotal,
        CASE WHEN p.status = 'DRAFT' THEN 0 ELSE d.real_subtotal END,
        d.descripcion, d.created_at, NULL
    FROM detalle_presupuesto d
    JOIN presupuesto p ON p.id_presupuesto = d.id_presupuesto
    """,
    "DROP TABLE detalle_presupuesto",
    "ALTER TABLE _nuevo_detalle_presupuesto RENAME TO detalle_presupuesto",
    "CREATE INDEX ix_detalle_id_presupuesto ON detalle_presupuesto (id_presupuesto)",
    "CREATE INDEX ix_detalle_id_apu ON detalle_presupuesto (id_apu)",
]

# --------------------------------------------------------------------------
# Totales con la nueva base (costo directo = suma de valores de los APU)
# --------------------------------------------------------------------------
NETO = "(CASE WHEN costo_neto > 0 THEN costo_neto ELSE monto_costo_neto END)"


def _redondear(expresion: str) -> str:
    # ROUND de SQLite redondea 0,5 hacia arriba en positivos (igual que calculos.py)
    return f"CAST(ROUND({expresion}) AS INTEGER)"


RECALCULAR_TOTALES = [
    """
    UPDATE presupuesto SET
        total_cotizado = coalesce((SELECT SUM(d.subtotal) FROM detalle_presupuesto d
                                   WHERE d.id_presupuesto = presupuesto.id_presupuesto), 0),
        total_real = coalesce((SELECT SUM(d.real_subtotal) FROM detalle_presupuesto d
                               WHERE d.id_presupuesto = presupuesto.id_presupuesto), 0)
    """,
    "UPDATE presupuesto SET "
    f"monto_gastos_generales = {_redondear('total_cotizado * pct_gastos_generales / 100.0')}, "
    f"monto_utilidad = {_redondear('total_cotizado * pct_utilidad / 100.0')}",
    "UPDATE presupuesto SET "
    "monto_costo_neto = total_cotizado + monto_gastos_generales + monto_utilidad",
    f"UPDATE presupuesto SET monto_iva = {_redondear(NETO + ' * pct_iva / 100.0')}",
    f"UPDATE presupuesto SET monto_total = {NETO} + monto_iva",
]

PASOS_UPGRADE = (
    CREAR_TABLAS_NUEVAS
    + MIGRAR_COSTOS_APU
    + RECREAR_APU
    + MIGRAR_CLIENTES
    + RECREAR_PRESUPUESTO
    + RECREAR_DETALLE_PRESUPUESTO
    + RECALCULAR_TOTALES
)


# ==========================================================================
# Downgrade: vuelve al esquema anterior. El costo de cada APU pasa a ser el
# costo de su receta; las recetas, recursos y clientes se pierden.
# ==========================================================================
PASOS_DOWNGRADE = [
    # apu con unit_cost = costo de la receta (redondeado)
    """
    CREATE TABLE _viejo_apu (
        id INTEGER NOT NULL,
        code VARCHAR(50) NOT NULL,
        name VARCHAR(150) NOT NULL,
        description VARCHAR,
        unit VARCHAR(30) NOT NULL,
        category VARCHAR(100),
        unit_cost INTEGER NOT NULL,
        real_unit_cost INTEGER DEFAULT '0' NOT NULL,
        is_active BOOLEAN NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        PRIMARY KEY (id),
        CONSTRAINT ck_apu_unit_cost_non_negative CHECK (unit_cost >= 0),
        CONSTRAINT ck_apu_real_unit_cost_non_negative CHECK (real_unit_cost >= 0)
    )
    """,
    f"""
    INSERT INTO _viejo_apu (id, code, name, description, unit, category,
                            unit_cost, real_unit_cost, is_active, created_at, updated_at)
    SELECT a.id, a.code, a.name, a.description, a.unit, a.category,
           {_redondear("coalesce((SELECT SUM(d.cantidad * m.unit_cost) FROM detalle_apu d JOIN material m ON m.id = d.id_material WHERE d.id_apu = a.id), 0)")},
           {_redondear("coalesce((SELECT SUM(d.cantidad * m.unit_cost) FROM detalle_apu d JOIN material m ON m.id = d.id_material WHERE d.id_apu = a.id), 0)")},
           a.is_active, a.created_at, a.updated_at
    FROM apu a
    """,
    "DROP TABLE apu",
    "ALTER TABLE _viejo_apu RENAME TO apu",
    "CREATE UNIQUE INDEX uq_apu_code_lower ON apu (lower(code))",
    # presupuesto con estados antiguos y sin cliente
    f"""
    CREATE TABLE _viejo_presupuesto (
        id_presupuesto INTEGER NOT NULL,
        id_usuario INTEGER NOT NULL,
        code VARCHAR(50) NOT NULL,
        client_name VARCHAR(50) NOT NULL,
        status VARCHAR(6) DEFAULT 'DRAFT' NOT NULL,
        estimate_income INTEGER NOT NULL,
        start_date DATETIME,
        end_date DATETIME,
        description VARCHAR(500) NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        costo_directo INTEGER,
        costo_indirecto INTEGER,
        costo_neto INTEGER DEFAULT '0' NOT NULL,
        pct_gastos_generales FLOAT DEFAULT '0' NOT NULL,
        pct_iva FLOAT DEFAULT '0' NOT NULL,
        pct_utilidad FLOAT DEFAULT '0' NOT NULL,
        total_cotizado INTEGER DEFAULT '0' NOT NULL,
        total_real INTEGER DEFAULT '0' NOT NULL,
        monto_gastos_generales INTEGER DEFAULT '0' NOT NULL,
        monto_iva INTEGER DEFAULT '0' NOT NULL,
        monto_utilidad INTEGER DEFAULT '0' NOT NULL,
        monto_costo_neto INTEGER DEFAULT '0' NOT NULL,
        monto_total INTEGER DEFAULT '0' NOT NULL,
        ruta_reporte VARCHAR(75),
        PRIMARY KEY (id_presupuesto),
        CONSTRAINT ck_presupuesto_pct_gastos_generales_rango
            CHECK (pct_gastos_generales >= 0 AND pct_gastos_generales <= 100),
        CONSTRAINT ck_presupuesto_pct_iva_rango CHECK (pct_iva >= 0 AND pct_iva <= 100),
        CONSTRAINT ck_presupuesto_pct_utilidad_rango
            CHECK (pct_utilidad >= 0 AND pct_utilidad <= 100),
        CONSTRAINT ck_presupuesto_costo_neto_no_negativo CHECK (costo_neto >= 0),
        CONSTRAINT ck_presupuesto_total_cotizado_no_negativo CHECK (total_cotizado >= 0),
        CONSTRAINT ck_presupuesto_total_real_no_negativo CHECK (total_real >= 0),
        CONSTRAINT status_presupuestos CHECK (status IN ({_lista(ESTADOS_ANTIGUOS)})),
        FOREIGN KEY(id_usuario) REFERENCES "user" (id)
    )
    """,
    """
    INSERT INTO _viejo_presupuesto (
        id_presupuesto, id_usuario, code, client_name, status,
        estimate_income, start_date, end_date, description, created_at, updated_at,
        costo_directo, costo_indirecto, costo_neto, pct_gastos_generales, pct_iva,
        pct_utilidad, total_cotizado, total_real, monto_gastos_generales, monto_iva,
        monto_utilidad, monto_costo_neto, monto_total, ruta_reporte
    )
    SELECT
        id_presupuesto, id_usuario, code, client_name,
        CASE status WHEN 'DRAFT' THEN 'DRAFT' WHEN 'FINISHED' THEN 'CLOSE' ELSE 'ACTIVE' END,
        estimate_income, start_date, end_date, description, created_at, updated_at,
        NULL, NULL, costo_neto, pct_gastos_generales, pct_iva,
        pct_utilidad, total_cotizado, total_real, monto_gastos_generales, monto_iva,
        monto_utilidad, monto_costo_neto, monto_total, ruta_reporte
    FROM presupuesto
    """,
    "DROP TABLE presupuesto",
    "ALTER TABLE _viejo_presupuesto RENAME TO presupuesto",
    "CREATE INDEX ix_presupuesto_id_usuario ON presupuesto (id_usuario)",
    # detalle_presupuesto con costos reales unitarios y cantidad entera
    """
    CREATE TABLE _viejo_detalle_presupuesto (
        id INTEGER NOT NULL,
        id_presupuesto INTEGER NOT NULL,
        id_apu INTEGER NOT NULL,
        unit VARCHAR(30) NOT NULL,
        cantidad INTEGER NOT NULL,
        estimated_unit_cost INTEGER NOT NULL,
        subtotal INTEGER NOT NULL,
        real_unit_cost INTEGER DEFAULT '0' NOT NULL,
        real_subtotal INTEGER DEFAULT '0' NOT NULL,
        costo_directo INTEGER NOT NULL,
        costo_indirecto INTEGER NOT NULL,
        descripcion VARCHAR(500),
        created_at DATETIME NOT NULL,
        PRIMARY KEY (id),
        CONSTRAINT ck_detalle_cantidad_positiva CHECK (cantidad > 0),
        CONSTRAINT ck_detalle_costo_directo_no_negativo CHECK (costo_directo >= 0),
        CONSTRAINT ck_detalle_costo_indirecto_no_negativo CHECK (costo_indirecto >= 0),
        CONSTRAINT ck_detalle_costo_estimado_no_negativo CHECK (estimated_unit_cost >= 0),
        CONSTRAINT ck_detalle_subtotal_no_negativo CHECK (subtotal >= 0),
        CONSTRAINT ck_detalle_costo_real_no_negativo CHECK (real_unit_cost >= 0),
        CONSTRAINT ck_detalle_subtotal_real_no_negativo CHECK (real_subtotal >= 0),
        FOREIGN KEY(id_apu) REFERENCES apu (id),
        FOREIGN KEY(id_presupuesto) REFERENCES presupuesto (id_presupuesto)
    )
    """,
    f"""
    INSERT INTO _viejo_detalle_presupuesto (
        id, id_presupuesto, id_apu, unit, cantidad, estimated_unit_cost, subtotal,
        real_unit_cost, real_subtotal, costo_directo, costo_indirecto, descripcion, created_at
    )
    SELECT
        id, id_presupuesto, id_apu, unit,
        MAX(1, {_redondear("cantidad")}),
        estimated_unit_cost, subtotal,
        {_redondear("real_subtotal * 1.0 / MAX(1, ROUND(cantidad))")},
        real_subtotal, 0, 0, descripcion, created_at
    FROM detalle_presupuesto
    """,
    "DROP TABLE detalle_presupuesto",
    "ALTER TABLE _viejo_detalle_presupuesto RENAME TO detalle_presupuesto",
    "CREATE INDEX ix_detalle_id_presupuesto ON detalle_presupuesto (id_presupuesto)",
    "CREATE INDEX ix_detalle_id_apu ON detalle_presupuesto (id_apu)",
    # Tablas nuevas fuera
    "DROP TABLE detalle_apu",
    "DROP TABLE material",
    "DROP TABLE cliente",
]


def upgrade() -> None:
    """Upgrade schema."""
    for sql in PASOS_UPGRADE:
        op.execute(sql)


def downgrade() -> None:
    """Downgrade schema."""
    for sql in PASOS_DOWNGRADE:
        op.execute(sql)
