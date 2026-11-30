"""Ítems del presupuesto: se elige un APU (asignación de recursos) y su valor sale de la asignación de recursos."""
import pytest
from sqlmodel import select

from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import StatusPresupuestos
from app.models.user import UserRole
from tests.fabricas import agregarItem, crearApu, crearMaterial, crearPresupuesto, loginComo


@pytest.fixture
def apu(session):
    acero = crearMaterial(session, "Barra acero A630", 2500, unit="kg")
    return crearApu(session, code="APU-001", name="Acero A630", unit="kg", asignacion=[(acero, 1.05)])   # $ 2.625


@pytest.fixture
def apu_inactivo(session):
    perno = crearMaterial(session, "Perno", 3450)
    return crearApu(session, code="APU-002", name="Perno de anclaje", unit="un", asignacion=[(perno, 1)], is_active=False)


@pytest.fixture
def presupuesto(session, user):
    return crearPresupuesto(session, id_usuario=user.id)


def url(presupuesto, resto=""):
    return f"/presupuestos/{presupuesto.id_presupuesto}/items{resto}"


# Búsqueda y ficha del APU
# ==========================================

def test_buscar_devuelve_solo_apus_activos_con_su_valor(logged_in_client, apu, apu_inactivo):
    response = logged_in_client.get("/api/apu/buscar")
    assert response.status_code == 200
    assert "APU-001" in response.text and "$ 2.625" in response.text
    assert "APU-002" not in response.text


def test_buscar_marca_los_apu_sin_asignacion(logged_in_client, session):
    crearApu(session, code="SIN-REC")
    html = logged_in_client.get("/api/apu/buscar?q=sin").text
    assert "Sin recursos asignados" in html and "disabled" in html


def test_buscar_sin_sesion_responde_401(client):
    response = client.get("/api/apu/buscar")
    assert response.status_code == 401
    assert response.json() == {"detail": "No autenticado"}


def test_viewer_no_puede_buscar_apus(logged_in_client, session, user):
    # El rol se cambia DESPUÉS de iniciar sesión: manda la base de datos, no la cookie
    user.role = UserRole.VIEWER
    session.add(user)
    session.commit()
    response = logged_in_client.get("/api/apu/buscar")
    assert response.status_code == 403
    assert response.json() == {"detail": "Sin permiso"}


def test_ficha_muestra_unidad_y_valor_sin_campos_editables(logged_in_client, apu):
    html = logged_in_client.get(f"/api/apu/{apu.id}/autocompletar").text
    assert f'name="id_apu" value="{apu.id}"' in html
    assert "$ 2.625 / kg" in html
    assert 'name="estimated_unit_cost"' not in html and 'name="costo_directo"' not in html


def test_ficha_rechaza_apu_inactivo(logged_in_client, apu_inactivo):
    assert logged_in_client.get(f"/api/apu/{apu_inactivo.id}/autocompletar").status_code == 404


# Agregar
# ==========================================

def test_agregar_item_toma_el_valor_de_la_asignacion(logged_in_client, session, presupuesto, apu):
    # Se intenta colar un valor y subtotal falsos: el servidor los ignora
    response = logged_in_client.post(
        url(presupuesto),
        data={"id_apu": str(apu.id), "cantidad": "3,5", "estimated_unit_cost": "1", "subtotal": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == url(presupuesto)

    item = session.exec(select(DetallePresupuesto)).one()
    assert (item.cantidad, item.unit) == (3.5, "kg")
    assert item.estimated_unit_cost == 2625
    assert item.subtotal == 9188                   # 3,5 x 2.625 = 9.187,5 -> 9.188
    session.refresh(presupuesto)
    assert presupuesto.total_cotizado == 9188


@pytest.mark.parametrize("cantidad", ["0", "-2", "x", ""])
def test_rechaza_cantidad_invalida(logged_in_client, session, presupuesto, apu, cantidad):
    response = logged_in_client.post(url(presupuesto), data={"id_apu": str(apu.id), "cantidad": cantidad})
    assert response.status_code == 400
    assert "La cantidad debe ser un número mayor que 0" in response.text


def test_rechaza_apu_inactivo_o_sin_asignacion(logged_in_client, session, presupuesto, apu_inactivo):
    sin_asignacion = crearApu(session, code="SIN-REC")
    r1 = logged_in_client.post(url(presupuesto), data={"id_apu": str(apu_inactivo.id), "cantidad": "1"})
    r2 = logged_in_client.post(url(presupuesto), data={"id_apu": str(sin_asignacion.id), "cantidad": "1"})
    assert "APU activo" in r1.text
    assert "no tiene recursos asignados" in r2.text
    assert session.exec(select(DetallePresupuesto)).first() is None


def test_agrega_items_a_presupuesto_creado_por_otro_usuario(logged_in_client, session, apu):
    # No hay exclusividad por creador: los roles de edición trabajan sobre todos
    otro = crearPresupuesto(session, id_usuario=999, code="PRE-AJENO")
    response = logged_in_client.post(url(otro), data={"id_apu": str(apu.id), "cantidad": "1"}, follow_redirects=False)
    assert response.status_code == 303
    assert session.exec(select(DetallePresupuesto)).one().id_presupuesto == otro.id_presupuesto


# Editar y quitar
# ==========================================

def test_editar_cantidad_recalcula(logged_in_client, session, presupuesto, apu):
    item = agregarItem(session, presupuesto, apu, 1)
    logged_in_client.post(url(presupuesto, f"/{item.id}"), data={"cantidad": "4", "estimated_unit_cost": "1"})
    session.refresh(item)
    session.refresh(presupuesto)
    assert (item.cantidad, item.estimated_unit_cost, item.subtotal) == (4, 2625, 10_500)
    assert presupuesto.total_cotizado == 10_500


def test_quitar_item_recalcula(logged_in_client, session, presupuesto, apu):
    item = agregarItem(session, presupuesto, apu, 2)
    item_id = item.id
    logged_in_client.post(url(presupuesto, f"/{item_id}/eliminar"))
    # La app borra con su propia sesión: se descarta la copia en memoria de esta
    # sesión de prueba (si no, session.get devolvería el ítem sin consultar la BD)
    session.expire_all()
    assert session.get(DetallePresupuesto, item_id) is None
    assert presupuesto.total_cotizado == 0


@pytest.mark.parametrize("estado", [StatusPresupuestos.APPROVED, StatusPresupuestos.IN_PROGRESS, StatusPresupuestos.FINISHED])
def test_aprobado_en_adelante_no_se_editan_items(logged_in_client, session, presupuesto, apu, estado):
    item = agregarItem(session, presupuesto, apu, 2)
    presupuesto.status = estado
    session.add(presupuesto)
    session.commit()

    agregar = logged_in_client.post(url(presupuesto), data={"id_apu": str(apu.id), "cantidad": "1"})
    logged_in_client.post(url(presupuesto, f"/{item.id}"), data={"cantidad": "9"})
    logged_in_client.post(url(presupuesto, f"/{item.id}/eliminar"))

    assert "congelados" in agregar.text
    session.refresh(item)
    assert item.cantidad == 2
    assert len(session.exec(select(DetallePresupuesto)).all()) == 1
    html = logged_in_client.get(url(presupuesto)).text
    assert 'name="cantidad"' not in html and "Agregar APU" not in html


def test_detalle_responde_tambien_en_la_ruta_antigua(logged_in_client, presupuesto):
    assert logged_in_client.get(url(presupuesto, "/nuevo")).status_code == 200


def test_viewer_recibe_403_en_el_detalle(client, session, presupuesto):
    loginComo(client, session, UserRole.VIEWER)
    assert client.get(url(presupuesto)).status_code == 403
