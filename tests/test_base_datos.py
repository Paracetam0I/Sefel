"""Base de Datos de recursos: categorías fijas, código correlativo, nombres únicos por
categoría, campos bloqueados al editar y recálculo de presupuestos en elaboración."""
import json

import pytest
from sqlmodel import select

from app.models.material import CategoriaRecurso, Material
from app.models.presupuesto import StatusPresupuestos
from app.models.user import UserRole
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto, loginComo


def datosRecurso(**cambios):
    datos = {"name": "Cemento saco 25 kg", "category": "MATERIALES", "unit": "saco",
             "unit_cost": "6490", "description": ""}
    datos.update(cambios)
    return datos


def test_crear_asigna_codigo_correlativo_por_categoria(logged_in_client, session):
    logged_in_client.post("/base-datos", data=datosRecurso(), headers=HTMX)
    logged_in_client.post("/base-datos", data=datosRecurso(name="Arena"), headers=HTMX)
    logged_in_client.post("/base-datos", data=datosRecurso(name="Jornal", category="RECURSO_HUMANO", unit="hh"), headers=HTMX)

    codigos = dict(session.exec(select(Material.name, Material.code)).all())
    assert codigos == {"Cemento saco 25 kg": "MAT-0001", "Arena": "MAT-0002", "Jornal": "RH-0001"}


def test_crear_responde_la_tabla_y_cierra_el_modal(logged_in_client):
    respuesta = logged_in_client.post("/base-datos", data=datosRecurso(), headers=HTMX)
    assert respuesta.headers["HX-Retarget"] == "#contenido-base-datos"
    assert respuesta.headers["HX-Trigger-After-Settle"] == "cerrar-modal-base-datos"
    assert "MAT-0001" in respuesta.text and "fila-nueva" in respuesta.text


@pytest.mark.parametrize("nombre", ["Cemento saco 25 kg", "cemento SACO 25 KG", "  Cemento saco 25 kg "])
def test_no_permite_nombre_repetido_en_la_misma_categoria(logged_in_client, session, nombre):
    logged_in_client.post("/base-datos", data=datosRecurso(), headers=HTMX)
    respuesta = logged_in_client.post("/base-datos", data=datosRecurso(name=nombre), headers=HTMX)
    assert "No se puede duplicar" in respuesta.text
    assert len(session.exec(select(Material)).all()) == 1


def test_mismo_nombre_en_otra_categoria_si_se_permite(logged_in_client, session):
    logged_in_client.post("/base-datos", data=datosRecurso(name="Topógrafo"), headers=HTMX)
    logged_in_client.post("/base-datos", data=datosRecurso(name="Topógrafo", category="PROVEEDORES"), headers=HTMX)
    assert len(session.exec(select(Material)).all()) == 2


@pytest.mark.parametrize("categoria", ["", "Cliente", "OTRA", "materiales"])
def test_categoria_debe_ser_de_la_lista_fija(logged_in_client, session, categoria):
    respuesta = logged_in_client.post("/base-datos", data=datosRecurso(category=categoria), headers=HTMX)
    assert "Selecciona una categoría de la lista." in respuesta.text
    assert session.exec(select(Material)).first() is None


@pytest.mark.parametrize(("cambios", "mensaje"), [
    ({"unit_cost": "-1"}, "no puede ser negativo"),
    ({"unit_cost": "abc"}, "debe ser un número entero"),
    ({"name": " "}, "El nombre es obligatorio"),
    ({"unit": ""}, "La unidad es obligatoria"),
])
def test_validaciones_al_crear(logged_in_client, cambios, mensaje):
    respuesta = logged_in_client.post("/base-datos", data=datosRecurso(**cambios), headers=HTMX)
    assert mensaje in respuesta.text


def test_editar_no_cambia_codigo_nombre_ni_categoria(logged_in_client, session):
    material = crearMaterial(session, "Cemento", 6490, code="MAT-0001")
    logged_in_client.post(
        f"/base-datos/{material.id}",
        data={"code": "X-1", "name": "Otro nombre", "category": "PROVEEDORES",
              "unit": "bolsa", "unit_cost": "7000", "description": "Nuevo proveedor"},
        headers=HTMX,
    )
    session.refresh(material)
    assert (material.code, material.name, material.category) == ("MAT-0001", "Cemento", CategoriaRecurso.MATERIALES)
    assert (material.unit, material.unit_cost, material.description) == ("bolsa", 7000, "Nuevo proveedor")


def test_formulario_de_edicion_bloquea_codigo_nombre_y_categoria(logged_in_client, session):
    material = crearMaterial(session, "Cemento")
    html = logged_in_client.get(f"/base-datos/{material.id}/editar", headers=HTMX).text
    for campo in ('name="name"', 'name="code"', 'name="category"'):
        assert campo not in html
    assert 'name="unit_cost"' in html


def test_cambiar_costo_recalcula_solo_presupuestos_en_elaboracion(logged_in_client, session, user):
    cemento = crearMaterial(session, "Cemento", 1000)
    apu = crearApu(session, asignacion=[(cemento, 2)])                   # $ 2.000 por m2
    borrador = crearPresupuesto(session, id_usuario=user.id, code="PRE-B")
    aprobado = crearPresupuesto(session, id_usuario=user.id, code="PRE-A", client_name="Otro")
    agregarItem(session, borrador, apu, 10)
    agregarItem(session, aprobado, apu, 10)
    aprobado.status = StatusPresupuestos.APPROVED                    # precios congelados
    session.add(aprobado)
    session.commit()

    respuesta = logged_in_client.post(
        f"/base-datos/{cemento.id}", data={"unit": "saco", "unit_cost": "1500"}, headers=HTMX,
    )

    [[_, mensaje]] = json.loads(respuesta.headers["HX-Trigger"])["notificar"]["mensajes"]
    assert "Se recalcularon 1 presupuesto(s) en elaboración." in mensaje
    session.refresh(borrador)
    session.refresh(aprobado)
    assert borrador.total_cotizado == 30_000     # 10 x 2 x 1.500
    assert aprobado.total_cotizado == 20_000     # congelado


def test_desactivar_y_reactivar(logged_in_client, session):
    material = crearMaterial(session, "Cemento")
    logged_in_client.post(f"/base-datos/{material.id}/estado", headers=HTMX)
    session.refresh(material)
    assert material.is_active is False
    logged_in_client.post(f"/base-datos/{material.id}/estado", headers=HTMX)
    session.refresh(material)
    assert material.is_active is True


def test_filtros_por_categoria_y_texto(logged_in_client, session):
    crearMaterial(session, "Cemento", category=CategoriaRecurso.MATERIALES)
    crearMaterial(session, "Jornal", category=CategoriaRecurso.RECURSO_HUMANO)

    solo_rh = logged_in_client.get("/base-datos?categoria=RECURSO_HUMANO", headers=HTMX).text
    assert "Jornal" in solo_rh and "Cemento" not in solo_rh
    por_texto = logged_in_client.get("/base-datos?q=cem", headers=HTMX).text
    assert "Cemento" in por_texto and "Jornal" not in por_texto


@pytest.mark.parametrize("rol", [UserRole.VIEWER, UserRole.BUDGETS])
def test_roles_sin_acceso_reciben_403(client, session, rol):
    loginComo(client, session, rol)
    assert client.get("/base-datos").status_code == 403
    assert client.post("/base-datos", data=datosRecurso()).status_code == 403
    assert session.exec(select(Material)).first() is None


@pytest.mark.parametrize("rol", [UserRole.MATERIALS, UserRole.BOTH, UserRole.ADMIN])
def test_roles_de_materiales_entran(client, session, rol):
    loginComo(client, session, rol)
    html = client.get("/base-datos").text
    assert "Base de Datos" in html and 'href="/base-datos"' in html


# Recurso humano: formulario propio (cargo y valor por hora hombre / día / mes)
# ==========================================

def test_formulario_cambia_para_recurso_humano(logged_in_client):
    html = logged_in_client.get("/base-datos/nuevo", headers=HTMX).text
    assert "Cargo o especialidad" in html and "Se paga por" in html
    assert 'value="hh"' in html and "Hora hombre (HH)" in html


@pytest.mark.parametrize("unidad", ["hh", "día", "mes"])
def test_recurso_humano_acepta_unidades_de_tiempo(logged_in_client, session, unidad):
    logged_in_client.post("/base-datos", data=datosRecurso(name="Maestro albañil", category="RECURSO_HUMANO", unit=unidad), headers=HTMX)
    assert session.exec(select(Material)).one().unit == unidad


@pytest.mark.parametrize("unidad", ["saco", "m3", "kg"])
def test_recurso_humano_rechaza_unidades_de_material(logged_in_client, session, unidad):
    respuesta = logged_in_client.post("/base-datos", data=datosRecurso(name="Maestro albañil", category="RECURSO_HUMANO", unit=unidad), headers=HTMX)
    assert "Para un recurso humano la unidad debe ser hora hombre (HH), día o mes." in respuesta.text
    assert session.exec(select(Material)).first() is None


def test_editar_recurso_humano_conserva_su_unidad_antigua(logged_in_client, session):
    material = crearMaterial(session, "Jornal", 5000, CategoriaRecurso.RECURSO_HUMANO, "jornada")
    logged_in_client.post(f"/base-datos/{material.id}", data={"unit": "jornada", "unit_cost": "5500"}, headers=HTMX)
    session.refresh(material)
    assert (material.unit, material.unit_cost) == ("jornada", 5500)

    respuesta = logged_in_client.post(f"/base-datos/{material.id}", data={"unit": "saco", "unit_cost": "5500"}, headers=HTMX)
    assert "Para un recurso humano la unidad debe ser" in respuesta.text
    session.refresh(material)
    assert material.unit == "jornada"
