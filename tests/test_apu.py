"""APU como asignación de recursos: crear, código automático, código/nombre bloqueados y costo calculado."""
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


def test_crear_apu_abre_su_asignacion(logged_in_client, session):
    response = logged_in_client.post("/apu", data=DATOS_APU, follow_redirects=False)

    apu = session.exec(select(APU)).one()
    assert apu.code == "APU-0001"                 # asignado por el sistema
    assert response.status_code == 303
    assert response.headers["location"] == f"/apu/{apu.id}"
    assert apu.name == "Hormigón H25"
    assert not hasattr(apu, "unit_cost")          # el costo ya no es columna


def test_crear_apu_con_htmx_redirige_a_la_asignacion(logged_in_client, session):
    response = logged_in_client.post("/apu", data=DATOS_APU, headers=HTMX)
    apu = session.exec(select(APU)).one()
    assert response.status_code == 200
    assert response.headers["HX-Redirect"] == f"/apu/{apu.id}"


def test_codigo_se_asigna_correlativo_e_ignora_el_escrito(logged_in_client, session):
    logged_in_client.post("/apu", data={**DATOS_APU, "code": ""}, headers=HTMX)
    # Aunque alguien envíe un código a mano, el sistema asigna el siguiente
    logged_in_client.post("/apu", data={**DATOS_APU, "code": "MANUAL", "name": "Otro"}, headers=HTMX)
    assert sorted(session.exec(select(APU.code)).all()) == ["APU-0001", "APU-0002"]


def test_correlativo_sigue_al_mayor_existente(logged_in_client, session):
    crearApu(session, code="APU-0007")
    crearApu(session, code="OG-001")              # códigos antiguos con otro formato se ignoran
    logged_in_client.post("/apu", data=DATOS_APU, headers=HTMX)
    assert session.exec(select(APU).where(APU.name == DATOS_APU["name"])).one().code == "APU-0008"


def test_formulario_de_creacion_no_pide_codigo(logged_in_client):
    html = logged_in_client.get("/apu/nuevo", headers=HTMX).text
    assert 'name="code"' not in html
    assert "Se asigna al guardar" in html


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


def test_codigo_ya_usado_no_bloquea_la_creacion(logged_in_client, session):
    # Antes un código repetido escrito a mano daba error; ahora se ignora y se asigna otro
    crearApu(session, code="APU-0001")
    response = logged_in_client.post("/apu", data={**DATOS_APU, "code": "apu-0001"}, follow_redirects=False)
    assert response.status_code == 303
    assert sorted(session.exec(select(APU.code)).all()) == ["APU-0001", "APU-0002"]


def test_rechazar_nombre_vacio(logged_in_client):
    response = logged_in_client.post("/apu", data={**DATOS_APU, "name": "   "})
    assert response.status_code == 400
    assert "nombre" in response.text.lower()


def test_listado_muestra_el_costo_de_la_asignacion(logged_in_client, session):
    cemento = crearMaterial(session, "Cemento", 6490)
    jornal = crearMaterial(session, "Jornal", 5000)
    crearApu(session, code="OG-1", asignacion=[(cemento, 0.5), (jornal, 2)])   # 3.245 + 10.000

    html = logged_in_client.get("/apu").text
    assert "$ 13.245" in html
