"""
Seed del catálogo de APU (asignación de recursos) de ejemplo.

Cada APU se crea con su ASIGNACIÓN DE RECURSOS: qué recursos de la Base de Datos lleva y
cuánto de cada uno por unidad. Siembra primero la Base de Datos
(scripts.seed_materiales) si falta.

Es idempotente: si un APU con el mismo código ya existe, no se toca (ni su asignación de recursos).

Uso:
    python -m scripts.seed_apus
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, select

from app.core.db import engine
from app.models.apu import APU
from app.models.detalle_apu import DetalleAPU
from app.models.material import Material


@dataclass(frozen=True)
class ApuSeed:
    code: str
    name: str
    unit: str
    category: str
    # (nombre del recurso en SEED_MATERIALES, cantidad por unidad del APU)
    asignacion: list[tuple[str, float]] = field(default_factory=list)
    description: str = ""
    is_active: bool = True


SEED_APUS: list[ApuSeed] = [
    # Obras preliminares
    ApuSeed("OP-001", "Instalación de faena", "GL", "Obras preliminares",
            [("Instalación de faena subcontrato", 1), ("Jornal", 40), ("Herramientas menores", 1)],
            "Bodega, servicios higiénicos y cierre provisorio."),
    ApuSeed("OP-002", "Trazado y niveles", "m2", "Obras preliminares",
            [("Topógrafo", 0.002), ("Jornal", 0.05), ("Pino dimensionado 2x4", 0.2)]),
    ApuSeed("OP-003", "Retiro de escombros", "m3", "Obras preliminares",
            [("Jornal", 1.5), ("Camión tolva 10 m3", 0.1), ("Botadero autorizado", 1)],
            "Carguío y transporte a botadero autorizado."),
    # Movimiento de tierra
    ApuSeed("MT-001", "Excavación manual", "m3", "Movimiento de tierra",
            [("Jornal", 2.5), ("Herramientas menores", 0.5)]),
    ApuSeed("MT-002", "Relleno compactado", "m3", "Movimiento de tierra",
            [("Gravilla", 1.1), ("Jornal", 1.5), ("Placa compactadora", 0.1)]),
    # Obra gruesa
    ApuSeed("OG-001", "Hormigón H25", "m3", "Obra gruesa",
            [("Hormigón premezclado H25", 1.05), ("Maestro albañil", 1), ("Jornal", 3)]),
    ApuSeed("OG-002", "Radier G-20 espesor 10 cm", "m2", "Obra gruesa",
            [("Hormigón premezclado H25", 0.105), ("Polietileno 0,2 mm", 1.1),
             ("Maestro albañil", 0.25), ("Jornal", 0.5)]),
    ApuSeed("OG-003", "Acero A630-420H", "kg", "Obra gruesa",
            [("Acero A630-420H", 1.05), ("Alambre negro N 18", 0.02), ("Enfierrador", 0.04)]),
    ApuSeed("OG-004", "Moldaje de madera", "m2", "Obra gruesa",
            [("Placa terciada moldaje 18 mm", 0.15), ("Pino dimensionado 2x4", 3),
             ("Clavos corrientes 4", 0.15), ("Carpintero", 0.8)]),
    # Pavimentos
    ApuSeed("PV-001", "Hormigón estampado", "m2", "Pavimentos",
            [("Hormigón premezclado H25", 0.1), ("Kit hormigón estampado", 1),
             ("Maestro albañil", 0.5), ("Jornal", 0.5)]),
    ApuSeed("PV-002", "Instalación solerilla tipo C", "ml", "Pavimentos",
            [("Solerilla tipo C", 1), ("Cemento especial saco 25 kg", 0.05), ("Arena gruesa", 0.01),
             ("Maestro albañil", 0.3), ("Jornal", 0.3)]),
    # Terminaciones
    ApuSeed("TE-001", "Pintura látex interior", "m2", "Terminaciones",
            [("Pintura látex interior", 0.03), ("Pintor", 0.25)]),
    ApuSeed("TE-002", "Cerámica de piso 45x45", "m2", "Terminaciones",
            [("Cerámica de piso 45x45", 1.05), ("Adhesivo cerámico saco 25 kg", 0.2), ("Ceramista", 0.5)]),
    ApuSeed("TE-003", "Papel mural", "m2", "Terminaciones",
            [("Papel mural rollo", 0.2), ("Pintor", 0.4)],
            "Fuera de uso: se mantiene como ejemplo de APU inactivo.", is_active=False),
    # Instalaciones
    ApuSeed("IN-001", "Punto eléctrico", "un", "Instalaciones",
            [("Cable THHN 2,5 mm", 15), ("Caja y accesorios eléctricos", 1), ("Electricista", 1.5)]),
    ApuSeed("IN-002", "Punto de agua potable", "un", "Instalaciones",
            [("Tubería PPR 20 mm", 6), ("Llave de paso 1-2", 1), ("Gasfíter", 2)]),
    # Obras finales
    ApuSeed("OF-001", "Aseo y limpieza final", "GL", "Obras finales",
            [("Aseo final subcontrato", 1), ("Jornal", 16)]),
]


def verificarTablas() -> bool:
    """True si la base de datos ya tiene todas las tablas de los modelos."""
    import app.models  # noqa: F401  registra todos los modelos

    try:
        return set(SQLModel.metadata.tables) <= set(inspect(engine).get_table_names())
    except Exception:  # noqa: BLE001  p. ej. el archivo de la base no existe
        return False


def sembrarApus(session: Session) -> int:
    """Crea la Base de Datos (si falta) y los APU que falten con su asignación de recursos.

    Devuelve cuántos APU creó (sin commit).
    """
    from scripts.seed_materiales import sembrarMateriales

    sembrarMateriales(session)
    recursos = {m.name: m for m in session.exec(select(Material)).all()}
    existentes = set(session.exec(select(APU.code)).all())
    creados = 0
    for data in SEED_APUS:
        if data.code in existentes:
            print(f"  = ya existía {data.code}")
            continue
        apu = APU(
            code=data.code,
            name=data.name,
            unit=data.unit,
            category=data.category,
            description=data.description or None,
            is_active=data.is_active,
        )
        session.add(apu)
        session.flush()   # asigna apu.id
        for nombre, cantidad in data.asignacion:
            session.add(DetalleAPU(id_apu=apu.id, id_material=recursos[nombre].id, cantidad=cantidad))
        creados += 1
        print(f"  + creado  {data.code:<7} {data.name} ({len(data.asignacion)} recursos)")
    session.flush()
    return creados


def run() -> int:
    if not verificarTablas():
        raise SystemExit(
            "La base de datos no tiene las tablas. Ejecuta primero: "
            "python -m scripts.iniciar --solo-verificar"
        )
    print("Sembrando APU (asignación de recursos)...")
    with Session(engine) as session:
        creados = sembrarApus(session)
        session.commit()
    print(f"OK: Seed de APU completado ({creados} nuevo(s)).")
    return creados


if __name__ == "__main__":
    run()
