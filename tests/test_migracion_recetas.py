"""Migración b8d4f2a61c37: de APU con precio fijo a asignaciones de recursos, clientes y estados nuevos."""
from alembic import command
from sqlalchemy import text
from sqlmodel import Session, select

from app.core import inicializacion
from app.core.calculos import costosApus
from app.models.apu import APU
from app.models.cliente import Cliente
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.material import Material
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from tests.test_seeds_inicio import bd_temporal  # noqa: F401  (fixture de BD temporal)

REVISION_ANTERIOR = "7a3c1e9d2b40"


def _sembrarEsquemaAntiguo(motor):
    with motor.begin() as con:
        con.execute(text(
            "INSERT INTO apu (id, code, name, unit, category, unit_cost, real_unit_cost, is_active, created_at) VALUES "
            "(1, 'OP-001', 'Instalación de faena', 'gl', 'Obras preliminares', 850000, 900000, 1, '2026-01-02 00:00:00'),"
            "(2, 'OG-001', 'Hormigón H25', 'm3', 'Obra gruesa', 95000, 98000, 1, '2026-01-03 00:00:00'),"
            "(3, 'OG-002', 'Sin costo', 'un', NULL, 0, 0, 0, '2026-01-04 00:00:00')"
        ))
        con.execute(text(
            "INSERT INTO presupuesto (id_presupuesto, id_usuario, code, client_name, status, estimate_income, "
            "start_date, end_date, description, created_at, costo_directo, pct_gastos_generales, pct_iva, pct_utilidad) VALUES "
            "(1, 1, 'PRE-2026-001', 'Constructora Andes Ltda.', 'ACTIVE', 1, '2026-03-01', '2026-06-01', 'A', '2026-02-01 00:00:00', 5000000, 10, 19, 15),"
            "(2, 1, 'PRE-2026-002', ' constructora andes ltda. ', 'DRAFT', 1, '2026-03-01', '2026-06-01', 'B', '2026-02-02 00:00:00', NULL, 10, 19, 15),"
            "(3, 1, 'PRE-2026-003', 'Inmobiliaria Maule S.A.', 'CLOSE', 1, '2026-03-01', '2026-06-01', 'C', '2026-02-03 00:00:00', NULL, 0, 19, 0)"
        ))
        con.execute(text(
            "INSERT INTO detalle_presupuesto (id, id_presupuesto, id_apu, unit, cantidad, estimated_unit_cost, subtotal, "
            "real_unit_cost, real_subtotal, costo_directo, costo_indirecto, created_at) VALUES "
            "(1, 1, 1, 'gl', 1, 850000, 850000, 900000, 900000, 0, 0, '2026-02-01 00:00:00'),"
            "(2, 1, 2, 'm3', 10, 95000, 950000, 98000, 980000, 0, 0, '2026-02-01 00:00:00'),"
            "(3, 2, 2, 'm3', 3, 95000, 285000, 95000, 285000, 0, 0, '2026-02-01 00:00:00')"
        ))


def test_migra_costos_clientes_y_estados(bd_temporal):  # noqa: F811
    inicializacion.prepararBaseDatos()
    inicializacion.asegurarAdmin()
    config = inicializacion._configAlembic()
    command.downgrade(config, REVISION_ANTERIOR)
    _sembrarEsquemaAntiguo(bd_temporal)

    command.upgrade(config, "head")

    with Session(bd_temporal) as s:
        # 1. Cada APU con precio conserva su costo mediante una asignación de recursos de 1 recurso
        assert costosApus(s) == {1: 850_000, 2: 95_000}
        assert {m.code for m in s.exec(select(Material)).all()} == {"MAT-0001", "MAT-0002"}
        assert s.get(APU, 3).is_active is False

        # 2. Un cliente por nombre (sin distinguir mayúsculas ni espacios)
        clientes = {c.name: c.id for c in s.exec(select(Cliente)).all()}
        assert set(clientes) == {"Constructora Andes Ltda.", "Inmobiliaria Maule S.A."}
        p1, p2, p3 = (s.get(Presupuesto, i) for i in (1, 2, 3))
        assert p1.id_cliente == p2.id_cliente == clientes["Constructora Andes Ltda."]
        assert p2.client_name == "Constructora Andes Ltda."

        # 3. Estados nuevos
        assert (p1.status, p2.status, p3.status) == (
            StatusPresupuestos.IN_PROGRESS, StatusPresupuestos.DRAFT, StatusPresupuestos.FINISHED,
        )

        # 4. Valor real: se conserva en los activos/cerrados, 0 en borradores
        reales = dict(s.exec(select(DetallePresupuesto.id, DetallePresupuesto.real_subtotal)).all())
        assert reales == {1: 900_000, 2: 980_000, 3: 0}

        # 6. Montos con la base nueva (costo directo = suma de los APU)
        assert p1.total_cotizado == 1_800_000 and p1.total_real == 1_880_000
        assert p1.monto_gastos_generales == 180_000 and p1.monto_total == 2_677_500


def test_downgrade_vuelve_al_esquema_anterior(bd_temporal):  # noqa: F811
    inicializacion.prepararBaseDatos()
    inicializacion.asegurarAdmin()
    config = inicializacion._configAlembic()
    command.downgrade(config, REVISION_ANTERIOR)
    _sembrarEsquemaAntiguo(bd_temporal)
    command.upgrade(config, "head")

    command.downgrade(config, REVISION_ANTERIOR)

    with bd_temporal.connect() as con:
        tablas = {fila[0] for fila in con.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert not {"material", "detalle_apu", "cliente"} & tablas
        costos = dict(con.execute(text("SELECT code, unit_cost FROM apu")).all())
        estados = dict(con.execute(text("SELECT code, status FROM presupuesto")).all())
    assert costos == {"OP-001": 850_000, "OG-001": 95_000, "OG-002": 0}
    assert estados == {"PRE-2026-001": "ACTIVE", "PRE-2026-002": "DRAFT", "PRE-2026-003": "CLOSE"}
