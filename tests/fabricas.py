"""Fábricas de datos para las pruebas (recursos, APU con su asignación de recursos, clientes, presupuestos).

Uso:
    from tests.fabricas import crearMaterial, crearApu, crearPresupuesto, agregarItem
"""
from datetime import datetime

from sqlmodel import Session

from app.core.calculos import recalcularPresupuesto
from app.core.security import hashPassword
from app.models.apu import APU
from app.models.cliente import Cliente
from app.models.detalle_apu import DetalleAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.material import CategoriaRecurso, Material
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from app.models.user import User, UserRole

HTMX = {"HX-Request": "true"}
CLAVE = "Clave12345"

_contador = {"material": 0}


def crearMaterial(
    session: Session,
    name: str | None = None,
    unit_cost: int = 1000,
    category: CategoriaRecurso = CategoriaRecurso.MATERIALES,
    unit: str = "un",
    code: str | None = None,
    is_active: bool = True,
) -> Material:
    _contador["material"] += 1
    n = _contador["material"]
    material = Material(
        code=code or f"T-{n:04d}",
        name=name or f"Recurso {n}",
        category=category,
        unit=unit,
        unit_cost=unit_cost,
        is_active=is_active,
    )
    session.add(material)
    session.commit()
    session.refresh(material)
    return material


def crearApu(
    session: Session,
    code: str = "APU-001",
    name: str = "Radier",
    unit: str = "m2",
    category: str | None = "Obra gruesa",
    asignacion: list[tuple[Material, float]] | None = None,
    is_active: bool = True,
) -> APU:
    """APU con su asignación de recursos: [(material, cantidad), ...]."""
    apu = APU(code=code, name=name, unit=unit, category=category, is_active=is_active)
    session.add(apu)
    session.commit()
    session.refresh(apu)
    for material, cantidad in asignacion or []:
        session.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=cantidad))
    session.commit()
    return apu


def crearCliente(session: Session, name: str = "Cliente", rut: str | None = None) -> Cliente:
    cliente = Cliente(name=name, rut=rut)
    session.add(cliente)
    session.commit()
    session.refresh(cliente)
    return cliente


def crearPresupuesto(
    session: Session,
    id_usuario: int = 1,
    code: str = "PRE-001",
    client_name: str = "Cliente",
    status: StatusPresupuestos = StatusPresupuestos.DRAFT,
    start_date: datetime = datetime(2026, 3, 1),
    end_date: datetime = datetime(2026, 4, 1),
    **cambios,
) -> Presupuesto:
    cliente = crearCliente(session, client_name)
    p = Presupuesto(
        id_usuario=id_usuario, code=code, client_name=client_name, id_cliente=cliente.id,
        estimate_income=cambios.pop("estimate_income", 1),
        start_date=start_date, end_date=end_date,
        description=cambios.pop("description", "Obra de prueba"),
        status=status, **cambios,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def agregarItem(session: Session, presupuesto: Presupuesto, apu: APU, cantidad: float) -> DetallePresupuesto:
    """Agrega un ítem y recalcula (si el presupuesto está en elaboración toma el costo de la asignación de recursos)."""
    item = DetallePresupuesto(
        id_presupuesto=presupuesto.id_presupuesto, id_apu=apu.id, unit=apu.unit,
        cantidad=cantidad, estimated_unit_cost=0, subtotal=0,
    )
    session.add(item)
    session.flush()
    recalcularPresupuesto(session, presupuesto)
    session.commit()
    session.refresh(item)
    session.refresh(presupuesto)
    return item


def loginComo(client_http, session: Session, rol: UserRole, username: str | None = None) -> User:
    username = username or f"u_{rol.value.lower()}"
    usuario = User(
        username=username, email=f"{username}@x.cl",
        hashed_password=hashPassword(CLAVE), full_name=rol.value.title(), role=rol,
    )
    session.add(usuario)
    session.commit()
    session.refresh(usuario)
    client_http.post("/login", data={"username": username, "password": CLAVE})
    return usuario
