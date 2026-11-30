"""Control de Seguimiento: valor del APU vs valor real, saldo y vistas por estado."""
import pytest
from sqlmodel import select

from app.core.calculos import calcularSaldo, lineasSeguimiento
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import StatusPresupuestos
from app.models.user import UserRole
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto, loginComo

APROBADO = StatusPresupuestos.APPROVED


@pytest.fixture
def apu(session):
    return crearApu(session, asignacion=[(crearMaterial(session, "Hormigón", 10_000), 1)])


@pytest.fixture
def aprobado(session, user, apu):
    p = crearPresupuesto(session, id_usuario=user.id, code="PRE-APR")
    agregarItem(session, p, apu, 10)            # valor APU 100.000
    p.status = APROBADO
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def item(session, presupuesto) -> DetallePresupuesto:
    return session.exec(
        select(DetallePresupuesto).where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
    ).first()


def test_saldo_es_valor_apu_menos_real():
    assert calcularSaldo(100_000, 80_000) == 20_000
    assert calcularSaldo(100_000, 120_000) == -20_000


def test_guardar_valor_real_actualiza_saldo(logged_in_client, session, aprobado):
    detalle = item(session, aprobado)
    respuesta = logged_in_client.post(
        f"/seguimiento/{aprobado.id_presupuesto}/items/{detalle.id}",
        data={"valor_real": "120000"}, headers=HTMX,
    )
    assert respuesta.status_code == 200
    assert f'id="item-{detalle.id}"' in respuesta.text
    assert 'id="totales-seguimiento"' in respuesta.text and 'hx-swap-oob="true"' in respuesta.text

    session.refresh(aprobado)
    session.refresh(detalle)
    assert detalle.real_subtotal == 120_000
    assert (aprobado.total_cotizado, aprobado.total_real, aprobado.saldo) == (100_000, 120_000, -20_000)
    linea = lineasSeguimiento(session, aprobado)[0]
    assert (linea["saldo"], linea["avance"]) == (-20_000, 120.0)


@pytest.mark.parametrize("valor", ["-1", "abc"])
def test_rechaza_valor_real_invalido(logged_in_client, session, aprobado, valor):
    detalle = item(session, aprobado)
    logged_in_client.post(f"/seguimiento/{aprobado.id_presupuesto}/items/{detalle.id}", data={"valor_real": valor})
    session.refresh(detalle)
    assert detalle.real_subtotal == 0


def test_acepta_monto_con_puntos_de_miles(logged_in_client, session, aprobado):
    detalle = item(session, aprobado)
    logged_in_client.post(f"/seguimiento/{aprobado.id_presupuesto}/items/{detalle.id}", data={"valor_real": "$ 1.250.000"})
    session.refresh(detalle)
    assert detalle.real_subtotal == 1_250_000


def test_valor_real_no_cambia_el_valor_del_apu(logged_in_client, session, aprobado):
    detalle = item(session, aprobado)
    logged_in_client.post(f"/seguimiento/{aprobado.id_presupuesto}/items/{detalle.id}", data={"valor_real": "5"})
    session.refresh(detalle)
    assert (detalle.estimated_unit_cost, detalle.subtotal) == (10_000, 100_000)


def test_en_elaboracion_no_hay_seguimiento(logged_in_client, session, user, apu):
    borrador = crearPresupuesto(session, id_usuario=user.id, code="PRE-BOR")
    agregarItem(session, borrador, apu, 1)
    detalle = item(session, borrador)

    vista = logged_in_client.get(f"/seguimiento/{borrador.id_presupuesto}", follow_redirects=False)
    assert vista.status_code == 303
    logged_in_client.post(f"/seguimiento/{borrador.id_presupuesto}/items/{detalle.id}", data={"valor_real": "9"})
    session.refresh(detalle)
    assert detalle.real_subtotal == 0


def test_lista_separa_por_estado(logged_in_client, session, user, apu):
    for i, estado in enumerate(StatusPresupuestos):
        p = crearPresupuesto(session, id_usuario=user.id, code=f"S-{estado.value}", client_name=f"C{i}")
        agregarItem(session, p, apu, 1)
        p.status = estado
        session.add(p)
    session.commit()

    todos = logged_in_client.get("/seguimiento").text
    assert "S-DRAFT" not in todos                                         # sin seguimiento
    for estado in ("APPROVED", "IN_PROGRESS", "FINISHED"):
        assert f"S-{estado}" in todos
        pestana = logged_in_client.get(f"/seguimiento?estado={estado}", headers=HTMX).text
        assert f"S-{estado}" in pestana
        assert sum(f"S-{e}<" in pestana for e in ("APPROVED", "IN_PROGRESS", "FINISHED")) == 1
    for etiqueta in ("Aprobado (1)", "En ejecución (1)", "Terminado (1)"):
        assert etiqueta in todos


def test_detalle_permite_avanzar_de_estado(logged_in_client, session, aprobado):
    html = logged_in_client.get(f"/seguimiento/{aprobado.id_presupuesto}").text
    assert "→ En ejecución" in html
    respuesta = logged_in_client.post(
        f"/presupuestos/{aprobado.id_presupuesto}/estado",
        data={"nuevo_estado": "IN_PROGRESS", "volver": f"/seguimiento/{aprobado.id_presupuesto}"},
        follow_redirects=False,
    )
    assert respuesta.headers["location"] == f"/seguimiento/{aprobado.id_presupuesto}"
    session.refresh(aprobado)
    assert aprobado.status == StatusPresupuestos.IN_PROGRESS


def test_volver_no_acepta_otros_sitios(logged_in_client, aprobado):
    respuesta = logged_in_client.post(
        f"/presupuestos/{aprobado.id_presupuesto}/estado",
        data={"nuevo_estado": "IN_PROGRESS", "volver": "//malo.example.com"}, follow_redirects=False,
    )
    assert "malo.example.com" not in respuesta.headers.get("location", "")


def test_viewer_ve_pero_no_registra(client, session, aprobado):
    loginComo(client, session, UserRole.VIEWER)
    detalle = item(session, aprobado)
    html = client.get(f"/seguimiento/{aprobado.id_presupuesto}").text
    assert 'name="valor_real"' not in html and "solo permite consultar" in html
    assert client.post(f"/seguimiento/{aprobado.id_presupuesto}/items/{detalle.id}", data={"valor_real": "1"}).status_code == 403


def test_materials_no_entra_a_seguimiento(client, session):
    loginComo(client, session, UserRole.MATERIALS)
    assert client.get("/seguimiento").status_code == 403
