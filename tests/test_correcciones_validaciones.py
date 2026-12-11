"""Ronda de correcciones: VIEWER, sidebar, PDF en escritorio, listado en tiempo
real, notificaciones inmediatas y validaciones de fechas y caracteres."""
import base64
import json
import re
from datetime import datetime, timezone

import pytest
from sqlmodel import select

import client
from app.core.security import hashPassword
from app.core.validaciones import (
    PATRON_HTML_TEXTO,
    PATRON_HTML_TEXTO_PUNTUACION,
    validarTexto,
)
from app.models.apu import APU, APUValidacion
from app.models.cliente import validarNombreCliente
from app.models.material import MaterialValidacion
from app.models.presupuesto import Presupuesto, PresupuestoValidacion
from app.models.user import User, UserRole
from scripts.seed_apus import SEED_APUS
from scripts.seed_materiales import SEED_MATERIALES
from scripts.seed_presupuestos import SEED_PRESUPUESTOS

HTMX = {"HX-Request": "true"}
CLAVE = "Clave12345"


def loginComo(client_http, session, rol):
    session.add(User(
        username=f"u_{rol.value.lower()}", email=f"{rol.value}@x.cl",
        hashed_password=hashPassword(CLAVE), full_name=rol.value.title(), role=rol,
    ))
    session.commit()
    client_http.post("/login", data={"username": f"u_{rol.value.lower()}", "password": CLAVE})


def nuevoPresupuesto(session, code="PRE-001", **cambios):
    p = Presupuesto(
        id_usuario=1, code=code, client_name="Cliente", estimate_income=1,
        start_date=datetime(2026, 3, 1), end_date=datetime(2026, 4, 1),
        description="Obra de prueba", **cambios,
    )
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def datosPresupuesto(**cambios):
    datos = {
        "client_name": "Inmobiliaria Maule S.A.", "id_cliente": "",
        "estimate_income": "1000", "start_date": "2026-03-01", "end_date": "2026-06-30",
        "description": "Remodelación de baños, edificio central",
    }
    datos.update(cambios)
    return datos


def datosApu(**cambios):
    datos = {"code": "OG_01-A", "name": "Hormigón H25", "unit": "m3", "category": "Obra gruesa"}
    datos.update(cambios)
    return datos


def eventos(respuesta) -> dict:
    return json.loads(respuesta.headers.get("HX-Trigger") or "{}")


# A.1 · VIEWER solo lectura
# ==========================================

def test_viewer_ve_porcentajes_como_texto_sin_controles(client, session, user):
    p = nuevoPresupuesto(session, pct_iva=19)
    loginComo(client, session, UserRole.VIEWER)

    html = client.get(f"/presupuestos/{p.id_presupuesto}/porcentajes", headers=HTMX).text
    assert 'name="pct_iva"' not in html          # sin inputs
    assert "<form" not in html
    assert "Guardar y recalcular" not in html
    assert "19%" in html                          # pero ve los valores
    assert "solo permite consultar" in html


@pytest.mark.parametrize(("metodo", "ruta"), [
    ("POST", "/presupuestos"),
    ("POST", "/presupuestos/{id}"),
    ("POST", "/presupuestos/{id}/estado"),
    ("POST", "/presupuestos/{id}/porcentajes"),
    ("POST", "/presupuestos/{id}/eliminar"),
    ("POST", "/presupuestos/{id}/items"),
    ("POST", "/presupuestos/{id}/items/1"),
    ("POST", "/presupuestos/{id}/items/1/eliminar"),
    ("POST", "/seguimiento/{id}/items/1"),
    ("GET", "/presupuestos/nuevo"),
    ("GET", "/presupuestos/{id}/editar"),
    ("GET", "/presupuestos/{id}/items"),
    ("GET", "/presupuestos/{id}/items/nuevo"),
    ("GET", "/api/clientes/buscar"),
])
def test_viewer_recibe_403_en_toda_escritura(client, session, user, metodo, ruta):
    p = nuevoPresupuesto(session)
    loginComo(client, session, UserRole.VIEWER)
    respuesta = client.request(
        metodo, ruta.format(id=p.id_presupuesto),
        data={"pct_iva": "50", "nuevo_estado": "APPROVED", "valor_real": "1"}, headers=HTMX,
    )
    assert respuesta.status_code == 403
    assert respuesta.json() == {"detail": "Sin permiso"}
    session.refresh(p)
    assert (p.pct_iva, p.status.value) == (0, "DRAFT")


# A.2 · Sidebar
# ==========================================

def test_usuarios_aparece_al_final_del_sidebar(logged_in_client):
    html = logged_in_client.get("/dashboard").text
    rutas = ("/dashboard", "/base-datos", "/apu", "/presupuestos", "/seguimiento", "/admin/users")
    posiciones = [html.index(f'href="{r}"') for r in rutas]
    assert posiciones == sorted(posiciones)


# A.3 · PDF en escritorio y navegador
# ==========================================

def test_navegador_sigue_descargando_el_pdf(logged_in_client, session):
    p = nuevoPresupuesto(session)
    respuesta = logged_in_client.get(f"/presupuestos/{p.id_presupuesto}/pdf")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "application/pdf"
    assert respuesta.headers["content-disposition"].startswith("attachment;")


def test_boton_descargar_usa_el_guardado_de_escritorio_si_existe(logged_in_client, session):
    nuevoPresupuesto(session)
    html = logged_in_client.get("/presupuestos/exportar", headers=HTMX).text
    assert "window.sefelDescargarPdf($el.href)" in html
    pagina = logged_in_client.get("/presupuestos").text
    assert "window.sefelDescargarPdf = function" in pagina
    assert "PDF guardado en " in pagina and "No se pudo guardar el PDF" in pagina


class VentanaFalsa:
    def __init__(self, eleccion):
        self.eleccion = eleccion
        self.pedido = None

    def create_file_dialog(self, tipo, **kwargs):
        self.pedido = (tipo, kwargs)
        return self.eleccion


def test_escritorio_guarda_el_pdf_donde_elige_el_usuario(tmp_path, monkeypatch):
    destino = tmp_path / "mi-cotizacion.pdf"
    ventana = VentanaFalsa((str(destino),))
    monkeypatch.setattr(client.webview, "windows", [ventana])

    contenido = b"%PDF-1.4 prueba"
    resultado = client.ApiEscritorio().guardarPdf(
        "presupuesto-3-2026-11-18.pdf", base64.b64encode(contenido).decode()
    )

    assert resultado == {"ok": True, "ruta": str(destino)}
    assert destino.read_bytes() == contenido
    tipo, opciones = ventana.pedido
    assert tipo == client.webview.FileDialog.SAVE
    assert opciones["save_filename"] == "presupuesto-3-2026-11-18.pdf"


def test_escritorio_informa_cancelacion_y_errores(monkeypatch):
    monkeypatch.setattr(client.webview, "windows", [VentanaFalsa(None)])
    pdf = base64.b64encode(b"%PDF-1.4").decode()
    api = client.ApiEscritorio()

    assert api.guardarPdf("a.pdf", pdf) == {"ok": False, "cancelado": True}
    assert api.guardarPdf("a.pdf", base64.b64encode(b"<html>").decode())["ok"] is False
    assert api.guardarPdf("a.pdf", "no-es-base64!!")["ok"] is False


def test_escritorio_permite_descargas_en_webview():
    assert client.webview.settings["ALLOW_DOWNLOADS"] is True


# A.4 · Listado al instante
# ==========================================

def test_apu_editado_aparece_resaltado_y_en_su_pagina(logged_in_client, session):
    viejo = APU(code="VIEJO-1", name="x", unit="m",
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    session.add(viejo)
    for i in range(12):
        session.add(APU(code=f"N-{i:02d}", name="x", unit="m"))
    session.commit()

    respuesta = logged_in_client.post(f"/apu/{viejo.id}", data=datosApu(unit="m2"), headers=HTMX)
    assert respuesta.headers["HX-Retarget"] == "#contenido-apu"
    fila = re.search(r'<tr id="apu-\d+" class="([^"]*)"[^>]*>\s*<td[^>]*>\s*VIEJO-1', respuesta.text)
    assert fila and "fila-nueva" in fila.group(1)
    assert 'aria-current="page">2<' in respuesta.text       # está en la página 2


def test_apu_creado_abre_su_asignacion(logged_in_client, session):
    respuesta = logged_in_client.post("/apu", data=datosApu(code="ZZ-NUEVO"), headers=HTMX)
    apu = session.exec(select(APU)).one()
    assert respuesta.headers["HX-Redirect"] == f"/apu/{apu.id}"


def test_presupuesto_creado_actualiza_lista_y_resumen(logged_in_client, session):
    for i in range(11):
        nuevoPresupuesto(session, code=f"OLD-{i:02d}")

    respuesta = logged_in_client.post("/presupuestos", data=datosPresupuesto(), headers=HTMX)

    assert respuesta.headers["HX-Retarget"] == "#contenido-presupuesto"
    # El modal se cierra DESPUÉS del swap: cerrarlo antes vacía el formulario que
    # hizo la petición y HTMX descartaba el reemplazo del listado (causa de A.4)
    assert respuesta.headers["HX-Trigger-After-Settle"] == "cerrar-modal-presupuesto"
    assert "cerrar-modal-presupuesto" not in eventos(respuesta)
    codigo = session.exec(select(Presupuesto.code).where(Presupuesto.code.startswith("PRE-"))).one()
    assert codigo in respuesta.text and "fila-nueva" in respuesta.text
    resumen = re.search(r'<section id="resumen-presupuestos"[^>]*hx-swap-oob="true"', respuesta.text)
    assert resumen, "las tarjetas de resumen deben viajar fuera de banda"
    assert "de 12 presupuestos" in respuesta.text


def test_paginacion_de_presupuestos_navega(logged_in_client, session):
    for i in range(12):
        nuevoPresupuesto(session, code=f"P-{i:02d}")
    html = logged_in_client.get("/presupuestos").text
    assert 'href="/presupuestos?pagina=2"' in html
    pagina2 = logged_in_client.get("/presupuestos?pagina=2", headers=HTMX).text
    assert "P-00" in pagina2 and "P-11" not in pagina2       # más recientes en la página 1


# A.5 · Notificaciones inmediatas
# ==========================================

@pytest.mark.parametrize(("ruta", "datos", "mensaje"), [
    ("/base-datos", {"name": "Cemento", "category": "MATERIALES", "unit": "saco", "unit_cost": "1"},
     "Recurso MAT-0001 creado correctamente."),
    ("/presupuestos", datosPresupuesto(), "creado correctamente."),
])
def test_notificacion_llega_en_la_misma_respuesta(logged_in_client, ruta, datos, mensaje):
    respuesta = logged_in_client.post(ruta, data=datos, headers=HTMX)

    [[categoria, texto]] = eventos(respuesta)["notificar"]["mensajes"]
    assert categoria == "success" and texto.endswith(mensaje)
    # y ya no reaparece en la siguiente página
    assert texto not in logged_in_client.get("/dashboard").text


def test_con_hx_redirect_el_mensaje_espera_a_la_pagina_siguiente(logged_in_client, session):
    respuesta = logged_in_client.post("/apu", data=datosApu(), headers=HTMX)
    assert "notificar" not in eventos(respuesta)
    assert "APU APU-0001 creado." in logged_in_client.get(respuesta.headers["HX-Redirect"]).text


def test_sin_htmx_el_mensaje_sigue_en_la_pagina_siguiente(logged_in_client):
    respuesta = logged_in_client.post("/apu", data=datosApu(), follow_redirects=False)
    assert respuesta.status_code == 303
    assert "APU APU-0001 creado." in logged_in_client.get(respuesta.headers["location"]).text


def test_base_tiene_el_contenedor_de_notificaciones(logged_in_client):
    html = logged_in_client.get("/dashboard").text
    assert 'id="toasts"' in html
    assert 'document.addEventListener("notificar"' in html


# B.1 · Fechas del periodo: ver tests/test_presupuestos_clientes.py
# (año actual o siguiente)
# ==========================================

def test_formulario_limita_las_fechas(logged_in_client):
    html = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert 'min="2026-01-01"' in html and 'max="2027-12-31"' in html
    # Las fechas se escriben dd/mm/aaaa: el rango va en data-min/data-max para la validación en vivo
    assert 'placeholder="dd/mm/aaaa"' in html
    assert 'data-min="2026-01-01"' in html and 'data-max="2027-12-31"' in html
    assert 'type="date" name=' not in html                # el calendario nativo no se envía


# B.2, B.5, B.6 · Caracteres
# ==========================================

@pytest.mark.parametrize("valor", ["ACME $", "Obra #2", "Obra; urgente", "Obra (fase 1)", "Obra!"])
def test_nombre_rechaza_simbolos_al_crear(logged_in_client, session, valor):
    respuesta = logged_in_client.post("/presupuestos", data=datosPresupuesto(description=valor), headers=HTMX)
    assert "El nombre del presupuesto tiene caracteres no permitidos" in respuesta.text


@pytest.mark.parametrize("valor", ["ACME $", "Obra #2", "Obra; urgente", "Obra (fase 1)", "Obra!"])
@pytest.mark.parametrize("ruta", ["crear", "editar"])
def test_cliente_rechaza_simbolos(logged_in_client, session, valor, ruta):
    p = nuevoPresupuesto(session)
    url = "/presupuestos" if ruta == "crear" else f"/presupuestos/{p.id_presupuesto}"
    respuesta = logged_in_client.post(url, data=datosPresupuesto(client_name=valor), headers=HTMX)
    assert "El cliente tiene caracteres no permitidos" in respuesta.text


def test_presupuesto_acepta_tildes_enie_guiones_puntos_y_comas(logged_in_client, session):
    datos = datosPresupuesto(client_name="Constructora Ñuble Ltda.",
                             description="Ampliación de oficinas, etapa 2")
    respuesta = logged_in_client.post("/presupuestos", data=datos, headers=HTMX)
    assert respuesta.headers.get("HX-Retarget") == "#contenido-presupuesto"
    assert session.exec(select(Presupuesto)).one().client_name == "Constructora Ñuble Ltda."


@pytest.mark.parametrize(("campo", "etiqueta"), [("name", "El nombre"), ("category", "La categoría")])
@pytest.mark.parametrize("valor", ["A.1", "A,1", "A@1", "A/B", "e=10", "A&B"])
def test_apu_rechaza_simbolos_al_crear(logged_in_client, session, campo, etiqueta, valor):
    respuesta = logged_in_client.post("/apu", data=datosApu(**{campo: valor}), headers=HTMX)
    assert f"{etiqueta} tiene caracteres no permitidos" in respuesta.text


@pytest.mark.parametrize("valor", ["A.1", "A@1", "e=10"])
def test_apu_rechaza_simbolos_en_categoria_al_editar(logged_in_client, session, valor):
    apu = APU(code="EXISTE", name="x", unit="m")
    session.add(apu)
    session.commit()
    respuesta = logged_in_client.post(f"/apu/{apu.id}", data=datosApu(category=valor), headers=HTMX)
    assert "La categoría tiene caracteres no permitidos" in respuesta.text


def test_apu_acepta_tildes_enie_y_guiones(logged_in_client, session):
    respuesta = logged_in_client.post(
        "/apu", data=datosApu(code="ÑU_01-b", name="Excavación año 2026", category="Movimiento de tierra"),
        headers=HTMX,
    )
    assert "HX-Redirect" in respuesta.headers
    apu = session.exec(select(APU)).one()
    assert (apu.code, apu.name) == ("APU-0001", "Excavación año 2026")   # código automático


def test_tildes_escritas_como_dos_caracteres_se_normalizan():
    assert validarTexto("Excavación", "El nombre") == "Excavación"


def test_formularios_usan_el_patron_central(logged_in_client):
    presupuesto = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    apu = logged_in_client.get("/apu/nuevo", headers=HTMX).text
    assert presupuesto.count(f'pattern="{PATRON_HTML_TEXTO}"') == 0                # el código lo asigna el sistema
    assert presupuesto.count(f'pattern="{PATRON_HTML_TEXTO_PUNTUACION}"') == 2     # cliente y nombre
    # nombre y categoría nueva (pop-up "Otro…"); el código lo asigna el sistema
    assert apu.count(f'pattern="{PATRON_HTML_TEXTO}"') == 2


# B.4 · "Presupuesto"/"Descripción" -> "Nombre"
# ==========================================

def test_columna_y_campo_se_llaman_nombre(logged_in_client, session):
    nuevoPresupuesto(session)
    lista = logged_in_client.get("/presupuestos").text
    assert '<th class="th">Nombre</th>' in lista
    assert '<th class="th">Presupuesto</th>' not in lista

    formulario = logged_in_client.get("/presupuestos/nuevo", headers=HTMX).text
    assert ">Nombre del presupuesto</label>" in formulario and "Descripción" not in formulario

    vacio = logged_in_client.post("/presupuestos", data=datosPresupuesto(description=" "), headers=HTMX)
    assert "El nombre del presupuesto es obligatorio" in vacio.text


# Seeds
# ==========================================

def test_las_seeds_cumplen_las_validaciones():
    for m in SEED_MATERIALES:
        MaterialValidacion(name=m.name, category=m.category, unit=m.unit, unit_cost=m.unit_cost)
    nombres = {m.name for m in SEED_MATERIALES}
    for a in SEED_APUS:
        APUValidacion(code=a.code, name=a.name, unit=a.unit, category=a.category)
        assert a.asignacion and all(nombre in nombres and cantidad > 0 for nombre, cantidad in a.asignacion)
    for p in SEED_PRESUPUESTOS:
        validarNombreCliente(p.client_name)
        PresupuestoValidacion(estimate_income=p.estimate_income, start_date=p.start_date,
                              end_date=p.end_date, description=p.description)
