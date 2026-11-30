"""
Seed de presupuestos de ejemplo, con sus ítems (APU asignados) y porcentajes.

- Siembra primero la Base de Datos y el catálogo de APU (scripts.seed_apus) si faltan.
- Crea los clientes que falten (uno por nombre).
- Los ítems toman el valor de la asignación de recursos de cada APU; los presupuestos que no
  están En elaboración quedan con precios congelados y con valores reales de
  ejemplo para el Control de Seguimiento (factor_real x valor del APU).
- Los presupuestos quedan a nombre del usuario 'presupuestos' (o del primer
  ADMIN si no existe); requiere haber corrido scripts.seed_admin.
- Totales y montos se calculan con app.core.calculos, igual que en la app.
- Es idempotente: si un presupuesto con el mismo código ya existe, no se toca.

Uso:
    python -m scripts.seed_presupuestos
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, select

from app.core.calculos import recalcularPresupuesto
from app.core.db import engine
from app.models.apu import APU
from app.models.cliente import Cliente
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from app.models.user import User, UserRole
from scripts.seed_apus import sembrarApus, verificarTablas

USUARIO_DUENIO = "presupuestos"


@dataclass(frozen=True)
class PresupuestoSeed:
    code: str
    client_name: str
    description: str
    status: StatusPresupuestos
    estimate_income: int
    start_date: datetime
    end_date: datetime
    pct_gastos_generales: float
    pct_utilidad: float
    pct_iva: float
    # (código de APU, cantidad)
    items: list[tuple[str, float]] = field(default_factory=list)
    # Valor real de ejemplo = factor_real x valor del APU (solo si no está en elaboración)
    factor_real: float = 0.0


SEED_PRESUPUESTOS: list[PresupuestoSeed] = [
    PresupuestoSeed(
        code="PRE-2026-001",
        client_name="Constructora Andes Ltda.",
        description="Retiro de escombros, construcción pavimento, hormigón estampado",
        status=StatusPresupuestos.IN_PROGRESS,
        estimate_income=30_000_000,
        start_date=datetime(2026, 4, 20),
        end_date=datetime(2026, 6, 30),
        pct_gastos_generales=12, pct_utilidad=15, pct_iva=19,
        items=[("OP-001", 1), ("OP-003", 24), ("OG-002", 280),
               ("PV-001", 280), ("PV-002", 142.5), ("OF-001", 1)],
        factor_real=0.6,   # obra a medio camino
    ),
    PresupuestoSeed(
        code="PRE-2026-002",
        client_name="Agrícola Los Robles SpA",
        description="Ampliación de oficinas administrativas",
        status=StatusPresupuestos.DRAFT,
        estimate_income=45_000_000,
        start_date=datetime(2026, 12, 1),
        end_date=datetime(2027, 3, 31),
        pct_gastos_generales=10, pct_utilidad=12, pct_iva=19,
        items=[("OP-002", 120), ("MT-001", 40), ("MT-002", 25), ("OG-001", 18),
               ("OG-003", 1_200), ("OG-004", 90), ("TE-001", 350), ("IN-001", 24)],
    ),
    PresupuestoSeed(
        code="PRE-2026-003",
        client_name="Inmobiliaria Maule S.A.",
        description="Remodelación de baños, edificio central",
        status=StatusPresupuestos.FINISHED,
        estimate_income=8_000_000,
        start_date=datetime(2026, 2, 2),
        end_date=datetime(2026, 3, 15),
        pct_gastos_generales=12, pct_utilidad=15, pct_iva=19,
        items=[("OP-003", 6), ("TE-002", 60), ("IN-002", 8), ("TE-001", 120)],
        factor_real=1.04,  # terminó con 4 % de sobrecosto
    ),
]


def _cliente(session: Session, nombre: str) -> Cliente:
    """Cliente con ese nombre (lo crea si no existe)."""
    cliente = session.exec(select(Cliente).where(Cliente.name == nombre)).first()
    if cliente is None:
        cliente = Cliente(name=nombre)
        session.add(cliente)
        session.flush()
    return cliente


def _duenio(session: Session) -> User | None:
    usuario = session.exec(select(User).where(User.username == USUARIO_DUENIO)).first()
    if usuario is not None:
        return usuario
    return session.exec(
        select(User).where(User.role == UserRole.ADMIN).order_by(User.id)
    ).first()


def sembrarPresupuestos(session: Session) -> int:
    """Crea los presupuestos que falten con sus ítems. Devuelve cuántos creó (sin commit)."""
    duenio = _duenio(session)
    if duenio is None:
        raise RuntimeError(
            "No hay usuarios para asignar los presupuestos. "
            "Ejecuta primero: python -m scripts.seed_admin"
        )

    sembrarApus(session)
    apus = {a.code: a for a in session.exec(select(APU)).all()}
    existentes = set(session.exec(select(Presupuesto.code)).all())

    creados = 0
    for data in SEED_PRESUPUESTOS:
        if data.code in existentes:
            print(f"  = ya existía {data.code}")
            continue

        cliente = _cliente(session, data.client_name)
        presupuesto = Presupuesto(
            id_usuario=duenio.id,
            code=data.code,
            client_name=cliente.name,
            description=data.description,
            # Se arma En elaboración para que tome el valor de las asignaciones de recursos
            status=StatusPresupuestos.DRAFT,
            estimate_income=data.estimate_income,
            start_date=data.start_date,
            end_date=data.end_date,
            pct_gastos_generales=data.pct_gastos_generales,
            pct_utilidad=data.pct_utilidad,
            pct_iva=data.pct_iva,
        )
        presupuesto.cliente = cliente
        session.add(presupuesto)
        session.flush()   # asigna id_presupuesto

        for codigo, cantidad in data.items:
            apu = apus[codigo]
            session.add(DetallePresupuesto(
                id_presupuesto=presupuesto.id_presupuesto,
                id_apu=apu.id,
                unit=apu.unit,
                cantidad=cantidad,
                estimated_unit_cost=0,   # lo completa recalcularPresupuesto (asignación de recursos)
                subtotal=0,
            ))
        session.flush()
        recalcularPresupuesto(session, presupuesto)

        # Estado final: congela precios y agrega valores reales de ejemplo
        presupuesto.status = data.status
        if data.status != StatusPresupuestos.DRAFT and data.factor_real:
            for detalle in session.exec(
                select(DetallePresupuesto)
                .where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
            ).all():
                detalle.real_subtotal = round(detalle.subtotal * data.factor_real)
                session.add(detalle)
            session.flush()
        recalcularPresupuesto(session, presupuesto)
        creados += 1
        print(
            f"  + creado  {data.code} · {data.client_name} · "
            f"{len(data.items)} ítems · total ${presupuesto.monto_total:,.0f}".replace(",", ".")
        )
    return creados


def run() -> int:
    if not verificarTablas():
        raise SystemExit(
            "La base de datos no tiene las tablas. Ejecuta primero: "
            "python -m scripts.iniciar --solo-verificar"
        )
    print("Sembrando presupuestos...")
    with Session(engine) as session:
        creados = sembrarPresupuestos(session)
        session.commit()
    print(f"OK: Seed de presupuestos completado ({creados} nuevo(s)).")
    return creados


if __name__ == "__main__":
    run()
