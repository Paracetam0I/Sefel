"""Asignación de Materiales y Recursos, recurso nuevo desde el APU, "Guardar y salir",
costo real con lápiz, diferencia estimado vs. real y creación sin ingreso estimado."""
import pytest
from sqlmodel import select

from app.core.calculos import diferenciaCostos, resumenCostos
from app.models.detalle_apu import DetalleAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.material import CategoriaRecurso, Material
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto


# 1. Nomenclatura
# ==========================================

def test_pantalla_del_apu_usa_asignacion_de_materiales_y_recursos(logged_in_client, session):
    apu = crearApu(session, code="APU-0001")
    html = logged_in_client.get(f"/apu/{apu.id}").text
    assert "Asignación de Materiales y Recursos" in html
    assert "receta" not in html.lower()
    assert 'id="asignacion-apu"' in html


def test_listado_de_apu_no_habla_de_recetas(logged_in_client, session):
    crearApu(session, code="APU-0001")
    assert "receta" not in logged_in_client.get("/apu").text.lower()


# 2. Recurso nuevo sin ir a la Base de Datos
# ==========================================

def datosRecurso(**cambios):
    datos = {"name": "Malla raschel", "category": "MATERIALES", "unit": "m2", "unit_cost": "1200", "cantidad": "1,1"}
    datos.update(cambios)
    return datos


def test_pantalla_del_apu_ofrece_crear_recurso_nuevo(logged_in_client, session):
    apu = crearApu(session, code="APU-0001")
    html = logged_in_client.get(f"/apu/{apu.id}").text
    assert "Otro / Crear nuevo recurso" in html
    assert f'hx-post="/apu/{apu.id}/recursos/nuevo"' in html
    for campo in ("name", "category", "unit", "unit_cost", "cantidad"):
        assert f'name="{campo}"' in html


def test_crear_recurso_desde_el_apu_lo_guarda_y_lo_agrega(logged_in_client, session):
    apu = crearApu(session, code="APU-0001")
    r = logged_in_client.post(f"/apu/{apu.id}/recursos/nuevo", data=datosRecurso(), headers=HTMX)

    assert r.status_code == 200
    assert "recurso-creado" in r.headers["HX-Trigger"]          # Alpine cierra el pop-up
    assert "Malla raschel" in r.text                            # la tabla ya lo muestra
    material = session.exec(select(Material).where(Material.name == "Malla raschel")).one()
    assert material.code == "MAT-0001"                          # código automático
    assert (material.unit, material.unit_cost) == ("m2", 1200)
    linea = session.exec(select(DetalleAPU).where(DetalleAPU.id_apu == apu.id)).one()
    assert (linea.id_material, linea.cantidad) == (material.id, 1.1)


def test_ruta_nuevo_no_se_confunde_con_una_linea(logged_in_client, session):
    apu = crearApu(session, code="APU-0001")
    r = logged_in_client.post(f"/apu/{apu.id}/recursos/nuevo", data=datosRecurso(), headers=HTMX)
    assert r.status_code == 200 and "La línea" not in r.text


@pytest.mark.parametrize(("cambios", "mensaje"), [
    ({"cantidad": ""}, "La cantidad debe ser un número mayor que 0"),
    ({"name": ""}, "El nombre es obligatorio"),
    ({"unit_cost": "-5"}, "El costo unitario no puede ser negativo"),
    ({"category": "INVENTADA"}, "Selecciona una categoría de la lista"),
])
def test_error_al_crear_recurso_se_muestra_en_el_popup_y_no_guarda(logged_in_client, session, cambios, mensaje):
    apu = crearApu(session, code="APU-0001")
    r = logged_in_client.post(f"/apu/{apu.id}/recursos/nuevo", data=datosRecurso(**cambios), headers=HTMX)
    assert r.headers["HX-Retarget"] == "#error-recurso-nuevo"
    assert mensaje in r.text
    assert session.exec(select(Material)).first() is None       # ni recurso suelto
    assert session.exec(select(DetalleAPU)).first() is None


def test_recurso_repetido_en_la_categoria_no_se_duplica(logged_in_client, session):
    crearMaterial(session, "Malla raschel", category=CategoriaRecurso.MATERIALES)
    apu = crearApu(session, code="APU-0001")
    r = logged_in_client.post(f"/apu/{apu.id}/recursos/nuevo", data=datosRecurso(), headers=HTMX)
    assert "Ya existe el recurso" in r.text
    assert len(session.exec(select(Material)).all()) == 1


def test_base_de_datos_sigue_creando_recursos_igual(logged_in_client, session):
    # crearRecurso() se extrajo del router de Base de Datos: debe seguir funcionando
    r = logged_in_client.post("/base-datos", data={"name": "Arena", "category": "MATERIALES", "unit": "m3", "unit_cost": "100"}, headers=HTMX)
    assert r.status_code == 200
    assert session.exec(select(Material)).one().code == "MAT-0001"


# 3. Selección de APU clara y "Guardar y salir"
# ==========================================

@pytest.fixture
def apu_con_costo(session):
    return crearApu(session, code="APU-0001", asignacion=[(crearMaterial(session, "Acero", 1000), 2)])   # $ 2.000


@pytest.fixture
def presupuesto(session, user):
    return crearPresupuesto(session, id_usuario=user.id)


def test_panel_explica_como_seleccionar_un_apu(logged_in_client, presupuesto):
    for url in (f"/presupuestos/{presupuesto.id_presupuesto}/items",
                f"/presupuestos/{presupuesto.id_presupuesto}/editar"):
        html = logged_in_client.get(url, headers=HTMX if url.endswith("editar") else None).text
        assert "Selecciona un APU (Asignación de Materiales y Recursos) para agregarlo al presupuesto" in html
    detalle = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/items").text
    assert "Guardar y salir" in detalle


def test_en_el_modal_guardar_cambios_esta_al_final_del_popup(logged_in_client, presupuesto):
    html = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/editar", headers=HTMX).text
    assert 'id="form-presupuesto"' in html
    # Un solo par de botones, DESPUÉS de la selección y la tabla de APU, fijo abajo (sticky)
    assert html.count(">Cancelar</button>") == 1
    assert html.count("Guardar cambios\n    </button>") == 1
    assert "Guardar y salir" not in html
    pie = html.index('form="form-presupuesto" class="btn btn-primary"')
    assert pie > html.index("APU del presupuesto") > html.index("Selecciona un APU")
    assert "sticky bottom-0" in html[html.rindex("<div", 0, pie):pie]


def test_formulario_de_creacion_mantiene_sus_botones(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert "Crear presupuesto" in html and "sticky bottom-0" not in html


# Resaltado amarillo sutil (como una fila nueva)
# ==========================================

def test_apu_seleccionado_se_resalta(logged_in_client, apu_con_costo):
    html = logged_in_client.get(f"/api/apu/{apu_con_costo.id}/autocompletar").text
    assert 'class="resaltado-nuevo ' in html


def test_apu_recien_agregado_se_resalta_en_la_tabla(logged_in_client, session, presupuesto, apu_con_costo):
    r = logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}/items",
                              data={"id_apu": str(apu_con_costo.id), "cantidad": "1", "vista": "modal"}, headers=HTMX)
    item = session.exec(select(DetallePresupuesto)).one()
    assert f'<tr id="item-{item.id}" class="hover:bg-gray-50/70 fila-nueva">' in r.text


def test_css_compilado_incluye_el_resaltado():
    from pathlib import Path
    css = Path("app/static/css/output.css").read_text()
    assert ".resaltado-nuevo{" in css and "resaltar-fila" in css


def test_guardar_y_salir_sin_apu_vuelve_al_listado(logged_in_client, session, presupuesto):
    r = logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}/items",
                              data={"salir": "1", "id_apu": "", "cantidad": "1"}, headers=HTMX)
    assert r.headers["HX-Redirect"] == "/presupuestos"
    assert session.exec(select(DetallePresupuesto)).first() is None


def test_guardar_y_salir_con_apu_lo_agrega_y_vuelve(logged_in_client, session, presupuesto, apu_con_costo):
    r = logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}/items",
                              data={"salir": "1", "id_apu": str(apu_con_costo.id), "cantidad": "3"},
                              follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/presupuestos"
    assert session.exec(select(DetallePresupuesto)).one().subtotal == 6000


def test_guardar_y_salir_con_error_no_sale(logged_in_client, session, presupuesto, apu_con_costo):
    r = logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}/items",
                              data={"salir": "1", "id_apu": str(apu_con_costo.id), "cantidad": "0", "vista": "modal"},
                              headers=HTMX)
    assert "HX-Redirect" not in r.headers
    assert "La cantidad debe ser un número mayor que 0" in r.text


# 4 y 6. Seguimiento: lápiz para el costo real y diferencia
# ==========================================

def test_diferencia_de_costos():
    assert diferenciaCostos(100_000, 120_000) == {
        "estimado": 100_000, "real": 120_000, "diferencia": -20_000, "avance": 120.0, "estado": "sobrecosto",
    }
    assert diferenciaCostos(100_000, 40_000)["estado"] == "ahorro"
    assert diferenciaCostos(0, 0) == {"estimado": 0, "real": 0, "diferencia": 0, "avance": None, "estado": "igual"}


@pytest.fixture
def aprobado(session, user, apu_con_costo):
    # En elaboración se toma el costo vigente del APU; al aprobar queda congelado
    p = crearPresupuesto(session, id_usuario=user.id, code="PRE-APR")
    item = agregarItem(session, p, apu_con_costo, 5)   # estimado $ 10.000
    p.status = StatusPresupuestos.APPROVED
    session.add(p)
    session.commit()
    assert item.subtotal == 10_000
    return p, item


def test_seguimiento_muestra_lapiz_y_columnas_de_costos(logged_in_client, aprobado):
    p, item = aprobado
    html = logged_in_client.get(f"/seguimiento/{p.id_presupuesto}").text
    assert f'aria-label="Editar costo real de APU-0001"' in html
    for texto in ("Costo estimado", "Costo real", "Diferencia"):
        assert texto in html
    assert 'id="categorias-seguimiento"' in html


def test_guardar_costo_real_actualiza_fila_totales_y_categorias(logged_in_client, session, aprobado):
    p, item = aprobado
    r = logged_in_client.post(f"/seguimiento/{p.id_presupuesto}/items/{item.id}",
                              data={"valor_real": "12000"}, headers=HTMX)
    assert f'id="item-{item.id}"' in r.text
    assert 'id="totales-seguimiento"' in r.text and 'id="categorias-seguimiento"' in r.text
    assert r.text.count('hx-swap-oob="true"') == 2
    assert "$ -2.000" in r.text                                  # diferencia = 10.000 − 12.000
    session.refresh(p)
    assert resumenCostos(p) == diferenciaCostos(10_000, 12_000)


def test_costo_real_invalido_deja_la_edicion_abierta_con_el_error(logged_in_client, session, aprobado):
    p, item = aprobado
    r = logged_in_client.post(f"/seguimiento/{p.id_presupuesto}/items/{item.id}",
                              data={"valor_real": "-1"}, headers=HTMX)
    assert "editando: true" in r.text
    assert "El valor real debe ser un monto entero" in r.text


def test_detalle_de_presupuesto_aprobado_muestra_real_y_diferencia(logged_in_client, session, aprobado):
    p, item = aprobado
    logged_in_client.post(f"/seguimiento/{p.id_presupuesto}/items/{item.id}", data={"valor_real": "4000"}, headers=HTMX)
    html = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/items").text
    assert "Diferencia" in html and "Costo real" in html
    assert "$ 6.000" in html                                     # 10.000 − 4.000


# 5. Crear sin ingreso estimado
# ==========================================

def test_formulario_de_creacion_no_pide_ingreso_estimado(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert 'name="estimate_income"' not in html


def test_crear_presupuesto_sin_ingreso_estimado(logged_in_client, session):
    r = logged_in_client.post("/presupuestos", headers=HTMX, data={
        "client_name": "Cliente", "crear_cliente": "1", "start_date": "2026-03-01",
        "end_date": "2026-04-01", "description": "Obra",
    })
    assert r.headers.get("HX-Retarget") == "#contenido-presupuesto"
    assert session.exec(select(Presupuesto)).one().estimate_income == 0


def test_editar_permite_ingreso_estimado_opcional(logged_in_client, session, presupuesto):
    html = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/editar", headers=HTMX).text
    assert 'name="estimate_income"' in html and "(opcional)" in html
    logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}", headers=HTMX, data={
        "estimate_income": "", "start_date": "2026-03-01", "end_date": "2026-04-01",
    })
    session.refresh(presupuesto)
    assert presupuesto.estimate_income == 0
