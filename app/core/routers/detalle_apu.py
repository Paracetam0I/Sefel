"""
detalle_apu.py — Receta de un APU: agregar, cambiar y quitar recursos.

EN SIMPLE
    Es la pantalla de un APU ("Radier e=10 cm, m2"). Muestra la lista de
    recursos que lleva (de la Base de Datos), con su cantidad, su costo y el
    costo total del APU, que se recalcula al instante con cada cambio.
    - Buscar un recurso, indicar la cantidad y agregarlo.
    - Cambiar la cantidad de un recurso o quitarlo de la receta.
    Cada cambio también recalcula los presupuestos EN ELABORACIÓN que usan el
    APU (los aprobados mantienen sus precios congelados).

TÉCNICO
    Rutas (ROLES_APU, puesto en el router):
      GET  /apu/{id}                                  página de la receta
      GET  /api/materiales/buscar?q=&apu_id=          fragmento HTMX de resultados
      POST /apu/{id}/recursos                         agregar línea
      POST /apu/{id}/recursos/{detalle_id}            cambiar cantidad
      POST /apu/{id}/recursos/{detalle_id}/eliminar   quitar línea
    Con HTMX las tres acciones responden el fragmento de la receta
    (partials/apu/receta.html) que reemplaza a #receta-apu; sin JavaScript
    redirigen a la página de la receta.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.calculos import recalcularBorradoresConApus, recetaApu
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.flash import flash
from app.core.permisos import ROLES_APU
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
    return {
        "usuario": usuario,
        "apu": apu,
        "receta": recetaApu(session, apu),
        "uso": _usoEnPresupuestos(session, apu),
        "categorias": ETIQUETAS_CATEGORIA,
        "error": error,
    }


def _renderReceta(request: Request, usuario, session: Session, apu: APU, error: str | None = None):
    """Fragmento de la receta (HTMX) o página completa."""
    return templates.TemplateResponse(
        request=request,
        name="partials/apu/receta.html" if _esHtmx(request) else "apu_receta.html",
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
        return _renderReceta(request, usuario, session, apu)
    return RedirectResponse(f"/apu/{apu.id}", status_code=303)


def _error(request: Request, usuario, session: Session, apu: APU, mensaje: str):
    if _esHtmx(request):
        return _renderReceta(request, usuario, session, apu, error=mensaje)
    flash(request, mensaje, "error")
    return RedirectResponse(f"/apu/{apu.id}", status_code=303)


# Página de la receta
# ==========================================

@router.get("/apu/{apu_id}")
def mostrarReceta(
    apu_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    return templates.TemplateResponse(
        request=request, name="apu_receta.html", context=_contexto(session, usuario, apu),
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
    están en la receta del APU (para cambiarlos se edita su cantidad)."""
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
            f"«{material.name}» ya está en la receta: cambia su cantidad en la tabla.",
        )

    session.add(DetalleAPU(id_apu=apu.id, id_material=material.id, cantidad=cant))
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return _error(request, usuario, session, apu, "No se pudo agregar el recurso.")
    return _despuesDeCambiar(request, usuario, session, apu, f"Recurso {material.code} agregado.")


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
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    detalle = _lineaDelApu(session, apu, detalle_id)
    if detalle is None:
        return _error(request, usuario, session, apu, "La línea de la receta ya no existe.")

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
    apu = session.get(APU, apu_id)
    if apu is None:
        flash(request, "El APU solicitado no existe.", "error")
        return RedirectResponse("/apu", status_code=303)
    detalle = _lineaDelApu(session, apu, detalle_id)
    if detalle is None:
        return _error(request, usuario, session, apu, "La línea de la receta ya no existe.")

    session.delete(detalle)
    return _despuesDeCambiar(request, usuario, session, apu, "Recurso quitado de la receta.")
