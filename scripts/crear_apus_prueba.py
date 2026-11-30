"""
Crea APU de prueba (APU-TEST-002 ... APU-TEST-012) para probar la paginación.

EN SIMPLE: llena el catálogo con fichas de mentira, cada una con una asignación de recursos de
un solo recurso de prueba. Si un código ya existe, lo salta.
Uso: python -m scripts.crear_apus_prueba
"""
from sqlmodel import Session, select

from app.core.codigos import siguienteCodigoMaterial
from app.core.db import engine
from app.models.apu import APU
from app.models.detalle_apu import DetalleAPU
from app.models.material import CategoriaRecurso, Material

NOMBRE_RECURSO = "Recurso de prueba (paginación)"


def main():
    with Session(engine) as session:
        recurso = session.exec(select(Material).where(Material.name == NOMBRE_RECURSO)).first()
        if recurso is None:
            recurso = Material(
                code=siguienteCodigoMaterial(session, CategoriaRecurso.MATERIALES),
                name=NOMBRE_RECURSO, category=CategoriaRecurso.MATERIALES,
                unit="m3", unit_cost=1000,
            )
            session.add(recurso)
            session.flush()
        apus = []

        for numero in range(2, 13):
            codigo = f"APU-TEST-{numero:03d}"

            existente = session.exec(
                select(APU).where(APU.code == codigo)
            ).first()

            if existente:
                continue

            apus.append(
                APU(
                    code=codigo,
                    name=f"APU de prueba {numero:03d}",
                    unit="m3",
                    category="Pruebas de paginación",
                    description="Registro temporal para probar la paginación.",
                )
            )

        session.add_all(apus)
        session.flush()
        for numero, apu in enumerate(apus, start=2):
            # Costo = 85 + numero unidades del recurso de $1.000
            session.add(DetalleAPU(id_apu=apu.id, id_material=recurso.id, cantidad=85 + numero))
        session.commit()

        print(f"Se crearon {len(apus)} APU de prueba.")


if __name__ == "__main__":
    main()
