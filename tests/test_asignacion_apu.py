"""Asignación de Materiales y Recursos del APU (DetalleAPU): costo = suma(cantidad x costo unitario), agregar,
cambiar y quitar recursos, CASCADE al borrar el APU y RESTRICT en el recurso."""
import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.calculos import costoApu, costosApus, asignacionApu
from app.models.apu import APU
from app.models.detalle_apu import DetalleAPU
from app.models.material import CategoriaRecurso, Material
from app.models.presupuesto import StatusPresupuestos
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto


@pytest.fixture
def recursos(session):
    return {
        "cemento": crearMaterial(session, "Cemento", 6490),
        "jornal": crearMaterial(session, "Jornal", 5000, CategoriaRecurso.RECURSO_HUMANO, "hh"),
        "betonera": crearMaterial(session, "Betonera", 18000, CategoriaRecurso.MAQUINARIA_EQUIPO, "día"),
    }


# Cálculo
# ==========================================

def test_costo_del_apu_es_la_suma_de_su_asignacion(session, recursos):
    apu = crearApu(session, asignacion=[(recursos["cemento"], 0.35), (recursos["jornal"], 1.5), (recursos["betonera"], 0.05)])
    # 2.271,5 + 7.500 + 900 = 10.671,5 -> se redondea UNA vez al final: 10.672
    assert costoApu(session, apu) == 10_672
    assert costosApus(session) == {apu.id: 10_672}


def test_apu_sin_asignacion_cuesta_cero(session):
    apu = crearApu(session)
    assert costoApu(session, apu) == 0
    assert costosApus(session, [apu.id]) == {}


def test_asignacion_desglosa_por_categoria(session, recursos):
    apu = crearApu(session, asignacion=[(recursos["cemento"], 1), (recursos["jornal"], 1)])
    asignacion = asignacionApu(session, apu)
    assert asignacion["total"] == 11_490
    assert [(c["etiqueta"], c["monto"]) for c in asignacion["por_categoria"]] == [
        ("Materiales", 6490), ("Recurso humano", 5000),
    ]
    assert round(sum(c["porcentaje"] for c in asignacion["por_categoria"])) == 100


def test_cantidades_decimales_sin_error_de_float(session):
    material = crearMaterial(session, "Arena", 3)
    apu = crearApu(session, asignacion=[(material, 0.1)])
    otra = crearApu(session, code="APU-2", asignacion=[(crearMaterial(session, "Agua", 3), 0.2)])
    # 0,1 x 3 = 0,3 y 0,2 x 3 = 0,6 -> 0 y 1 (0,5 sube); sin arrastrar 0,30000000000000004
    assert costoApu(session, apu) == 0 and costoApu(session, otra) == 1


# Pantalla y endpoints
# ==========================================

def test_pagina_de_asignacion_muestra_recursos_y_total(logged_in_client, session, recursos):
    apu = crearApu(session, asignacion=[(recursos["cemento"], 2)])
    html = logged_in_client.get(f"/apu/{apu.id}").text
    assert "Cemento" in html and "$ 12.980" in html
    assert 'id="asignacion-apu"' in html


def test_agregar_recurso_recalcula_el_total(logged_in_client, session, recursos):
    apu = crearApu(session)
    respuesta = logged_in_client.post(
        f"/apu/{apu.id}/recursos",
        data={"id_material": str(recursos["jornal"].id), "cantidad": "0,5"}, headers=HTMX,
    )
    assert respuesta.status_code == 200
    assert "$ 2.500" in respuesta.text                       # fragmento de la asignación de recursos
    linea = session.exec(select(DetalleAPU)).one()
    assert (linea.id_material, linea.cantidad) == (recursos["jornal"].id, 0.5)


@pytest.mark.parametrize("cantidad", ["0", "-1", "abc", ""])
def test_rechaza_cantidad_invalida(logged_in_client, session, recursos, cantidad):
    apu = crearApu(session)
    respuesta = logged_in_client.post(
        f"/apu/{apu.id}/recursos",
        data={"id_material": str(recursos["cemento"].id), "cantidad": cantidad}, headers=HTMX,
    )
    assert "La cantidad debe ser un número mayor que 0" in respuesta.text
    assert session.exec(select(DetalleAPU)).first() is None


def test_no_agrega_recurso_inactivo_ni_repetido(logged_in_client, session, recursos):
    inactivo = crearMaterial(session, "Viejo", is_active=False)
    apu = crearApu(session, asignacion=[(recursos["cemento"], 1)])

    r1 = logged_in_client.post(f"/apu/{apu.id}/recursos", data={"id_material": str(inactivo.id), "cantidad": "1"}, headers=HTMX)
    r2 = logged_in_client.post(f"/apu/{apu.id}/recursos", data={"id_material": str(recursos["cemento"].id), "cantidad": "1"}, headers=HTMX)

    assert "Selecciona un recurso activo" in r1.text
    assert "ya está en la asignación de recursos" in r2.text
    assert len(session.exec(select(DetalleAPU)).all()) == 1


def test_cambiar_cantidad_y_quitar_recurso(logged_in_client, session, recursos):
    apu = crearApu(session, asignacion=[(recursos["cemento"], 1), (recursos["jornal"], 1)])
    linea_cemento, linea_jornal = session.exec(select(DetalleAPU).order_by(DetalleAPU.id)).all()

    logged_in_client.post(f"/apu/{apu.id}/recursos/{linea_cemento.id}", data={"cantidad": "3"}, headers=HTMX)
    assert costoApu(session, apu) == 3 * 6490 + 5000

    logged_in_client.post(f"/apu/{apu.id}/recursos/{linea_jornal.id}/eliminar", headers=HTMX)
    assert costoApu(session, apu) == 3 * 6490


def test_no_toca_lineas_de_otro_apu(logged_in_client, session, recursos):
    propio = crearApu(session, code="A-1")
    ajeno = crearApu(session, code="A-2", asignacion=[(recursos["cemento"], 1)])
    linea = session.exec(select(DetalleAPU).where(DetalleAPU.id_apu == ajeno.id)).one()

    respuesta = logged_in_client.post(f"/apu/{propio.id}/recursos/{linea.id}/eliminar", headers=HTMX)
    assert "ya no existe" in respuesta.text
    assert session.get(DetalleAPU, linea.id) is not None


def test_buscador_excluye_inactivos_y_los_ya_incluidos(logged_in_client, session, recursos):
    crearMaterial(session, "Cemento viejo", is_active=False)
    apu = crearApu(session, asignacion=[(recursos["cemento"], 1)])
    html = logged_in_client.get(f"/api/materiales/buscar?q=&apu_id={apu.id}").text
    assert "Jornal" in html and "Betonera" in html
    assert "Cemento" not in html


def test_cambiar_asignacion_recalcula_borradores_y_respeta_aprobados(logged_in_client, session, user, recursos):
    apu = crearApu(session, asignacion=[(recursos["jornal"], 1)])                 # $ 5.000
    borrador = crearPresupuesto(session, id_usuario=user.id, code="PRE-B")
    aprobado = crearPresupuesto(session, id_usuario=user.id, code="PRE-A", client_name="Otro")
    agregarItem(session, borrador, apu, 2)
    agregarItem(session, aprobado, apu, 2)
    aprobado.status = StatusPresupuestos.APPROVED
    session.add(aprobado)
    session.commit()

    logged_in_client.post(
        f"/apu/{apu.id}/recursos",
        data={"id_material": str(recursos["cemento"].id), "cantidad": "1"}, headers=HTMX,
    )

    session.refresh(borrador)
    session.refresh(aprobado)
    assert borrador.total_cotizado == 2 * (5000 + 6490)
    assert aprobado.total_cotizado == 2 * 5000


# Integridad en la base de datos (FK activas, como en la app)
# ==========================================

@pytest.fixture
def bd_con_fk():
    motor = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(motor, "connect")
    def _fk(conexion, _):
        conexion.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(motor)
    with Session(motor) as s:
        yield s
    motor.dispose()


def test_borrar_un_apu_borra_su_asignacion_en_cascada(bd_con_fk):
    s = bd_con_fk
    material = Material(code="M-1", name="Cemento", category=CategoriaRecurso.MATERIALES, unit="saco", unit_cost=1)
    apu = APU(code="A-1", name="Radier", unit="m2")
    s.add_all([material, apu])
    s.commit()
    s.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=1))
    s.commit()

    s.delete(apu)
    s.commit()
    assert s.exec(select(DetalleAPU)).first() is None
    assert s.get(Material, material.id) is not None


def test_no_se_puede_borrar_un_recurso_usado_en_una_asignacion(bd_con_fk):
    s = bd_con_fk
    material = Material(code="M-1", name="Cemento", category=CategoriaRecurso.MATERIALES, unit="saco", unit_cost=1)
    apu = APU(code="A-1", name="Radier", unit="m2")
    s.add_all([material, apu])
    s.commit()
    s.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=1))
    s.commit()

    material_id = material.id          # leer el id ANTES de soltar los objetos de la sesión
    s.expunge_all()
    with pytest.raises(IntegrityError):
        s.execute(Material.__table__.delete().where(Material.__table__.c.id == material_id))
        s.commit()
