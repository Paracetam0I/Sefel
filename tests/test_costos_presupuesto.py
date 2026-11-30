"""Costos del presupuesto: costo directo (APU), indirectos (GG), porcentajes,
estados (ciclo de vida) y congelamiento de precios al aprobar (RN-06)."""
import json

import pytest

from app.core.calculos import calcularMontos, recalcularPresupuesto
from app.models.presupuesto import StatusPresupuestos
from app.models.user import UserRole
from tests.fabricas import HTMX, agregarItem, crearApu, crearMaterial, crearPresupuesto

APROBADO = StatusPresupuestos.APPROVED
EN_EJECUCION = StatusPresupuestos.IN_PROGRESS
TERMINADO = StatusPresupuestos.FINISHED


@pytest.fixture
def presupuesto(session, user):
    return crearPresupuesto(session, id_usuario=user.id)


@pytest.fixture
def cemento(session):
    return crearMaterial(session, "Cemento", 1000)


@pytest.fixture
def apu(session, cemento):
    return crearApu(session, asignacion=[(cemento, 2)])     # $ 2.000


def cambiarEstado(client, presupuesto, estado, **extra):
    return client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/estado",
        data={"nuevo_estado": getattr(estado, "value", estado), **extra}, headers=HTMX,
    )


def mensajes(respuesta) -> list[str]:
    return [m for _, m in json.loads(respuesta.headers.get("HX-Trigger") or "{}").get("notificar", {}).get("mensajes", [])]


# Cálculo puro
# ==========================================

def test_calcular_montos_reproduce_la_cotizacion_de_referencia():
    # Valores de ejemplo-pdf.png: GG 12%, utilidad 15%, IVA 19%
    montos = calcularMontos(17_930_895, 12, 19, 15)
    assert montos["monto_gastos_generales"] == 2_151_707        # 12% del costo directo
    assert montos["monto_utilidad"] == 2_689_634                # 15% del costo directo
    assert montos["monto_costo_neto"] == 22_772_236             # CD + GG + utilidad
    assert montos["monto_iva"] == 4_326_725                     # 19% del neto
    assert montos["monto_total"] == 27_098_961                  # neto + IVA


def test_calcular_montos_iva_sobre_precio_neto_acordado():
    montos = calcularMontos(1_000_000, 10, 19, 15, costo_neto=2_000_000)
    assert montos["monto_costo_neto"] == 1_250_000              # el calculado se conserva
    assert montos["monto_iva"] == 380_000                       # 19% del neto acordado
    assert montos["monto_total"] == 2_380_000


def test_calcular_montos_redondea_y_cuadra_el_desglose():
    montos = calcularMontos(333, 12.5, 19, 7.25)
    neto = 333 + montos["monto_gastos_generales"] + montos["monto_utilidad"]
    assert montos["monto_costo_neto"] == neto
    assert montos["monto_total"] == neto + montos["monto_iva"]


def test_costo_directo_es_la_suma_de_los_apu_y_el_indirecto_los_gg(session, presupuesto, apu):
    presupuesto.pct_gastos_generales = 10
    agregarItem(session, presupuesto, apu, 5)
    assert presupuesto.base_calculo == presupuesto.total_cotizado == 10_000
    assert presupuesto.costo_indirecto == presupuesto.monto_gastos_generales == 1_000


# Congelamiento de precios
# ==========================================

def test_en_elaboracion_sigue_el_precio_de_la_asignacion(session, presupuesto, apu, cemento):
    agregarItem(session, presupuesto, apu, 10)
    cemento.unit_cost = 1500
    session.add(cemento)
    session.commit()
    recalcularPresupuesto(session, presupuesto)
    assert presupuesto.total_cotizado == 30_000


def test_aprobado_conserva_el_precio_aunque_cambie_la_asignacion(logged_in_client, session, presupuesto, apu, cemento):
    agregarItem(session, presupuesto, apu, 10)
    cambiarEstado(logged_in_client, presupuesto, APROBADO)

    cemento.unit_cost = 9999
    session.add(cemento)
    session.commit()
    session.refresh(presupuesto)
    recalcularPresupuesto(session, presupuesto)
    assert presupuesto.status == APROBADO
    assert presupuesto.total_cotizado == 20_000


def test_aprobar_toma_los_precios_vigentes_justo_antes_de_congelar(logged_in_client, session, presupuesto, apu, cemento):
    agregarItem(session, presupuesto, apu, 10)         # 20.000
    cemento.unit_cost = 1200                           # cambio sin recalcular
    session.add(cemento)
    session.commit()

    cambiarEstado(logged_in_client, presupuesto, APROBADO)
    session.refresh(presupuesto)
    assert presupuesto.total_cotizado == 24_000


def test_volver_a_elaboracion_descongela(logged_in_client, session, presupuesto, apu, cemento):
    agregarItem(session, presupuesto, apu, 10)
    cambiarEstado(logged_in_client, presupuesto, APROBADO)
    cemento.unit_cost = 3000
    session.add(cemento)
    session.commit()

    cambiarEstado(logged_in_client, presupuesto, StatusPresupuestos.DRAFT)
    session.refresh(presupuesto)
    assert presupuesto.total_cotizado == 60_000


# Estados
# ==========================================

def test_ciclo_de_vida_completo(logged_in_client, session, presupuesto, apu):
    agregarItem(session, presupuesto, apu, 1)
    for estado in (APROBADO, EN_EJECUCION, TERMINADO):
        cambiarEstado(logged_in_client, presupuesto, estado)
        session.refresh(presupuesto)
        assert presupuesto.status == estado


@pytest.mark.parametrize(("desde", "hacia"), [
    (StatusPresupuestos.DRAFT, EN_EJECUCION),
    (StatusPresupuestos.DRAFT, TERMINADO),
    (APROBADO, TERMINADO),
    (EN_EJECUCION, StatusPresupuestos.DRAFT),
    (TERMINADO, StatusPresupuestos.DRAFT),
])
def test_transiciones_no_permitidas(logged_in_client, session, presupuesto, apu, desde, hacia):
    agregarItem(session, presupuesto, apu, 1)
    presupuesto.status = desde
    session.add(presupuesto)
    session.commit()

    respuesta = cambiarEstado(logged_in_client, presupuesto, hacia)
    assert any("No se puede pasar" in m for m in mensajes(respuesta))
    session.refresh(presupuesto)
    assert presupuesto.status == desde


def test_no_se_aprueba_sin_apu(logged_in_client, session, presupuesto):
    respuesta = cambiarEstado(logged_in_client, presupuesto, APROBADO)
    assert any("Agrega al menos un APU" in m for m in mensajes(respuesta))
    session.refresh(presupuesto)
    assert presupuesto.status == StatusPresupuestos.DRAFT


def test_estado_invalido(logged_in_client, session, presupuesto):
    respuesta = cambiarEstado(logged_in_client, presupuesto, "ACTIVE")    # estado antiguo
    assert any("no es válido" in m for m in mensajes(respuesta))


def test_listado_filtra_por_cada_estado(logged_in_client, session, user):
    for i, estado in enumerate(StatusPresupuestos):
        crearPresupuesto(session, id_usuario=user.id, code=f"P-{estado.value}", client_name=f"C{i}", status=estado)
    for estado in StatusPresupuestos:
        html = logged_in_client.get(f"/presupuestos?estado={estado.value}", headers=HTMX).text
        assert f"P-{estado.value}" in html
        assert sum(f"P-{e.value}<" in html for e in StatusPresupuestos) == 1


# Porcentajes
# ==========================================

def test_guardar_porcentajes_calcula_y_almacena_montos(logged_in_client, session, presupuesto, apu):
    agregarItem(session, presupuesto, apu, 500)        # 1.000.000
    response = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes",
        data={"pct_gastos_generales": "10", "pct_iva": "19", "pct_utilidad": "15", "costo_neto": "0"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    session.refresh(presupuesto)
    assert presupuesto.monto_gastos_generales == 100_000
    assert presupuesto.monto_utilidad == 150_000
    assert presupuesto.monto_costo_neto == 1_250_000
    assert presupuesto.monto_iva == 237_500
    assert presupuesto.monto_total == 1_487_500


def test_formulario_de_porcentajes_ya_no_tiene_costo_directo_manual(logged_in_client, presupuesto):
    html = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes", headers=HTMX).text
    assert 'name="costo_directo"' not in html and 'name="costo_indirecto"' not in html
    assert "Costo directo (suma de los APU)" in html


@pytest.mark.parametrize(("campo", "valor"), [("pct_iva", "101"), ("pct_utilidad", "-1"), ("pct_gastos_generales", "x")])
def test_rechaza_porcentajes_fuera_de_rango(logged_in_client, session, presupuesto, campo, valor):
    datos = {"pct_gastos_generales": "0", "pct_iva": "0", "pct_utilidad": "0", "costo_neto": "0", campo: valor}
    response = logged_in_client.post(f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes", data=datos)
    assert response.status_code == 400
    assert "debe ser un número entre 0 y 100" in response.text


def test_acepta_coma_decimal_en_porcentajes(logged_in_client, session, presupuesto):
    logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes",
        data={"pct_gastos_generales": "12,5", "pct_iva": "19", "pct_utilidad": "0", "costo_neto": "0"},
    )
    session.refresh(presupuesto)
    assert presupuesto.pct_gastos_generales == 12.5


def test_porcentajes_congelados_despues_de_aprobar(logged_in_client, session, presupuesto, apu):
    agregarItem(session, presupuesto, apu, 1)
    cambiarEstado(logged_in_client, presupuesto, APROBADO)
    respuesta = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes",
        data={"pct_gastos_generales": "50", "pct_iva": "19", "pct_utilidad": "0", "costo_neto": "0"},
        headers=HTMX,
    )
    assert "ya no se pueden cambiar" in respuesta.text
    session.refresh(presupuesto)
    assert presupuesto.pct_gastos_generales == 0
    assert 'name="pct_iva"' not in logged_in_client.get(
        f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes", headers=HTMX).text


def test_viewer_puede_ver_pero_no_guardar_porcentajes(logged_in_client, session, user, presupuesto):
    user.role = UserRole.VIEWER
    session.add(user)
    session.commit()

    vista = logged_in_client.get(f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes", headers=HTMX)
    assert vista.status_code == 200
    assert "solo permite consultar" in vista.text

    response = logged_in_client.post(
        f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes",
        data={"pct_gastos_generales": "10", "pct_iva": "19", "pct_utilidad": "15", "costo_neto": "0"},
    )
    assert response.status_code == 403


def test_listado_muestra_costo_directo_y_monto_final_sin_signo_mas(logged_in_client, session, presupuesto):
    presupuesto.total_cotizado = 4000
    presupuesto.monto_total = 5474
    session.add(presupuesto)
    session.commit()

    html = logged_in_client.get("/presupuestos").text
    for texto in ("Costo directo", "Monto final", "$ 4.000", "$ 5.474",
                  f"/presupuestos/{presupuesto.id_presupuesto}/porcentajes",
                  f"/presupuestos/{presupuesto.id_presupuesto}/items"):
        assert texto in html
    # El "+" del final de la fila (antiguo enlace a ítems) ya no existe
    assert f'aria-label="Ítems de {presupuesto.code}"' not in html
    fila = html[html.index(f'id="presupuesto-{presupuesto.id_presupuesto}"'):]
    fila = fila[:fila.index("</tr>")]
    assert '<path d="M5 12h14"/><path d="M12 5v14"/>' not in fila
