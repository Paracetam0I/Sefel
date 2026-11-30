"""Categoría de APU con desplegable + "Otro…" y APU agregados desde la edición del presupuesto."""
import pytest
from sqlmodel import select

from app.models.apu import APU
from app.models.categoria_apu import CATEGORIAS_BASE, CategoriaAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import StatusPresupuestos
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto

DATOS_APU = {"name": "Radier", "unit": "m2", "category": "Obra gruesa"}


# Categorías
# ==========================================

def test_formulario_muestra_desplegable_con_base_y_opcion_otro(logged_in_client):
    html = logged_in_client.get("/apu/nuevo", headers=HTMX).text
    assert '<select id="category" name="category"' in html
    for categoria in CATEGORIAS_BASE:
        assert f'<option value="{categoria}"' in html
    assert '<option value="otro">Otro…</option>' in html


def test_desplegable_incluye_categorias_agregadas_y_las_de_apu_antiguos(logged_in_client, session):
    session.add(CategoriaAPU(nombre="Obras exteriores"))
    session.commit()
    crearApu(session, code="VIEJO", category="Paisajismo")      # categoría de datos antiguos
    html = logged_in_client.get("/apu/nuevo", headers=HTMX).text
    assert '<option value="Obras exteriores"' in html
    assert '<option value="Paisajismo"' in html


def test_agregar_categoria_la_guarda_y_la_devuelve(logged_in_client, session):
    r = logged_in_client.post("/apu/categorias", data={"nombre": "  Obras exteriores "})
    assert r.status_code == 200
    assert r.json() == {"nombre": "Obras exteriores", "nueva": True}
    assert session.exec(select(CategoriaAPU.nombre)).all() == ["Obras exteriores"]


@pytest.mark.parametrize("nombre", ["obra GRUESA", "Obra gruesa"])
def test_agregar_categoria_existente_no_la_duplica(logged_in_client, session, nombre):
    r = logged_in_client.post("/apu/categorias", data={"nombre": nombre})
    assert r.json() == {"nombre": "Obra gruesa", "nueva": False}
    assert session.exec(select(CategoriaAPU)).first() is None


@pytest.mark.parametrize(("nombre", "mensaje"), [
    ("", "Escribe el nombre de la categoría."),
    ("   ", "Escribe el nombre de la categoría."),
    ("Obra #2", "La categoría tiene caracteres no permitidos"),
    ("A" * 101, "no puede superar los 100 caracteres"),
])
def test_agregar_categoria_invalida(logged_in_client, session, nombre, mensaje):
    r = logged_in_client.post("/apu/categorias", data={"nombre": nombre})
    assert r.status_code == 400
    assert mensaje in r.json()["error"]
    assert session.exec(select(CategoriaAPU)).first() is None


def test_ruta_de_categorias_no_choca_con_editar_apu(logged_in_client, session):
    # POST /apu/categorias debe llegar a su ruta, no a POST /apu/{apu_id}
    r = logged_in_client.post("/apu/categorias", data={"nombre": "Demoliciones"})
    assert r.status_code == 200 and r.json()["nombre"] == "Demoliciones"


def test_crear_apu_con_categoria_fuera_de_la_lista_se_rechaza(logged_in_client, session):
    r = logged_in_client.post("/apu", data={**DATOS_APU, "category": "Inventada"}, headers=HTMX)
    assert "Elige una categoría de la lista" in r.text
    assert session.exec(select(APU)).first() is None


def test_crear_apu_con_otro_sin_completar_se_rechaza(logged_in_client, session):
    # Sin JavaScript el <select> podría enviar "otro" tal cual
    r = logged_in_client.post("/apu", data={**DATOS_APU, "category": "otro"}, headers=HTMX)
    assert "Elige una categoría de la lista" in r.text


def test_crear_apu_con_categoria_agregada_usa_su_forma_guardada(logged_in_client, session):
    logged_in_client.post("/apu/categorias", data={"nombre": "Obras exteriores"})
    logged_in_client.post("/apu", data={**DATOS_APU, "category": "obras EXTERIORES"}, headers=HTMX)
    apu = session.exec(select(APU)).one()
    assert (apu.code, apu.category) == ("APU-0001", "Obras exteriores")


def test_crear_apu_sin_categoria_es_valido(logged_in_client, session):
    logged_in_client.post("/apu", data={**DATOS_APU, "category": ""}, headers=HTMX)
    assert session.exec(select(APU)).one().category is None


def test_editar_apu_valida_la_categoria(logged_in_client, session):
    apu = crearApu(session, code="APU-0001", category="Obra gruesa")
    r = logged_in_client.post(f"/apu/{apu.id}", data={"unit": "m2", "category": "Inventada"}, headers=HTMX)
    assert "Elige una categoría de la lista" in r.text
    session.refresh(apu)
    assert apu.category == "Obra gruesa"


# APU en la edición del presupuesto
# ==========================================

@pytest.fixture
def apu(session):
    return crearApu(session, code="APU-0001", name="Acero", unit="kg",
                    asignacion=[(crearMaterial(session, "Barra", 2500, unit="kg"), 1.05)])   # $ 2.625


@pytest.fixture
def presupuesto(session, user):
    return crearPresupuesto(session, id_usuario=user.id)


def test_modal_de_edicion_muestra_el_panel_para_agregar_apu(logged_in_client, presupuesto):
    html = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/editar", headers=HTMX).text
    assert 'id="items-presupuesto"' in html
    assert "Agregar APU" in html and 'hx-get="/api/apu/buscar"' in html
    assert f'hx-post="/presupuestos/{presupuesto.id_presupuesto}/items"' in html
    assert '"vista": "modal"' in html


def test_modal_de_presupuesto_aprobado_no_permite_agregar(logged_in_client, session, user, apu):
    p = crearPresupuesto(session, id_usuario=user.id, status=StatusPresupuestos.APPROVED, code="PRE-APR")
    agregarItem(session, p, apu, 1)
    html = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/editar", headers=HTMX).text
    assert "APU del presupuesto" in html and "APU-0001" in html
    assert "Agregar APU" not in html


def test_agregar_desde_el_modal_responde_el_panel_actualizado(logged_in_client, session, presupuesto, apu):
    r = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/items",
        data={"id_apu": str(apu.id), "cantidad": "2", "vista": "modal"}, headers=HTMX,
    )
    assert r.status_code == 200
    assert 'id="items-presupuesto"' in r.text
    assert "APU APU-0001 agregado" in r.text and "$ 5.250" in r.text
    assert 'id="totales-presupuesto"' not in r.text           # el modal no tiene tarjetas de totales
    assert r.headers["HX-Trigger"] == "recargar-presupuestos"  # el listado de atrás se actualiza
    item = session.exec(select(DetallePresupuesto)).one()
    assert (item.cantidad, item.subtotal) == (2, 5250)


def test_agregar_desde_el_detalle_actualiza_tambien_los_totales(logged_in_client, presupuesto, apu):
    r = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/items",
        data={"id_apu": str(apu.id), "cantidad": "1", "vista": "detalle"}, headers=HTMX,
    )
    assert 'id="totales-presupuesto" hx-swap-oob="true"' in r.text


def test_error_al_agregar_con_htmx_se_muestra_en_el_panel(logged_in_client, session, presupuesto, apu):
    r = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/items",
        data={"id_apu": str(apu.id), "cantidad": "", "vista": "modal"}, headers=HTMX,
    )
    assert r.status_code == 200                                # HTMX solo inserta respuestas 2xx
    assert "La cantidad debe ser un número mayor que 0" in r.text
    assert session.exec(select(DetallePresupuesto)).first() is None


def test_cambiar_y_quitar_con_htmx_responden_el_panel(logged_in_client, session, presupuesto, apu):
    item = agregarItem(session, presupuesto, apu, 1)
    item_id = item.id
    base = f"/presupuestos/{presupuesto.id_presupuesto}/items/{item_id}"

    r1 = logged_in_client.post(base, data={"cantidad": "4", "vista": "modal"}, headers=HTMX)
    assert "Ítem actualizado" in r1.text and "$ 10.500" in r1.text

    r2 = logged_in_client.post(f"{base}/eliminar", data={"vista": "modal"}, headers=HTMX)
    assert "Ítem quitado" in r2.text and "Todavía no hay APU" in r2.text
    session.expire_all()
    assert session.get(DetallePresupuesto, item_id) is None


def test_cambiar_cantidad_vacia_se_rechaza(logged_in_client, session, presupuesto, apu):
    item = agregarItem(session, presupuesto, apu, 3)
    r = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/items/{item.id}",
        data={"cantidad": "", "vista": "modal"}, headers=HTMX,
    )
    assert "La cantidad debe ser un número mayor que 0" in r.text
    session.refresh(item)
    assert item.cantidad == 3
