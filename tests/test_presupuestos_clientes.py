"""Presupuestos: código correlativo, clientes (buscar / crear / elegir entre iguales),
código y nombre bloqueados, fechas del año actual o el siguiente y eliminación."""
from datetime import date, datetime

import pytest
from sqlmodel import select

from app.core import validaciones
from app.models.cliente import Cliente
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from tests.fabricas import HTMX, agregarItem, crearApu, crearCliente, crearMaterial, crearPresupuesto

HOY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def hoy_fijo(monkeypatch):
    """Fija "hoy" para que las reglas de fechas no dependan del día en que se corren las pruebas."""
    monkeypatch.setattr(validaciones, "_hoy", lambda: HOY)


def datosPresupuesto(**cambios):
    datos = {"client_name": "Inmobiliaria Maule S.A.", "id_cliente": "", "crear_cliente": "",
             "estimate_income": "1000", "start_date": "2026-12-01", "end_date": "2027-03-31",
             "description": "Remodelación de baños, edificio central"}
    datos.update(cambios)
    return datos


def crear(client, **cambios):
    return client.post("/presupuestos", data=datosPresupuesto(**cambios), headers=HTMX)


# Código correlativo
# ==========================================

def test_codigo_se_asigna_solo_y_es_correlativo_por_anio(logged_in_client, session, monkeypatch):
    from app.core import codigos

    class Fecha(date):
        @classmethod
        def today(cls):
            return HOY
    monkeypatch.setattr(codigos, "date", Fecha)

    crear(logged_in_client)
    crear(logged_in_client, code="MANUAL-1")          # un código enviado se ignora
    assert session.exec(select(Presupuesto.code).order_by(Presupuesto.id_presupuesto)).all() == [
        "PRE-2026-001", "PRE-2026-002",
    ]


def test_formulario_no_pide_codigo_ni_estado(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert 'name="code"' not in html and 'name="status"' not in html
    assert "Se asigna al guardar" in html


# Clientes
# ==========================================

def test_cliente_nuevo_se_crea_al_guardar(logged_in_client, session):
    respuesta = crear(logged_in_client)
    assert respuesta.headers.get("HX-Retarget") == "#contenido-presupuesto"
    cliente = session.exec(select(Cliente)).one()
    p = session.exec(select(Presupuesto)).one()
    assert (cliente.name, p.id_cliente, p.client_name) == ("Inmobiliaria Maule S.A.", cliente.id, cliente.name)


def test_un_cliente_existente_se_reutiliza_por_nombre(logged_in_client, session):
    existente = crearCliente(session, "Inmobiliaria Maule S.A.")
    crear(logged_in_client, client_name="inmobiliaria maule s.a.")
    assert len(session.exec(select(Cliente)).all()) == 1
    assert session.exec(select(Presupuesto)).one().id_cliente == existente.id


def test_con_varios_clientes_iguales_hay_que_elegir(logged_in_client, session):
    crearCliente(session, "Constructora Andes", rut="76111111-1")
    segundo = crearCliente(session, "Constructora Andes", rut="76222222-2")

    sin_elegir = crear(logged_in_client, client_name="Constructora Andes")
    assert "Hay 2 clientes llamados" in sin_elegir.text
    assert session.exec(select(Presupuesto)).first() is None

    crear(logged_in_client, client_name="Constructora Andes", id_cliente=str(segundo.id))
    assert session.exec(select(Presupuesto)).one().id_cliente == segundo.id


def test_buscador_muestra_todos_los_homonimos_y_la_opcion_de_crear(logged_in_client, session):
    crearCliente(session, "Constructora Andes", rut="76111111-1")
    crearCliente(session, "Constructora Andes")
    crearCliente(session, "Agrícola Los Robles")

    html = logged_in_client.get("/api/clientes/buscar?client_name=andes").text
    assert html.count("Constructora Andes</span>") == 2
    assert "RUT 76111111-1" in html and "Sin RUT" in html
    assert "Agrícola" not in html
    assert "Crear cliente nuevo «andes»" in html

    exacto = logged_in_client.get("/api/clientes/buscar?q=Constructora Andes").text
    assert "Hay 2 clientes llamados" in exacto


def test_crear_cliente_nuevo_aunque_exista_uno_igual(logged_in_client, session):
    crearCliente(session, "Constructora Andes")
    crear(logged_in_client, client_name="Constructora Andes", crear_cliente="1", cliente_rut="76.333.333-k")
    clientes = session.exec(select(Cliente).order_by(Cliente.id)).all()
    assert len(clientes) == 2 and clientes[1].rut == "76333333-K"


def test_rut_repetido_se_rechaza(logged_in_client, session):
    crearCliente(session, "Uno", rut="76333333-K")
    respuesta = crear(logged_in_client, client_name="Dos", crear_cliente="1", cliente_rut="76333333-k")
    assert "Ya existe un cliente con el RUT" in respuesta.text


# Código y nombre bloqueados al editar
# ==========================================

def test_editar_no_cambia_codigo_ni_nombre(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, code="PRE-2026-001", description="Obra original")
    logged_in_client.post(
        f"/presupuestos/{p.id_presupuesto}",
        data={"code": "OTRO", "description": "Otro nombre", "estimate_income": "777",
              "start_date": "2026-03-01", "end_date": "2026-04-01", "status": "FINISHED",
              "client_name": "Cliente", "id_cliente": str(p.id_cliente)},
        headers=HTMX,
    )
    session.refresh(p)
    assert (p.code, p.description, p.status) == ("PRE-2026-001", "Obra original", StatusPresupuestos.DRAFT)
    assert p.estimate_income == 777


def test_formulario_de_edicion_bloquea_codigo_y_nombre(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id)
    html = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/editar", headers=HTMX).text
    assert 'name="description"' not in html and 'name="code"' not in html
    assert "no se pueden modificar" in html


def test_cliente_solo_cambia_en_elaboracion(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, status=StatusPresupuestos.APPROVED)
    otro = crearCliente(session, "Otro cliente")
    logged_in_client.post(
        f"/presupuestos/{p.id_presupuesto}",
        data={"estimate_income": "1", "start_date": "2026-03-01", "end_date": "2026-04-01",
              "client_name": "Otro cliente", "id_cliente": str(otro.id)},
        headers=HTMX,
    )
    session.refresh(p)
    assert p.client_name == "Cliente"


# Fechas: año actual o el siguiente
# ==========================================

@pytest.mark.parametrize(("cambios", "mensaje"), [
    ({"start_date": ""}, "La fecha de inicio es obligatoria."),
    ({"end_date": ""}, "La fecha de término es obligatoria."),
    ({"start_date": "2025-12-31"}, "La fecha de inicio debe estar entre el 01/01/2026 y el 31/12/2027."),
    ({"end_date": "2028-01-01"}, "La fecha de término debe estar entre el 01/01/2026 y el 31/12/2027."),
    # Año imposible de leer (5 dígitos): mismo rango explicado, no un error genérico
    ({"start_date": "20266-01-01"}, "La fecha de inicio no es válida: debe estar entre el 01/01/2026 y el 31/12/2027."),
    ({"start_date": "2027-02-01", "end_date": "2027-01-31"}, "no puede ser anterior a la fecha de inicio"),
])
def test_fechas_fuera_del_periodo_se_rechazan(logged_in_client, session, cambios, mensaje):
    respuesta = crear(logged_in_client, **cambios)
    assert respuesta.status_code == 200
    assert mensaje in respuesta.text
    assert "HX-Retarget" not in respuesta.headers        # el error queda en el modal
    assert session.exec(select(Presupuesto)).first() is None


@pytest.mark.parametrize(("inicio", "termino"), [("2026-01-01", "2026-01-01"), ("2027-12-31", "2027-12-31")])
def test_fechas_en_los_limites(logged_in_client, session, inicio, termino):
    crear(logged_in_client, start_date=inicio, end_date=termino)
    assert session.exec(select(Presupuesto)).one() is not None


def test_formulario_limita_las_fechas_al_periodo(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert 'min="2026-01-01"' in html and 'max="2027-12-31"' in html


def test_formulario_explica_el_rango_en_formato_dd_mm_aaaa(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    # Ayuda bajo cada fecha (mismo estilo que el resto de los campos)
    assert html.count("Entre el 01/01/2026 y el 31/12/2027 (año actual o siguiente).") >= 2
    assert "2026/01/01" not in html                      # el formato antiguo, ya no
    # Mensaje del aviso del navegador (setCustomValidity), igual al del servidor
    assert 'data-rango="La fecha de inicio debe estar entre el 01/01/2026 y el 31/12/2027."' in html
    assert 'data-rango="La fecha de término debe estar entre el 01/01/2026 y el 31/12/2027."' in html


def test_editar_limita_las_fechas_pero_incluye_la_ya_guardada(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, start_date=datetime(2025, 3, 1), end_date=datetime(2025, 6, 1))
    html = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/editar", headers=HTMX).text
    assert 'min="2025-03-01"' in html and 'max="2027-12-31"' in html


def test_editar_acepta_fechas_antiguas_que_no_cambiaron(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, start_date=datetime(2025, 3, 1), end_date=datetime(2025, 6, 1))
    logged_in_client.post(
        f"/presupuestos/{p.id_presupuesto}",
        data={"estimate_income": "5", "start_date": "2025-03-01", "end_date": "2025-06-01"}, headers=HTMX,
    )
    session.refresh(p)
    assert p.estimate_income == 5

    cambio = logged_in_client.post(
        f"/presupuestos/{p.id_presupuesto}",
        data={"estimate_income": "5", "start_date": "2025-04-01", "end_date": "2025-06-01"}, headers=HTMX,
    )
    assert "debe estar entre el 01/01/2026 y el 31/12/2027" in cambio.text


def test_el_periodo_avanza_con_el_anio(monkeypatch):
    monkeypatch.setattr(validaciones, "_hoy", lambda: date(2027, 1, 1))
    assert validaciones.REGLAS_HTML["fecha_min"] == "2027-01-01"
    assert validaciones.REGLAS_HTML["fecha_max"] == "2028-12-31"


# Eliminar
# ==========================================

def test_eliminar_borrador_borra_sus_items(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id)
    apu = crearApu(session, asignacion=[(crearMaterial(session), 1)])
    agregarItem(session, p, apu, 2)

    presupuesto_id = p.id_presupuesto  # leer el id ANTES de expirar: luego la fila ya no existe
    logged_in_client.post(f"/presupuestos/{presupuesto_id}/eliminar", headers=HTMX)

    session.expire_all()
    assert session.get(Presupuesto, presupuesto_id) is None
    assert session.exec(select(DetallePresupuesto)).first() is None


def test_no_se_elimina_un_presupuesto_aprobado(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, status=StatusPresupuestos.APPROVED)
    respuesta = logged_in_client.post(f"/presupuestos/{p.id_presupuesto}/eliminar", headers=HTMX)
    assert session.get(Presupuesto, p.id_presupuesto) is not None
    assert "Solo se puede eliminar" in respuesta.headers["HX-Trigger"].encode().decode("unicode_escape")


# Fechas en formato dd/mm/aaaa
# ==========================================

def test_crear_acepta_fechas_dd_mm_aaaa(logged_in_client, session):
    crear(logged_in_client, start_date="01/12/2026", end_date="31/03/2027")
    p = session.exec(select(Presupuesto)).one()
    assert (p.start_date.date(), p.end_date.date()) == (date(2026, 12, 1), date(2027, 3, 31))


def test_fecha_dd_mm_aaaa_imposible_se_rechaza(logged_in_client, session):
    respuesta = crear(logged_in_client, start_date="31/02/2027", end_date="31/03/2027")
    assert "La fecha de inicio no es válida" in respuesta.text
    assert session.exec(select(Presupuesto)).first() is None


def test_editar_muestra_las_fechas_como_dd_mm_aaaa(logged_in_client, session, user):
    p = crearPresupuesto(session, id_usuario=user.id, start_date=datetime(2026, 12, 1), end_date=datetime(2027, 3, 31))
    html = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/editar", headers=HTMX).text
    assert 'value="01/12/2026"' in html and 'value="31/03/2027"' in html
    assert 'value="2026-12-01"' not in html


def test_formulario_nuevo_muestra_nombre_del_presupuesto(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert ">Nombre del presupuesto</label>" in html
    assert 'placeholder="Nombre del presupuesto"' in html
