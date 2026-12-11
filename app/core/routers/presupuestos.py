"""
presupuestos.py — Presupuestos: listar, crear, editar, estado, porcentajes, PDF y eliminar.

EN SIMPLE
    Es el módulo principal del negocio. Desde aquí se:
      - Ve la lista de presupuestos (buscador, filtro por estado y tarjetas).
      - Crea un presupuesto: el código (PRE-2026-001) lo asigna el sistema y
        el cliente se busca y elige (o se crea si es nuevo).
      - Edita: el código y el nombre NO se cambian; sí el cliente (mientras
        está en elaboración), el ingreso estimado y las fechas.
      - Cambia el estado: En elaboración -> Aprobado -> En ejecución -> Terminado.
        Al aprobarlo se congelan los precios y se habilita el Seguimiento.
      - Ajusta gastos generales, utilidad e IVA (solo en elaboración).
      - Exporta la cotización a PDF.
      - Elimina un presupuesto en elaboración (sus ítems se borran en cascada).
    Los ítems de cada presupuesto se manejan en items.py y el seguimiento de
    costos reales en seguimiento.py.

TÉCNICO
    Permisos en dos niveles:
      - Router completo: ROLES_PRESUPUESTOS_LECTURA (incluye VIEWER).
      - Endpoints que modifican: además UsuarioPresupuestosEdicion (VIEWER -> 403).
    Rutas:
      GET  /presupuestos                       lista
      GET  /presupuestos/exportar              modal para elegir cuál exportar
      GET  /presupuestos/{id}/pdf              descarga el PDF
      GET  /presupuestos/nuevo                 formulario crear   (edición)
      POST /presupuestos                       crear              (edición)
      GET  /presupuestos/{id}/editar           formulario editar  (edición)
      POST /presupuestos/{id}                  guardar edición    (edición)
      POST /presupuestos/{id}/estado           cambiar estado     (edición)
      POST /presupuestos/{id}/eliminar         eliminar borrador  (edición)
      GET  /presupuestos/{id}/porcentajes      ver porcentajes y montos
      POST /presupuestos/{id}/porcentajes      guardar porcentajes (edición)
    Mismo patrón HTMX/normal que apu.py (ver su docstring).
"""
from datetime import datetime, timedelta, timezone
from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlmodel import Session, select

from app.core.routers.items import contextoItems
from app.core.calculos import recalcularPresupuesto, totalesPorCategoria
from app.core.codigos import conGuardadoReintentando, siguienteCodigoPresupuesto
from app.core.db import getSession
from app.core.pdf_presupuesto import generarPdfPresupuesto, nombreArchivo
from app.core.routers.clientes import resolverCliente
from app.core.validaciones import fechaIso, mensajeDe, normalizarTexto, textoRangoFechas
from app.core.dependencies import CurrentUser, requireRoles
from app.core.permisos import (
    ROLES_PRESUPUESTOS_LECTURA,
    UsuarioPresupuestosEdicion,
)
from app.core.flash import flash, redirigirHtmx
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import (
    ETIQUETAS_ESTADO,
    TRANSICIONES,
    PorcentajesValidacion,
    Presupuesto,
    PresupuestoEdicionValidacion,
    PresupuestoValidacion,
    StatusPresupuestos,
    etiquetaEstado,
)
from app.templates import templates


# Lectura (y exportar): BUDGETS, BOTH, ADMIN y VIEWER. El resto recibe 403.
# Los endpoints que modifican piden además un rol de edición (VIEWER -> 403).
router = APIRouter(
    tags=["presupuestos"],
    dependencies=[Depends(requireRoles(*ROLES_PRESUPUESTOS_LECTURA))],
)

PRESUPUESTOS_POR_PAGINA = 10
LISTA_URL = "/presupuestos"


# Utilidades
# ==========================================

def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _buscar(session: Session, presupuesto_id: int, usuario=None) -> Presupuesto | None:
    """Busca un presupuesto. No hay exclusividad por creador: los permisos
    los decide el rol (ver app/core/permisos.py)."""
    return session.get(Presupuesto, presupuesto_id)


def _resumen(todos: list[Presupuesto]) -> dict:
    """Números de las tarjetas superiores: total y uno por estado."""
    por_estado = {estado.value: 0 for estado in StatusPresupuestos}
    for presupuesto in todos:
        por_estado[presupuesto.status.value] += 1

    ahora = datetime.now(timezone.utc)
    actualizados = 0
    for presupuesto in todos:
        fecha = presupuesto.updated_at
        if fecha is not None:
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=timezone.utc)
            if ahora - fecha <= timedelta(days=30):
                actualizados += 1

    return {
        "registrados": len(todos),
        "por_estado": por_estado,
        "actualizados": actualizados,
    }


def _filtrar(todos: list[Presupuesto], q: str, estado: str) -> list[Presupuesto]:
    """Filtra por texto (código, nombre o cliente) y por estado."""
    texto = q.strip().casefold()
    resultado = []
    for presupuesto in todos:
        if texto and texto not in (
            f"{presupuesto.code} {presupuesto.client_name} {presupuesto.description}".casefold()
        ):
            continue
        if estado and presupuesto.status.value != estado:
            continue
        resultado.append(presupuesto)
    return resultado


def _comoFechaFormulario(valor) -> str:
    """datetime -> 'AAAA-MM-DD' (formato de <input type="date">)."""
    return valor.strftime("%Y-%m-%d") if valor else ""


def _a_dict(presupuesto: Presupuesto) -> dict:
    """Convierte el modelo a dict listo para la plantilla."""
    return {
        "id_presupuesto": presupuesto.id_presupuesto,
        "code": presupuesto.code,
        "client_name": presupuesto.client_name,
        "id_cliente": presupuesto.id_cliente or "",
        "cliente_rut": presupuesto.cliente.rut if presupuesto.cliente else "",
        "estimate_income": presupuesto.estimate_income,
        "start_date": _comoFechaFormulario(presupuesto.start_date),
        "end_date": _comoFechaFormulario(presupuesto.end_date),
        "description": presupuesto.description,
        "status": presupuesto.status.value,
        "es_editable": presupuesto.es_editable,
    }


def _formularioVacio() -> dict:
    """Valores iniciales del formulario «Nuevo presupuesto» (todo vacío, estado En elaboración)."""
    return {
        "code": "", "client_name": "", "id_cliente": "", "cliente_rut": "",
        "estimate_income": "", "start_date": "", "end_date": "", "description": "",
        "status": StatusPresupuestos.DRAFT.value, "es_editable": True,
    }


def _mensajeError(exc: ValidationError) -> str:
    """Primer error de validación traducido a español."""
    error = exc.errors()[0]
    campo, tipo = error["loc"][0], error["type"]
    if mensajeDe(error):
        # Regla de app/core/validaciones.py (texto o fechas): mensaje definitivo
        return mensajeDe(error)
    if campo == "estimate_income":
        if tipo == "int_parsing":
            return "El ingreso estimado debe ser un número entero."
        return "El ingreso estimado no puede ser negativo."
    if campo in ("start_date", "end_date"):
        # Fecha imposible de leer (p. ej. un año de 5 dígitos): se explica el rango
        etiqueta = "La fecha de inicio" if campo == "start_date" else "La fecha de término"
        return f"{etiqueta} no es válida: debe estar {textoRangoFechas()}."
    if campo == "description":
        if tipo in ("value_error", "string_too_short"):
            return "El nombre del presupuesto es obligatorio y no puede estar vacío."
        if tipo == "string_too_long":
            return "El nombre del presupuesto no puede superar los 500 caracteres."
        return "Revisa el campo nombre del presupuesto."
    return "Revisa los datos ingresados."


def _fechasONone(datos: dict) -> dict:
    """Convierte cadenas vacías de fecha a None antes de validar."""
    limpio = dict(datos)
    for campo in ("start_date", "end_date"):
        if limpio.get(campo) in ("", None):
            limpio[campo] = None
    return limpio


def _renderFormulario(
    request: Request,
    usuario,
    presupuesto,
    modo: str,
    error: str | None = None,
    status_code: int = 200,
    session: Session | None = None,
):
    """Formulario de presupuesto (fragmento para modal o página completa).

    `presupuesto` puede ser None (crear), un Presupuesto (editar) o un dict
    con lo escrito (tras un error); siempre se convierte a dict.
    Al editar (con `session`), agrega el panel de APU del presupuesto
    (`items_ctx`, ver items.contextoItems): buscar, agregar, cambiar y quitar.
    """
    items_ctx = None
    if modo == "editar" and session is not None:
        id_presupuesto = (
            presupuesto.get("id_presupuesto") if isinstance(presupuesto, dict)
            else presupuesto.id_presupuesto
        )
        objeto = session.get(Presupuesto, id_presupuesto) if id_presupuesto else None
        if objeto is not None:
            items_ctx = contextoItems(session, objeto, "modal")

    if presupuesto is None:
        presupuesto = _formularioVacio()
    elif not isinstance(presupuesto, dict):
        presupuesto = _a_dict(presupuesto)

    return templates.TemplateResponse(
        request=request,
        name=(
            "partials/presupuesto/formulario.html" if _esHtmx(request)
            else "presupuesto/formulario.html"
        ),
        status_code=status_code,
        context={
            "usuario": usuario,
            "presupuesto": presupuesto,
            "modo": modo,
            "error": error,
            "items_ctx": items_ctx,
        },
    )


def _renderLista(
    request: Request,
    usuario,
    session: Session,
    *,
    q: str = "",
    estado: str = "",
    pagina: int = 1,
    resaltar_id: int | None = None,
):
    """Dibuja el listado (página completa, o solo la tabla si es HTMX).

    resumen_oob: en HTMX, las tarjetas de arriba se actualizan "fuera de
    banda" (hx-swap-oob) junto con la tabla.
    """
    todos = session.exec(
        select(Presupuesto).order_by(
            Presupuesto.created_at.desc(), Presupuesto.id_presupuesto.desc()
        )
    ).all()
    filtrados = _filtrar(todos, q, estado)

    total = len(filtrados)
    paginas = max(1, ceil(total / PRESUPUESTOS_POR_PAGINA))
    if resaltar_id is not None:
        posicion = next(
            (i for i, p in enumerate(filtrados) if p.id_presupuesto == resaltar_id), None
        )
        if posicion is not None:
            pagina = posicion // PRESUPUESTOS_POR_PAGINA + 1
    pagina = min(max(pagina, 1), paginas)

    inicio = (pagina - 1) * PRESUPUESTOS_POR_PAGINA
    visibles = filtrados[inicio:inicio + PRESUPUESTOS_POR_PAGINA]

    filtros = {k: v for k, v in {"q": q, "estado": estado}.items() if v}
    base_url = LISTA_URL + "?" + (urlencode(filtros) + "&" if filtros else "")

    return templates.TemplateResponse(
        request=request,
        name="partials/presupuesto/tabla.html" if _esHtmx(request) else "presupuesto.html",
        context={
            "usuario": usuario,
            "presupuestos": visibles,
            "resumen": _resumen(todos),
            "estados": list(StatusPresupuestos),
            "etiquetas_estado": ETIQUETAS_ESTADO,
            "q": q,
            "estado": estado,
            "total": total,
            "desde": inicio + 1 if total else 0,
            "hasta": inicio + len(visibles),
            "pagina": pagina,
            "paginas": paginas,
            "base_url": base_url,
            "resaltar_id": resaltar_id,
            "resumen_oob": _esHtmx(request),
        },
    )


def _respuestaGuardado(request, usuario, session, presupuesto_id: int):
    """Tras crear/editar: tabla actualizada (HTMX) o redirección (normal)."""
    if _esHtmx(request):
        respuesta = _renderLista(request, usuario, session, resaltar_id=presupuesto_id)
        respuesta.headers["HX-Retarget"] = "#contenido-presupuesto"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        # Cerrar el modal DESPUÉS del swap: si se cierra antes, vacía el formulario
        # que hizo la petición y HTMX descarta el reemplazo del listado
        respuesta.headers["HX-Trigger-After-Settle"] = "cerrar-modal-presupuesto"
        return respuesta
    return RedirectResponse(LISTA_URL, status_code=303)


# Listado
# ==========================================

@router.get("/presupuestos")
def listar(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
    q: str = "",
    estado: str = "",
    pagina: int = 1,
):
    """GET /presupuestos (lectura: VIEWER también entra)."""
    return _renderLista(request, usuario, session, q=q, estado=estado, pagina=pagina)


# Exportar a PDF (todos los roles con acceso a Presupuestos, VIEWER incluido)
# ==========================================

@router.get("/presupuestos/exportar")
def mostrarExportar(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """Selector (modal) para elegir qué presupuesto exportar."""
    presupuestos = session.exec(
        select(Presupuesto).order_by(Presupuesto.created_at.desc())
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="partials/presupuesto/exportar.html",
        context={"usuario": usuario, "presupuestos": presupuestos},
    )


@router.get("/presupuestos/{presupuesto_id}/pdf")
def exportarPdf(
    presupuesto_id: int,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /presupuestos/{id}/pdf: genera el PDF en memoria y lo envía como descarga."""
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        raise HTTPException(status_code=404, detail="Presupuesto no encontrado")

    return Response(
        content=generarPdfPresupuesto(session, presupuesto),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{nombreArchivo(presupuesto)}"',
        },
    )


# Crear presupuesto (código correlativo y cliente)
# ==========================================

@router.get("/presupuestos/nuevo")
def mostrarFormulario(request: Request, usuario: UsuarioPresupuestosEdicion):
    """GET /presupuestos/nuevo: formulario vacío (se crea En elaboración)."""
    return _renderFormulario(request, usuario, None, "crear")


@router.post("/presupuestos")
def crear(
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    client_name: str = Form(""),
    id_cliente: str = Form(""),
    crear_cliente: str = Form(""),
    cliente_rut: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    description: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /presupuestos: valida, resuelve el cliente, asigna el código y guarda.

    Se crea En elaboración y sin ítems (totales en 0); el creador queda en id_usuario.
    El ingreso estimado ya no se pide al crear (queda en 0; si llega, se ignora).
    """
    # El formulario muestra dd/mm/aaaa; se pasa a aaaa-mm-dd para validar y guardar
    start_date, end_date = fechaIso(start_date), fechaIso(end_date)
    escrito = {
        **_formularioVacio(),
        "client_name": client_name, "id_cliente": id_cliente, "cliente_rut": cliente_rut,
        "start_date": start_date,
        "end_date": end_date, "description": description,
    }
    estado_error = 200 if _esHtmx(request) else 400

    try:
        datos = PresupuestoValidacion.model_validate(_fechasONone({
            "start_date": start_date,
            "end_date": end_date, "description": description,
        })).model_dump()
    except ValidationError as exc:
        return _renderFormulario(request, usuario, escrito, "crear", _mensajeError(exc), estado_error)

    cliente, error = resolverCliente(
        session, nombre=client_name, id_cliente=id_cliente,
        crear=crear_cliente == "1", rut=cliente_rut,
    )
    if error:
        return _renderFormulario(request, usuario, escrito, "crear", error, estado_error)

    nuevo = Presupuesto(**datos, id_usuario=usuario.id, code="", client_name=cliente.name)
    # Se asigna la relación (no el id): si el commit se reintenta, el cliente
    # nuevo se vuelve a insertar junto con el presupuesto.
    nuevo.cliente = cliente
    if not conGuardadoReintentando(session, nuevo, lambda: siguienteCodigoPresupuesto(session)):
        return _renderFormulario(
            request, usuario, escrito, "crear",
            "No se pudo guardar el presupuesto. Inténtalo de nuevo.", estado_error,
        )

    flash(request, f"Presupuesto {nuevo.code} creado correctamente.", "success")
    return _respuestaGuardado(request, usuario, session, nuevo.id_presupuesto)


# Editar presupuesto (código y nombre bloqueados)
# ==========================================

@router.get("/presupuestos/{presupuesto_id}/editar")
def mostrarEdicion(
    presupuesto_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    session: Session = Depends(getSession),
):
    """GET /presupuestos/{id}/editar: formulario con los datos actuales."""
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    return _renderFormulario(request, usuario, presupuesto, "editar", session=session)


@router.post("/presupuestos/{presupuesto_id}")
def actualizar(
    presupuesto_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    client_name: str = Form(""),
    id_cliente: str = Form(""),
    crear_cliente: str = Form(""),
    cliente_rut: str = Form(""),
    estimate_income: str = Form(""),
    start_date: str = Form(""),
    end_date: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /presupuestos/{id}: guarda ingreso estimado, fechas y (en elaboración) el cliente.

    Código, nombre y estado no se cambian aquí aunque el formulario los envíe.
    Las fechas que no cambiaron se aceptan aunque sean de un año anterior.
    """
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado ya no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    start_date, end_date = fechaIso(start_date), fechaIso(end_date)
    escrito = {
        **_a_dict(presupuesto),
        "estimate_income": estimate_income, "start_date": start_date, "end_date": end_date,
    }
    if presupuesto.es_editable:
        escrito.update({"client_name": client_name, "id_cliente": id_cliente, "cliente_rut": cliente_rut})
    estado_error = 200 if _esHtmx(request) else 400

    try:
        datos = PresupuestoEdicionValidacion.model_validate(
            _fechasONone({
                # Opcional: vacío = 0 (sin dato)
                "estimate_income": estimate_income.strip() or "0",
                "start_date": start_date, "end_date": end_date,
            }),
            context={"previas": {
                "start_date": presupuesto.start_date, "end_date": presupuesto.end_date,
            }},
        ).model_dump()
    except ValidationError as exc:
        return _renderFormulario(request, usuario, escrito, "editar", _mensajeError(exc), estado_error, session)

    if presupuesto.es_editable and (client_name.strip() or id_cliente.strip()):
        # Cambia si se eligió otro cliente, se escribió otro nombre o se pidió crear uno
        cambia = (
            crear_cliente == "1"
            or id_cliente.strip() != str(presupuesto.id_cliente or "")
            or normalizarTexto(client_name) != presupuesto.client_name
        )
        if cambia:
            cliente, error = resolverCliente(
                session, nombre=client_name, id_cliente=id_cliente,
                crear=crear_cliente == "1", rut=cliente_rut,
            )
            if error:
                return _renderFormulario(request, usuario, escrito, "editar", error, estado_error, session)
            presupuesto.cliente = cliente
            presupuesto.client_name = cliente.name

    for campo, valor in datos.items():
        setattr(presupuesto, campo, valor)
    recalcularPresupuesto(session, presupuesto)
    session.commit()

    flash(request, "Presupuesto actualizado correctamente.", "success")
    return _respuestaGuardado(request, usuario, session, presupuesto.id_presupuesto)


# Cambiar estado (ciclo de vida)
# ==========================================

def cambiarEstadoPresupuesto(
    session: Session, presupuesto: Presupuesto, nuevo: StatusPresupuestos
) -> str | None:
    """Aplica la transición si está permitida. Devuelve un mensaje de error o None.

    - Aprobar exige al menos un ítem; antes de congelar se toman los precios
      vigentes de las asignaciones de recursos (recálculo en elaboración).
    - Volver a En elaboración descongela: se recalcula con los precios actuales.
    No hace commit.
    """
    if nuevo not in TRANSICIONES.get(presupuesto.status, ()):
        return (
            f"No se puede pasar de «{etiquetaEstado(presupuesto.status)}» "
            f"a «{etiquetaEstado(nuevo)}»."
        )
    if nuevo == StatusPresupuestos.APPROVED and presupuesto.status == StatusPresupuestos.DRAFT:
        tiene_items = session.exec(
            select(DetallePresupuesto.id)
            .where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
        ).first()
        if tiene_items is None:
            return "Agrega al menos un APU al presupuesto antes de aprobarlo."
        recalcularPresupuesto(session, presupuesto)   # últimos precios, aún en DRAFT

    presupuesto.status = nuevo
    recalcularPresupuesto(session, presupuesto)
    return None


@router.post("/presupuestos/{presupuesto_id}/estado")
def cambiarEstado(
    presupuesto_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    nuevo_estado: str = Form(...),
    q: str = Form(""),
    estado: str = Form(""),
    pagina: int = Form(1),
    volver: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /presupuestos/{id}/estado: aplica una transición de TRANSICIONES.

    `volver` (opcional) es una ruta interna a la que regresar (p. ej. la vista
    de Seguimiento); por defecto se vuelve al listado.
    """
    presupuesto = _buscar(session, presupuesto_id, usuario)

    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
    else:
        try:
            nuevo = StatusPresupuestos(nuevo_estado)
        except ValueError:
            nuevo = None
        error = (
            "El estado solicitado no es válido." if nuevo is None
            else cambiarEstadoPresupuesto(session, presupuesto, nuevo)
        )
        if error:
            session.rollback()
            flash(request, error, "error")
        else:
            session.commit()
            flash(
                request,
                f"El presupuesto '{presupuesto.code}' ahora está {presupuesto.etiqueta_estado}.",
                "success",
            )

    # Solo rutas internas (evita redirecciones a otros sitios)
    if volver.startswith("/") and not volver.startswith("//"):
        if _esHtmx(request):
            return redirigirHtmx(volver)
        return RedirectResponse(volver, status_code=303)

    if _esHtmx(request):
        respuesta = _renderLista(request, usuario, session, q=q, estado=estado, pagina=pagina)
        respuesta.headers["HX-Retarget"] = "#contenido-presupuesto"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        return respuesta

    parametros = urlencode({
        k: v for k, v in {"q": q, "estado": estado, "pagina": pagina}.items() if v not in ("", None)
    })
    destino = f"{LISTA_URL}?{parametros}" if parametros else LISTA_URL
    return RedirectResponse(f"{destino}#presupuesto-{presupuesto_id}", status_code=303)


# Eliminar (solo en elaboración; los ítems se borran en cascada)
# ==========================================

@router.post("/presupuestos/{presupuesto_id}/eliminar")
def eliminar(
    presupuesto_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    session: Session = Depends(getSession),
):
    """POST /presupuestos/{id}/eliminar: borra un presupuesto, solo si está En elaboración.

    Uno aprobado no se borra porque ya tiene precios congelados y puede tener seguimiento.
    Sus ítems se borran en cascada (ON DELETE CASCADE).
    """
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
    elif not presupuesto.es_editable:
        flash(
            request,
            "Solo se puede eliminar un presupuesto En elaboración: "
            f"'{presupuesto.code}' está {presupuesto.etiqueta_estado}.",
            "error",
        )
    else:
        codigo = presupuesto.code
        session.delete(presupuesto)   # cascade "all, delete-orphan" + ON DELETE CASCADE
        session.commit()
        flash(request, f"Presupuesto {codigo} eliminado.", "success")

    if _esHtmx(request):
        respuesta = _renderLista(request, usuario, session)
        respuesta.headers["HX-Retarget"] = "#contenido-presupuesto"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        return respuesta
    return RedirectResponse(LISTA_URL, status_code=303)


# Porcentajes de gastos y montos calculados
# ==========================================

NOMBRES_PORCENTAJES = {
    "pct_gastos_generales": "gastos generales",
    "pct_iva": "IVA",
    "pct_utilidad": "utilidad",
}


def _validarPorcentajes(datos: dict) -> tuple[dict | None, str | None]:
    """Valida el formulario de porcentajes. Devuelve (validados, None) o (None, mensaje)."""
    try:
        return PorcentajesValidacion.model_validate(datos).model_dump(), None
    except ValidationError as exc:
        campo = exc.errors()[0]["loc"][0]
        if campo in NOMBRES_PORCENTAJES:
            return None, (
                f"El porcentaje de {NOMBRES_PORCENTAJES[campo]} "
                "debe ser un número entre 0 y 100."
            )
        if campo == "costo_neto":
            return None, "El precio neto acordado debe ser un entero mayor o igual a 0."
        return None, "Revisa los datos ingresados."


def _renderPorcentajes(
    request: Request,
    usuario,
    session: Session,
    presupuesto: Presupuesto,
    *,
    datos: dict | None = None,
    error: str | None = None,
    guardado: bool = False,
):
    """Formulario de porcentajes + desglose de montos + totales por categoría."""
    if datos is None:
        datos = {
            "pct_gastos_generales": presupuesto.pct_gastos_generales,
            "pct_iva": presupuesto.pct_iva,
            "pct_utilidad": presupuesto.pct_utilidad,
            "costo_neto": presupuesto.costo_neto,
        }

    return templates.TemplateResponse(
        request=request,
        name=(
            "partials/presupuesto/porcentajes.html" if _esHtmx(request)
            else "presupuesto_porcentajes.html"
        ),
        status_code=400 if (error and not _esHtmx(request)) else 200,
        context={
            "usuario": usuario,
            "presupuesto": presupuesto,
            "datos": datos,
            "categorias": totalesPorCategoria(session, presupuesto),
            "error": error,
            "guardado": guardado,
            # Fuera del modal (página propia) no hay botón "Cerrar"
            "pagina_completa": (
                not _esHtmx(request)
                or request.headers.get("HX-Target") == "porcentajes-pagina"
            ),
        },
    )


@router.get("/presupuestos/{presupuesto_id}/porcentajes")
def mostrarPorcentajes(
    presupuesto_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /presupuestos/{id}/porcentajes (lectura: VIEWER puede ver los montos)."""
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    return _renderPorcentajes(request, usuario, session, presupuesto)


@router.post("/presupuestos/{presupuesto_id}/porcentajes")
def guardarPorcentajes(
    presupuesto_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    pct_gastos_generales: str = Form("0"),
    pct_iva: str = Form("0"),
    pct_utilidad: str = Form("0"),
    costo_neto: str = Form("0"),
    session: Session = Depends(getSession),
):
    """POST /presupuestos/{id}/porcentajes: guarda % y precio neto acordado, y recalcula.

    Solo en elaboración: un presupuesto aprobado tiene sus montos congelados.
    """
    presupuesto = _buscar(session, presupuesto_id, usuario)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    datos = {
        "pct_gastos_generales": pct_gastos_generales,
        "pct_iva": pct_iva,
        "pct_utilidad": pct_utilidad,
        "costo_neto": costo_neto,
    }
    if not presupuesto.es_editable:
        return _renderPorcentajes(
            request, usuario, session, presupuesto,
            error=(
                f"El presupuesto está {presupuesto.etiqueta_estado}: sus porcentajes "
                "ya no se pueden cambiar."
            ),
        )

    validados, error = _validarPorcentajes(datos)
    if error:
        return _renderPorcentajes(request, usuario, session, presupuesto, datos=datos, error=error)

    for campo, valor in validados.items():
        setattr(presupuesto, campo, valor)
    recalcularPresupuesto(session, presupuesto)
    session.commit()
    session.refresh(presupuesto)

    if _esHtmx(request):
        respuesta = _renderPorcentajes(request, usuario, session, presupuesto, guardado=True)
        respuesta.headers["HX-Trigger"] = "recargar-presupuestos"
        return respuesta

    flash(request, "Porcentajes guardados y montos recalculados.", "success")
    return RedirectResponse(f"/presupuestos/{presupuesto_id}/porcentajes", status_code=303)
