"""
Seed de la Base de Datos de recursos (materiales, mano de obra, maquinaria y
proveedores) de ejemplo, con precios referenciales en CLP.

Es idempotente: si ya existe un recurso con el mismo nombre en la misma
categoría, no se toca. El código (MAT-0001, RH-0001...) se asigna solo.

Uso:
    python -m scripts.seed_materiales
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlmodel import Session, select

from app.core.codigos import siguienteCodigoMaterial
from app.core.db import engine
from app.models.material import CategoriaRecurso, Material

MAT = CategoriaRecurso.MATERIALES
RH = CategoriaRecurso.RECURSO_HUMANO
MAQ = CategoriaRecurso.MAQUINARIA_EQUIPO
PROV = CategoriaRecurso.PROVEEDORES


@dataclass(frozen=True)
class MaterialSeed:
    name: str
    category: CategoriaRecurso
    unit: str
    unit_cost: int
    description: str = ""


SEED_MATERIALES: list[MaterialSeed] = [
    # Materiales
    MaterialSeed("Cemento especial saco 25 kg", MAT, "saco", 6_490),
    MaterialSeed("Arena gruesa", MAT, "m3", 28_000),
    MaterialSeed("Gravilla", MAT, "m3", 30_000),
    MaterialSeed("Hormigón premezclado H25", MAT, "m3", 92_000, "Puesto en obra."),
    MaterialSeed("Acero A630-420H", MAT, "kg", 1_150),
    MaterialSeed("Alambre negro N 18", MAT, "kg", 2_300),
    MaterialSeed("Pino dimensionado 2x4", MAT, "ml", 1_350),
    MaterialSeed("Placa terciada moldaje 18 mm", MAT, "un", 24_900),
    MaterialSeed("Clavos corrientes 4", MAT, "kg", 2_100),
    MaterialSeed("Polietileno 0,2 mm", MAT, "m2", 450),
    MaterialSeed("Kit hormigón estampado", MAT, "m2", 6_500, "Endurecedor, desmoldante y sellador."),
    MaterialSeed("Solerilla tipo C", MAT, "un", 3_800),
    MaterialSeed("Pintura látex interior", MAT, "gl", 18_990),
    MaterialSeed("Cerámica de piso 45x45", MAT, "m2", 9_990),
    MaterialSeed("Adhesivo cerámico saco 25 kg", MAT, "saco", 5_990),
    MaterialSeed("Papel mural rollo", MAT, "rollo", 12_000),
    MaterialSeed("Cable THHN 2,5 mm", MAT, "ml", 520),
    MaterialSeed("Caja y accesorios eléctricos", MAT, "un", 4_500),
    MaterialSeed("Tubería PPR 20 mm", MAT, "ml", 1_800),
    MaterialSeed("Llave de paso 1-2", MAT, "un", 6_500),
    # Recurso humano (hh = hora hombre)
    MaterialSeed("Maestro albañil", RH, "hh", 7_500),
    MaterialSeed("Jornal", RH, "hh", 5_000),
    MaterialSeed("Carpintero", RH, "hh", 7_000),
    MaterialSeed("Enfierrador", RH, "hh", 7_000),
    MaterialSeed("Pintor", RH, "hh", 6_500),
    MaterialSeed("Ceramista", RH, "hh", 7_500),
    MaterialSeed("Electricista", RH, "hh", 8_500),
    MaterialSeed("Gasfíter", RH, "hh", 8_500),
    # Maquinaria y equipo
    MaterialSeed("Betonera 150 lt", MAQ, "día", 18_000),
    MaterialSeed("Placa compactadora", MAQ, "día", 25_000),
    MaterialSeed("Camión tolva 10 m3", MAQ, "viaje", 85_000),
    MaterialSeed("Herramientas menores", MAQ, "gl", 1_000),
    # Proveedores y subcontratos
    MaterialSeed("Instalación de faena subcontrato", PROV, "gl", 650_000,
                 "Bodega, servicios higiénicos y cierre provisorio."),
    MaterialSeed("Botadero autorizado", PROV, "m3", 6_500),
    MaterialSeed("Aseo final subcontrato", PROV, "gl", 180_000),
    MaterialSeed("Topógrafo", PROV, "día", 120_000),
]


def sembrarMateriales(session: Session) -> int:
    """Crea los recursos que falten. Devuelve cuántos creó (sin commit)."""
    existentes = {
        (getattr(m.category, "value", m.category), m.name.casefold())
        for m in session.exec(select(Material)).all()
    }
    creados = 0
    for data in SEED_MATERIALES:
        if (data.category.value, data.name.casefold()) in existentes:
            print(f"  = ya existía {data.name}")
            continue
        material = Material(
            code=siguienteCodigoMaterial(session, data.category),
            name=data.name,
            category=data.category,
            unit=data.unit,
            unit_cost=data.unit_cost,
            description=data.description or None,
        )
        session.add(material)
        session.flush()   # el siguiente código ya "ve" este
        creados += 1
        print(f"  + creado  {material.code:<9} {data.name}")
    return creados


def run() -> int:
    from scripts.seed_apus import verificarTablas

    if not verificarTablas():
        raise SystemExit(
            "La base de datos no tiene las tablas. Ejecuta primero: "
            "python -m scripts.iniciar --solo-verificar"
        )
    print("Sembrando Base de Datos de recursos...")
    with Session(engine) as session:
        creados = sembrarMateriales(session)
        session.commit()
    print(f"OK: Seed de recursos completado ({creados} nuevo(s)).")
    return creados


if __name__ == "__main__":
    run()
