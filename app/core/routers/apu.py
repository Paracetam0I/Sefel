"""
apu.py — Catálogo de APU (asignación de recursos): listar, crear, editar y activar/desactivar.

EN SIMPLE
    Es la pantalla del catálogo de partidas. Cada APU es una ASIGNACIÓN DE RECURSOS: su costo
    no se escribe, se calcula con los recursos de la Base de Datos que lleva
    (ver detalle_apu.py, la pantalla de la asignación de recursos).
    - Crear: nombre, unidad, categoría y descripción. El código lo asigna
      siempre el sistema (APU-0001, APU-0002...). Al guardar se abre la
      asignación de recursos para agregarle recursos.
    - Categoría: se elige de un desplegable; "Otro…" abre un pop-up que
      guarda una categoría nueva (POST /apu/categorias) y la deja elegida.
    - Editar: código y nombre quedan bloqueados.
    - Los APU no se borran: se desactivan.

TÉCNICO
    Rutas (todas exigen ROLES_APU, puesto en el router):
      GET  /apu                 -> lista (página completa o solo la tabla si es HTMX)
      GET  /apu/nuevo           -> formulario de creación
      POST /apu                 -> crear (y redirige a la asignación de recursos)
      POST /apu/categorias      -> agregar categoría (JSON, lo usa el pop-up "Otro…")
      GET  /apu/{id}/editar     -> formulario de edición
      POST /apu/{id}            -> guardar edición
      POST /apu/{id}/estado     -> activar/desactivar
    La asignación de recursos (GET /apu/{id} y sus líneas) está en detalle_apu.py.
    Cada ruta funciona en dos modos:
      - HTMX (el modal): responde un fragmento y usa cabeceras HX-* para
        decir dónde insertarlo y cuándo cerrar el modal.
      - Normal (sin JavaScript): página completa + redirección 303.
"""

from datetime import datetime, timedelta, timezone
from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.calculos import costosApus
from app.core.codigos import conGuardadoReintentando, siguienteCodigoApu
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.flash import flash, redirigirHtmx
from app.core.permisos import ROLES_APU
from app.core.validaciones import ErrorValidacion, mensajeDe, validarTexto
from app.models.apu import APU, APUEdicionValidacion, APUValidacion
from app.models.categoria_apu import (
    LARGO_MAXIMO as LARGO_CATEGORIA,
    CategoriaAPU,
    buscarCategoria,
    listarCategorias,
)
from app.models.detalle_apu import DetalleAPU
from app.templates import templates


# Solo MATERIALS, BOTH y ADMIN: el resto recibe 403 (igual que admin/users)
router = APIRouter(
    tags=["apu"],
    dependencies=[Depends(requireRoles(*ROLES_APU))],
)

APUS_POR_PAGINA = 10
LISTA_URL = "/apu"

MENSAJE_CATEGORIA = "Elige una categoría de la lista o agrega una nueva con «Otro…»."

NOMBRES_CAMPOS = {
    "name": ("El nombre", 150),
    "unit": ("La unidad", 30),
    "category": ("La categoría", 100),
}


# Utilidades
# ==========================================

def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _buscar(session: Session, apu_id: int) -> APU | None:
    """APU por id (clave primaria), o None si no existe."""
    return session.get(APU, apu_id)


def _resumen(todos: list[APU], recursos: dict[int, int]) -> dict:
    """Tarjetas: registrados, activos, sin recursos asignados y actualizados en 30 días."""
    ahora = datetime.now(timezone.utc)
    actualizados = 0
    for apu in todos:
        fecha = apu.updated_at
        if fecha is not None:
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=timezone.utc)
            if ahora - fecha <= timedelta(days=30):
                actualizados += 1

    return {
        "registrados": len(todos),
        "registrados_detalle": "APU (asignación de recursos) en el catálogo",
        "activos": sum(1 for apu in todos if apu.is_active),
        "activos_detalle": "Disponibles para presupuestar",
        "sin_asignacion": sum(1 for apu in todos if not recursos.get(apu.id)),
        "sin_asignacion_detalle": "APU sin recursos (costo $ 0)",
        "actualizados": actualizados,
        "actualizados_detalle": "Actualizados en los últimos 30 días",
    }


def _filtrar(todos: list[APU], q: str, categoria: str, estado: str) -> list[APU]:
    """Filtra la lista por texto (código o nombre), categoría y estado."""
    texto = q.strip().casefold()
    resultado = []
    for apu in todos:
        if texto and texto not in f"{apu.code} {apu.name}".casefold():
            continue
        if categoria and (apu.category or "") != categoria:
            continue
        if estado == "activo" and not apu.is_active:
            continue
        if estado == "inactivo" and apu.is_active:
            continue
        resultado.append(apu)
    return resultado


def _mensajeError(exc: ValidationError) -> str:
    """Primer error de pydantic traducido a español (se muestra uno a la vez)."""
    error = exc.errors()[0]
    campo, tipo = error["loc"][0], error["type"]
    if mensajeDe(error):
        # Regla de app/core/validaciones.py: su mensaje ya es el definitivo
        return mensajeDe(error)
    if campo in NOMBRES_CAMPOS:
        nombre, longitud = NOMBRES_CAMPOS[campo]
        if tipo == "value_error":
            concordancia = "obligatoria" if campo == "unit" else "obligatorio"
            return f"{nombre} es {concordancia} y no puede estar vacío."
        if tipo == "string_too_long":
            return f"{nombre} no puede superar los {longitud} caracteres."
        return f"Revisa el campo {nombre.lower()}."
    return "Revisa los datos ingresados."


def _resolverCategoria(session: Session, datos: dict) -> str | None:
    """Deja en `datos` la categoría tal como está en la lista; devuelve un error o None.

    Solo se aceptan categorías de la lista (base, agregadas con "Otro…" o ya
    usadas por otros APU): el texto libre entra únicamente por POST /apu/categorias.
    "obra gruesa" se guarda como "Obra gruesa" (la forma ya existente).
    """
    if not datos.get("category"):
        return None
    existente = buscarCategoria(session, datos["category"])
    if existente is None:
        return MENSAJE_CATEGORIA
    datos["category"] = existente
    return None


def _renderFormulario(
    request: Request,
    usuario,
    session: Session,
    apu,
    modo: str,
    error: str | None = None,
    status_code: int = 200,
):
    """Formulario de APU: fragmento (modal HTMX) o página completa.

    `apu` puede ser un objeto APU (editar) o un dict con lo escrito (tras un error).
    `categorias` alimenta el desplegable de categoría.
    """
    return templates.TemplateResponse(
        request=request,
        name="partials/apu/formulario.html" if _esHtmx(request) else "apu/formulario.html",
        status_code=status_code,
        context={
            "usuario": usuario, "apu": apu, "modo": modo, "error": error,
            "categorias": listarCategorias(session),
        },
    )


def _renderLista(
    request: Request,
    usuario,
    session: Session,
    *,
    q: str = "",
    categoria: str = "",
    estado: str = "",
    pagina: int = 1,
    resaltar_id: int | None = None,
):
    """Dibuja el listado (página completa, o solo la tabla si es HTMX)."""
    # Lo más reciente primero: un APU recién creado aparece arriba de la página 1
    todos = session.exec(
        select(APU).order_by(APU.created_at.desc(), APU.id.desc())
    ).all()
    filtrados = _filtrar(todos, q, categoria, estado)

    total = len(filtrados)
    paginas = max(1, ceil(total / APUS_POR_PAGINA))
    if resaltar_id is not None:
        posicion = next((i for i, a in enumerate(filtrados) if a.id == resaltar_id), None)
        if posicion is not None:
            pagina = posicion // APUS_POR_PAGINA + 1
    pagina = min(max(pagina, 1), paginas)

    inicio = (pagina - 1) * APUS_POR_PAGINA
    visibles = filtrados[inicio:inicio + APUS_POR_PAGINA]

    filtros = {k: v for k, v in {"q": q, "categoria": categoria, "estado": estado}.items() if v}
    base_url = LISTA_URL + "?" + (urlencode(filtros) + "&" if filtros else "")

    # Costo (asignación de recursos) y cantidad de recursos de cada APU, en 2 consultas
    costos = costosApus(session)
    recursos = dict(session.exec(
        select(DetalleAPU.id_apu, func.count()).group_by(DetalleAPU.id_apu)
    ).all())

    return templates.TemplateResponse(
        request=request,
        name="partials/apu/tabla.html" if _esHtmx(request) else "apu.html",
        context={
            "usuario": usuario,
            "apus": visibles,
            "costos": costos,
            "recursos": recursos,
            "resumen": _resumen(todos, recursos),
            "categorias": sorted({apu.category for apu in todos if apu.category}),
            "q": q,
            "categoria": categoria,
            "estado": estado,
            "total": total,
            "desde": inicio + 1 if total else 0,
            "hasta": inicio + len(visibles),
            "pagina": pagina,
            "paginas": paginas,
            "base_url": base_url,
            "resaltar_id": resaltar_id,
        },
    )


# Listado
# ==========================================

@router.get("/apu")
def listar(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
    q: str = "",
    categoria: str = "",
    estado: str = "",
    pagina: int = 1,
):
    """GET /apu. Al filtrar o paginar, HTMX pide solo la tabla (no la página entera)."""
    return _renderLista(
        request, usuario, session, q=q, categoria=categoria, estado=estado, pagina=pagina,
    )


# Crear APU
# ==========================================

@router.get("/apu/nuevo")
def mostrarFormulario(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /apu/nuevo: formulario vacío."""
    return _renderFormulario(request, usuario, session, None, "crear")


@router.post("/apu")
def crear(
    request: Request,
    usuario: CurrentUser,
    name: str = Form(""),
    unit: str = Form(""),
    category: str = Form(""),
    description: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /apu: valida, asigna el siguiente código APU-NNNN y abre la asignación de recursos.

    El código no se recibe: aunque el formulario enviara un campo `code`, se
    ignora. Si dos personas crean un APU a la vez y calculan el mismo número,
    el índice único rechaza al segundo y conGuardadoReintentando prueba con el
    siguiente.

    Con HTMX los errores responden 200 (no 400) porque HTMX, por defecto, no
    inserta respuestas con código de error y el usuario no vería el mensaje.
    """
    escrito = {"name": name, "unit": unit, "category": category, "description": description}
    estado_error = 200 if _esHtmx(request) else 400

    try:
        datos = APUValidacion.model_validate(escrito).model_dump()
    except ValidationError as exc:
        return _renderFormulario(
            request, usuario, session, escrito, "crear", _mensajeError(exc), estado_error,
        )

    error = _resolverCategoria(session, datos)
    if error:
        return _renderFormulario(request, usuario, session, escrito, "crear", error, estado_error)

    nuevo = APU(**datos, code="")
    if not conGuardadoReintentando(session, nuevo, lambda: siguienteCodigoApu(session)):
        return _renderFormulario(
            request, usuario, session, escrito, "crear",
            "No se pudo asignar un código al APU. Vuelve a intentarlo.", estado_error,
        )

    flash(request, f"APU {nuevo.code} creado. Agrega los recursos de su asignación de recursos.", "success")
    destino = f"/apu/{nuevo.id}"
    if _esHtmx(request):
        # HTMX navega a la asignación de recursos del APU recién creado
        return redirigirHtmx(destino)
    return RedirectResponse(destino, status_code=303)


# Categorías (pop-up "Otro…" del formulario)
# ==========================================
# Debe declararse ANTES de POST /apu/{apu_id}: si no, "categorias" se tomaría
# como un id de APU.

@router.post("/apu/categorias")
def agregarCategoria(
    usuario: CurrentUser,
    nombre: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /apu/categorias: guarda una categoría nueva y devuelve {"nombre": ...}.

    Si ya existe (sin distinguir mayúsculas), no la duplica: devuelve la
    existente para que el desplegable la seleccione. Errores: 400 {"error": ...}.
    """
    try:
        nombre = validarTexto(nombre, "La categoría")
    except ErrorValidacion as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if not nombre:
        return JSONResponse({"error": "Escribe el nombre de la categoría."}, status_code=400)
    if len(nombre) > LARGO_CATEGORIA:
        return JSONResponse(
            {"error": f"La categoría no puede superar los {LARGO_CATEGORIA} caracteres."},
            status_code=400,
        )

    existente = buscarCategoria(session, nombre)
    if existente is not None:
        return {"nombre": existente, "nueva": False}

    session.add(CategoriaAPU(nombre=nombre))
    try:
        session.commit()
    except IntegrityError:
        # Otra persona la agregó en el mismo instante: se usa la suya
        session.rollback()
        return {"nombre": buscarCategoria(session, nombre) or nombre, "nueva": False}
    return {"nombre": nombre, "nueva": True}


# Editar APU (código y nombre bloqueados)
# ==========================================

@router.get("/apu/{apu_id}/editar")
def mostrarEdicion(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /apu/{id}/editar: formulario con los datos actuales del APU."""
    apu = _buscar(session, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    return _renderFormulario(request, usuario, session, apu, "editar")


@router.post("/apu/{apu_id}")
def actualizar(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    unit: str = Form(""),
    category: str = Form(""),
    description: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /apu/{id}: guarda unidad, categoría y descripción.

    El código y el nombre no se modifican aunque el formulario los envíe.
    """
    apu = _buscar(session, apu_id)
    if apu is None:
        flash(request, "El APU solicitado ya no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    escrito = {"unit": unit, "category": category, "description": description}
    vista = {"id": apu.id, "code": apu.code, "name": apu.name, **escrito}
    estado_error = 200 if _esHtmx(request) else 400
    try:
        datos = APUEdicionValidacion.model_validate(escrito).model_dump()
    except ValidationError as exc:
        return _renderFormulario(
            request, usuario, session, vista, "editar", _mensajeError(exc), estado_error,
        )

    error = _resolverCategoria(session, datos)
    if error:
        return _renderFormulario(request, usuario, session, vista, "editar", error, estado_error)

    for campo, valor in datos.items():
        setattr(apu, campo, valor)
    apu.updated_at = datetime.now(timezone.utc)
    session.add(apu)
    session.commit()

    flash(request, "APU actualizado correctamente.", "success")

    # Si se editó desde la asignación de recursos, se vuelve a la asignación de recursos
    volver = request.headers.get("HX-Current-URL", "")
    if _esHtmx(request) and volver.split("?")[0].rstrip("/").endswith(f"/apu/{apu.id}"):
        return redirigirHtmx(f"/apu/{apu.id}")

    if _esHtmx(request):
        respuesta = _renderLista(request, usuario, session, resaltar_id=apu.id)
        respuesta.headers["HX-Retarget"] = "#contenido-apu"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        # Cerrar el modal DESPUÉS del swap: si se cierra antes, vacía el formulario
        # que hizo la petición y HTMX descarta el reemplazo del listado
        respuesta.headers["HX-Trigger-After-Settle"] = "cerrar-modal-apu"
        return respuesta

    return RedirectResponse(LISTA_URL, status_code=303)


# Activar / desactivar APU
# ==========================================

@router.post("/apu/{apu_id}/estado")
def cambiarEstado(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    q: str = Form(""),
    categoria: str = Form(""),
    estado: str = Form(""),
    pagina: int = Form(1),
    session: Session = Depends(getSession),
):
    """POST /apu/{id}/estado: invierte activo <-> inactivo.

    Un APU inactivo no aparece en el buscador al agregar ítems a un presupuesto.
    """
    apu = _buscar(session, apu_id)

    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
    else:
        apu.is_active = not apu.is_active
        apu.updated_at = datetime.now(timezone.utc)
        session.add(apu)
        session.commit()
        flash(
            request,
            f"El APU '{apu.code}' ahora está {'activo' if apu.is_active else 'inactivo'}.",
            "success",
        )

    if _esHtmx(request):
        respuesta = _renderLista(
            request, usuario, session, q=q, categoria=categoria, estado=estado, pagina=pagina,
        )
        respuesta.headers["HX-Retarget"] = "#contenido-apu"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        return respuesta

    parametros = urlencode({
        clave: valor
        for clave, valor in {"q": q, "categoria": categoria, "estado": estado, "pagina": pagina}.items()
        if valor not in ("", None)
    })
    destino = f"{LISTA_URL}?{parametros}" if parametros else LISTA_URL
    return RedirectResponse(f"{destino}#apu-{apu_id}", status_code=303)
