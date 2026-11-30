"""Los códigos de APU y presupuestos se guardan siempre en MAYÚSCULAS."""
from datetime import date

import pytest
from alembic import command
from sqlalchemy import text
from sqlmodel import Session, select

from app.core import inicializacion
from app.core.validaciones import validarCodigo
from app.models.apu import APU
from app.models.presupuesto import Presupuesto
from tests.test_seeds_inicio import bd_temporal  # noqa: F401  (fixture de BD temporal)

HTMX = {"HX-Request": "true"}


def datosApu(**cambios):
    datos = {"code": "og_01-a", "name": "Hormigón", "unit": "m3"}
    datos.update(cambios)
    return datos


@pytest.mark.parametrize(("entrada", "esperado"), [
    ("pre-01", "PRE-01"), ("  og_01-a ", "OG_01-A"), ("ñandú-año", "ÑANDÚ-AÑO"), ("YA-ESTA", "YA-ESTA"),
])
def test_validar_codigo_convierte_a_mayusculas(entrada, esperado):
    assert validarCodigo(entrada) == esperado


def test_apu_se_guarda_en_mayusculas_y_no_cambia_al_editar(logged_in_client, session):
    logged_in_client.post("/apu", data=datosApu(), headers=HTMX)
    apu = session.exec(select(APU)).one()
    assert apu.code == "OG_01-A"

    logged_in_client.post(f"/apu/{apu.id}", data=datosApu(code="og_01-b"), headers=HTMX)
    session.refresh(apu)
    assert apu.code == "OG_01-A"          # el código ya no se modifica


def test_codigo_de_presupuesto_lo_asigna_el_sistema(logged_in_client, session):
    logged_in_client.post(
        "/presupuestos",
        data={"code": "pre-ñandú_1", "client_name": "Cliente", "estimate_income": "1",
              "start_date": "2026-03-01", "end_date": "2026-04-01",
              "description": "Obra"},
        headers=HTMX,
    )
    codigo = session.exec(select(Presupuesto.code)).one()
    assert codigo == f"PRE-{date.today().year}-001"


def test_minusculas_no_esquivan_el_control_de_duplicados(logged_in_client, session):
    logged_in_client.post("/apu", data=datosApu(code="DUP-1"), headers=HTMX)
    respuesta = logged_in_client.post("/apu", data=datosApu(code="dup-1"), headers=HTMX)
    assert "Ya existe un APU con ese código." in respuesta.text
    assert len(session.exec(select(APU)).all()) == 1


def test_formulario_de_apu_muestra_el_codigo_en_mayusculas(logged_in_client):
    assert 'class="field w-full uppercase"' in logged_in_client.get("/apu/nuevo", headers=HTMX).text


def test_migracion_pasa_a_mayusculas_los_codigos_existentes(bd_temporal):  # noqa: F811
    inicializacion.prepararBaseDatos()
    inicializacion.asegurarAdmin()                    # dueño del presupuesto (id 1)
    config = inicializacion._configAlembic()
    command.downgrade(config, "59241f60df74")         # BD de la versión anterior

    # Esquema antiguo: se inserta con SQL (los modelos actuales ya no tienen unit_cost)
    with bd_temporal.begin() as con:
        con.execute(text(
            "INSERT INTO apu (code, name, unit, unit_cost, real_unit_cost, is_active, created_at) "
            "VALUES ('og-ñ1', 'x', 'm', 1, 1, 1, '2026-01-01 00:00:00')"
        ))
        con.execute(text(
            "INSERT INTO presupuesto (id_usuario, code, client_name, status, estimate_income, "
            "start_date, end_date, description, created_at) VALUES "
            "(1, 'pre-año', 'C', 'DRAFT', 1, '2026-03-01', '2026-04-01', 'd', '2026-01-01 00:00:00')"
        ))

    command.upgrade(config, "head")

    with Session(bd_temporal) as s:
        assert s.exec(select(APU.code)).one() == "OG-Ñ1"
        assert s.exec(select(Presupuesto.code)).one() == "PRE-AÑO"
