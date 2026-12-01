"""
detalle_apu.py — Asignación de Materiales y Recursos de un APU: agregar, cambiar y quitar recursos.

EN SIMPLE
    Es la pantalla de un APU ("Radier e=10 cm, m2"). Muestra la lista de
    recursos que lleva (de la Base de Datos), con su cantidad, su costo y el
    costo total del APU, que se recalcula al instante con cada cambio.
    - Buscar un recurso, indicar la cantidad y agregarlo.
    - Cambiar la cantidad de un recurso o quitarlo de la asignación de recursos.
    Cada cambio también recalcula los presupuestos EN ELABORACIÓN que usan el
    APU (los aprobados mantienen sus precios congelados).

TÉCNICO
    Rutas (ROLES_APU, puesto en el router):
      GET  /apu/{id}                                  página de la asignación de recursos
      GET  /api/materiales/buscar?q=&apu_id=          fragmento HTMX de resultados
      POST /apu/{id}/recursos                         agregar línea
      POST /apu/{id}/recursos/nuevo                   crear un recurso nuevo en la Base de
                                                      Datos y agregarlo al APU (pop-up "Otro")
      POST /apu/{id}/recursos/{detalle_id}            cambiar cantidad
      POST /apu/{id}/recursos/{detalle_id}/eliminar   quitar línea
    Con HTMX las tres acciones responden el fragmento de la asignación de recursos
    (partials/apu/asignacion.html) que reemplaza a #asignacion-apu; sin JavaScript
    redirigen a la página de la asignación de recursos.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from markupsafe import escape
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.calculos import recalcularBorradoresConApus, asignacionApu
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.flash import flash
from app.core.permisos import ROLES_APU
from app.core.routers.materiales import crearRecurso
from app.core.validaciones import convertirCantidad
from app.models.apu import APU
from app.models.detalle_apu import CANTIDAD_MAXIMA, DetalleAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.material import ETIQUETAS_CATEGORIA, CategoriaRecurso, Material
from app.models.presupuesto import Presupuesto, StatusPresupuestos
from app.templates import templates

router = APIRouter(
    tags=["apu"],
    dependencies=[Depends(requireRoles(*ROLES_APU))],
)

MAX_RESULTADOS = 10
MENSAJE_CANTIDAD = (
    "La cantidad debe ser un número mayor que 0 (puedes usar decimales, "
    "p. ej. 0,35)."
)


def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _usoEnPresupuestos(session: Session, apu: APU) -> dict:
    """Cuántos presupuestos usan el APU: en elaboración (se recalculan) y aprobados (congelados)."""
    filas = session.exec(
        select(Presupuesto.status, func.count(func.distinct(Presupuesto.id_presupuesto)))
        .join(DetallePresupuesto, DetallePresupuesto.id_presupuesto == Presupuesto.id_presupuesto)
        .where(DetallePresupuesto.id_apu == apu.id)
        .group_by(Presupuesto.status)
    ).all()
    por_estado = dict(filas)
    borradores = por_estado.pop(StatusPresupuestos.DRAFT, 0)
    return {"borradores": borradores, "congelados": sum(por_estado.values())}


def _contexto(session: Session, usuario, apu: APU, error: str | None = None) -> dict:
    """Datos que necesita la vista de asignación de recursos de un APU.

    - asignacion: líneas, costo total y desglose por categoría (calculos.asignacionApu).
    - uso: cuántos presupuestos usan este APU (borradores y congelados), para advertir.
    """
    return {
        "usuario": usuario,
        "apu": apu,
        "asignacion": asignacionApu(session, apu),
        "uso": _usoEnPresupuestos(session, apu),
        "categorias": ETIQUETAS_CATEGORIA,
        "error": error,
    }


def _renderAsignacion(request: Request, usuario, session: Session, apu: APU, error: str | None = None):
    """Fragmento de la asignación de recursos (HTMX) o página completa."""
    return templates.TemplateResponse(
        request=request,
        name="partials/apu/asignacion.html" if _esHtmx(request) else "apu_asignacion.html",
        context=_contexto(session, usuario, apu, error),
        # Sin JavaScript un error se muestra con 400; con HTMX debe ser 200 para que se pinte
        status_code=400 if (error and not _esHtmx(request)) else 200,
    )


def _despuesDeCambiar(request: Request, usuario, session: Session, apu: APU, mensaje: str):
    """Recalcula borradores afectados, confirma y responde."""
    apu.updated_at = datetime.now(timezone.utc)
    session.add(apu)
    recalculados = recalcularBorradoresConApus(session, [apu.id])
    session.commit()
    if recalculados:
        mensaje += f" Se recalcularon {recalculados} presupuesto(s) en elaboración."
    flash(request, mensaje, "success")
    if _esHtmx(request):
        return _renderAsignacion(request, usuario, session, apu)
    return RedirectResponse(f"/apu/{apu.id}", status_code=303)


def _error(request: Request, usuario, session: Session, apu: APU, mensaje: str):
    """Muestra un error: con HTMX redibuja el panel con el mensaje; sin HTMX, aviso flash + redirección."""
    if _esHtmx(request):
        return _renderAsignacion(request, usuario, session, apu, error=mensaje)
    flash(request, mensaje, "error")
    return RedirectResponse(f"/apu/{apu.id}", status_code=303)


# Página de la asignación de recursos
# ==========================================

@router.get("/apu/{apu_id}")
def mostrarAsignacion(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /apu/{id}: página de la Asignación de Materiales y Recursos de un APU.

    En simple: muestra qué recursos lleva el APU, cuánto de cada uno y cuánto cuesta en total.
    """
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    return templates.TemplateResponse(
        request=request, name="apu_asignacion.html", context=_contexto(session, usuario, apu),
    )


# Buscador de recursos (fragmento HTMX)
# ==========================================

@router.get("/api/materiales/buscar")
def buscarMateriales(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
    q: str = "",
    categoria: str = "",
    apu_id: int | None = None,
):
    """Recursos ACTIVOS cuyo código o nombre contenga `q`; excluye los que ya
    están en la asignación de recursos del APU (para cambiarlos se edita su cantidad)."""
    termino = q.strip().lower()
    consulta = select(Material).where(Material.is_active.is_(True))
    if termino:
        consulta = consulta.where(or_(
            func.lower(Material.code).contains(termino, autoescape=True),
            func.lower(Material.name).contains(termino, autoescape=True),
        ))
    if categoria in ETIQUETAS_CATEGORIA:
        consulta = consulta.where(Material.category == CategoriaRecurso(categoria))
    if apu_id is not None:
        consulta = consulta.where(Material.id.not_in(
            select(DetalleAPU.id_material).where(DetalleAPU.id_apu == apu_id)
        ))
    materiales = session.exec(
        consulta.order_by(Material.category, Material.name).limit(MAX_RESULTADOS)
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="partials/apu/buscar_materiales.html",
        context={"usuario": usuario, "materiales": materiales, "q": q.strip()},
    )


# Agregar, cambiar y quitar recursos
# ==========================================

@router.post("/apu/{apu_id}/recursos")
def agregarRecurso(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    id_material: str = Form(""),
    cantidad: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /apu/{id}/recursos: agrega un recurso de la Base de Datos a la asignación del APU.

    Flujo: validar recurso y cantidad -> crear DetalleAPU -> recalcular los presupuestos
    En elaboración que usan este APU (recalcularBorradoresConApus) -> commit -> redibujar.
    Los presupuestos aprobados no cambian: sus precios están congelados.
    """
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)

    try:
        material = session.get(Material, int(id_material))
    except ValueError:
        material = None
    if material is None or not material.is_active:
        return _error(request, usuario, session, apu, "Selecciona un recurso activo de la Base de Datos.")

    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)
    if cant is None:
        return _error(request, usuario, session, apu, MENSAJE_CANTIDAD)

    ya_esta = session.exec(
        select(DetalleAPU).where(DetalleAPU.id_apu == apu.id, DetalleAPU.id_material == material.id)
    ).first()
    if ya_esta is not None:
        return _error(
            request, usuario, session, apu,
            f"«{material.name}» ya está en la asignación de recursos: cambia su cantidad en la tabla.",
        )

    session.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=cant))
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return _error(request, usuario, session, apu, "No se pudo agregar el recurso.")
    return _despuesDeCambiar(request, usuario, session, apu, f"Recurso {material.code} agregado.")


@router.post("/apu/{apu_id}/recursos/nuevo")
def crearYAgregarRecurso(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    name: str = Form(""),
    category: str = Form(""),
    unit: str = Form(""),
    unit_cost: str = Form(""),
    cantidad: str = Form(""),
    session: Session = Depends(getSession),
):
    """Pop-up "Otro / Crear nuevo recurso": crea el recurso en la Base de Datos y lo
    agrega a la asignación de este APU, sin salir de la pantalla.

    Debe declararse ANTES de /apu/{id}/recursos/{detalle_id}: si no, "nuevo" se
    tomaría como el id de una línea.

    Con HTMX:
      - éxito: responde la asignación actualizada (reemplaza #asignacion-apu) y
        dispara "recurso-creado" para que Alpine cierre el pop-up.
      - error: responde solo el mensaje dentro del pop-up (HX-Retarget
        #error-recurso-nuevo); nada se guarda.
    """
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)

    def errorEnPopup(mensaje: str):
        """Error dentro del pop-up «Nuevo recurso»: con HX-Retarget el mensaje cae en #error-recurso-nuevo
        (dentro del pop-up) en lugar de reemplazar todo el panel.
        """
        if not _esHtmx(request):
            return _error(request, usuario, session, apu, mensaje)
        respuesta = HTMLResponse(
            '<div class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700" '
            f'role="alert">{escape(mensaje)}</div>'
        )
        respuesta.headers["HX-Retarget"] = "#error-recurso-nuevo"
        respuesta.headers["HX-Reswap"] = "innerHTML"
        return respuesta

    # La cantidad se revisa ANTES de crear el recurso: así un error no deja un
    # recurso suelto en la Base de Datos
    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)
    if cant is None:
        return errorEnPopup(MENSAJE_CANTIDAD)

    material, error = crearRecurso(session, {
        "name": name, "category": category, "unit": unit,
        "unit_cost": unit_cost, "description": "",
    })
    if error:
        return errorEnPopup(error)

    session.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=cant))
    respuesta = _despuesDeCambiar(
        request, usuario, session, apu,
        f"Recurso {material.code} creado en la Base de Datos y agregado al APU.",
    )
    if _esHtmx(request):
        respuesta.headers["HX-Trigger"] = "recurso-creado"
    return respuesta


def _lineaDelApu(session: Session, apu: APU, detalle_id: int) -> DetalleAPU | None:
    """La línea, solo si pertenece a ESE APU (evita tocar otra cambiando la URL)."""
    detalle = session.get(DetalleAPU, detalle_id)
    return detalle if detalle is not None and detalle.id_apu == apu.id else None


@router.post("/apu/{apu_id}/recursos/{detalle_id}")
def cambiarCantidad(
    apu_id: int,
    detalle_id: int,
    request: Request,
    usuario: CurrentUser,
    cantidad: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /apu/{id}/recursos/{detalle_id}: cambia la cantidad de un recurso de la asignación.

    Como cambia el costo del APU, recalcula los presupuestos En elaboración que lo usan.
    """
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    detalle = _lineaDelApu(session, apu, detalle_id)
    if detalle is None:
        return _error(request, usuario, session, apu, "La línea de la asignación de recursos ya no existe.")

    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)
    if cant is None:
        return _error(request, usuario, session, apu, MENSAJE_CANTIDAD)

    detalle.cantidad = cant
    detalle.updated_at = datetime.now(timezone.utc)
    session.add(detalle)
    return _despuesDeCambiar(request, usuario, session, apu, "Cantidad actualizada.")


@router.post("/apu/{apu_id}/recursos/{detalle_id}/eliminar")
def quitarRecurso(
    apu_id: int,
    detalle_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """POST /apu/{id}/recursos/{detalle_id}/eliminar: quita un recurso de la asignación del APU.

    También recalcula los presupuestos En elaboración que usan el APU.
    """
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    detalle = _lineaDelApu(session, apu, detalle_id)
    if detalle is None:
        return _error(request, usuario, session, apu, "La línea de la asignación de recursos ya no existe.")

    session.delete(detalle)
    return _despuesDeCambiar(request, usuario, session, apu, "Recurso quitado de la asignación de recursos.")
