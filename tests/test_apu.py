"""APU como receta: crear, código automático, código/nombre bloqueados y costo calculado."""
from sqlmodel import select

from app.models.apu import APU
from tests.fabricas import HTMX, crearApu, crearMaterial

DATOS_APU = {
    "code": "APU-001",
    "name": "Hormigón H25",
    "unit": "m3",
    "category": "Obra gruesa",
    "description": "APU de prueba",
}


def test_crear_apu_abre_su_receta(logged_in_client, session):
    response = logged_in_client.post("/apu", data=DATOS_APU, follow_redirects=False)

    apu = session.exec(select(APU).where(APU.code == "APU-001")).one()
    assert response.status_code == 303
    assert response.headers["location"] == f"/apu/{apu.id}"
    assert apu.name == "Hormigón H25"
    assert not hasattr(apu, "unit_cost")          # el costo ya no es columna


def test_crear_apu_con_htmx_redirige_a_la_receta(logged_in_client, session):
    response = logged_in_client.post("/apu", data=DATOS_APU, headers=HTMX)
    apu = session.exec(select(APU)).one()
    assert response.status_code == 200
    assert response.headers["HX-Redirect"] == f"/apu/{apu.id}"


def test_codigo_vacio_se_asigna_correlativo(logged_in_client, session):
    logged_in_client.post("/apu", data={**DATOS_APU, "code": ""}, headers=HTMX)
    logged_in_client.post("/apu", data={**DATOS_APU, "code": " ", "name": "Otro"}, headers=HTMX)
    assert sorted(session.exec(select(APU.code)).all()) == ["APU-0001", "APU-0002"]


def test_editar_no_cambia_codigo_ni_nombre(logged_in_client, session):
    apu = crearApu(session, code="APU-001", name="Hormigón H25")

    response = logged_in_client.post(
        f"/apu/{apu.id}",
        data={"code": "OTRO", "name": "Nombre nuevo", "unit": "m2", "category": "Pavimentos"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    session.refresh(apu)
    assert (apu.code, apu.name) == ("APU-001", "Hormigón H25")   # bloqueados
    assert (apu.unit, apu.category) == ("m2", "Pavimentos")      # editables


def test_formulario_de_edicion_muestra_codigo_y_nombre_bloqueados(logged_in_client, session):
    apu = crearApu(session)
    html = logged_in_client.get(f"/apu/{apu.id}/editar", headers=HTMX).text
    assert 'name="code"' not in html and 'name="name"' not in html
    assert "no se pueden modificar" in html


def test_rechazar_codigo_duplicado_al_crear(logged_in_client, session):
    crearApu(session, code="APU-001")
    response = logged_in_client.post("/apu", data={**DATOS_APU, "code": "apu-001"})
    assert response.status_code == 400
    assert "Ya existe un APU" in response.text


def test_rechazar_nombre_vacio(logged_in_client):
    response = logged_in_client.post("/apu", data={**DATOS_APU, "name": "   "})
    assert response.status_code == 400
    assert "nombre" in response.text.lower()


def test_listado_muestra_el_costo_de_la_receta(logged_in_client, session):
    cemento = crearMaterial(session, "Cemento", 6490)
    jornal = crearMaterial(session, "Jornal", 5000)
    crearApu(session, code="OG-1", receta=[(cemento, 0.5), (jornal, 2)])   # 3.245 + 10.000

    html = logged_in_client.get("/apu").text
    assert "$ 13.245" in html
