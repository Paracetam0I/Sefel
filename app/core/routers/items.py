"""
items.py — Ítems de un presupuesto: agregar APU (recetas), cambiar cantidad y quitar.

EN SIMPLE
    Es la pantalla de detalle de un presupuesto. Se busca un APU del catálogo,
    se indica la cantidad (acepta decimales) y se agrega. El valor unitario NO
    se escribe: es el costo de la receta del APU. Debajo se ven los ítems ya
    agregados con su subtotal; mientras el presupuesto está En elaboración se
    puede cambiar la cantidad o quitar un ítem. Cada cambio recalcula los
    totales.
    Un presupuesto aprobado (o en ejecución/terminado) se ve en modo lectura:
    sus precios están congelados y su avance se registra en Seguimiento.

TÉCNICO
    Rutas (todas exigen rol de edición de presupuestos, puesto en el router):
      GET  /api/apu/buscar?q=...                        fragmento HTMX con resultados
      GET  /api/apu/{id}/autocompletar                  fragmento HTMX con el APU elegido
      GET  /presupuestos/{id}/items                     página de detalle (ítems)
      GET  /presupuestos/{id}/items/nuevo               alias de la anterior
      POST /presupuestos/{id}/items                     agregar ítem
      POST /presupuestos/{id}/items/{item_id}           cambiar cantidad/descripción
      POST /presupuestos/{id}/items/{item_id}/eliminar  quitar ítem
    Flujo al guardar: validar -> crear DetallePresupuesto -> flush ->
    recalcularPresupuesto (toma el costo vigente de la receta) -> commit.
"""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlmodel import Session, select

from app.core.calculos import costoApu, costosApus, recalcularPresupuesto
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.permisos import ROLES_PRESUPUESTOS_EDICION
from app.core.flash import flash
from app.core.validaciones import convertirCantidad
from app.models.apu import APU
from app.models.detalle_apu import DetalleAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import Presupuesto
from app.templates import templates


# Solo los roles que arman presupuestos pueden agregar ítems (y buscar APUs para ello)
router = APIRouter(
    tags=["items"],
    dependencies=[Depends(requireRoles(*ROLES_PRESUPUESTOS_EDICION))],
)

LISTA_URL = "/presupuestos"
MAX_RESULTADOS = 8  # máximo de APU que muestra el buscador
CANTIDAD_MAXIMA = 10_000_000
MENSAJE_CANTIDAD = "La cantidad debe ser un número mayor que 0 (acepta decimales, p. ej. 12,5)."


# Utilidades
# ==========================================

def _detalleUrl(presupuesto_id: int) -> str:
    return f"/presupuestos/{presupuesto_id}/items"


def _mensajeNoEditable(presupuesto: Presupuesto) -> str:
    return (
        f"El presupuesto está {presupuesto.etiqueta_estado}: sus ítems y precios "
        "están congelados. Registra el avance en Seguimiento."
    )


def _itemsDelPresupuesto(session: Session, presupuesto: Presupuesto) -> list:
    """Ítems del presupuesto junto a su APU, para listarlos bajo el formulario."""
    return session.exec(
        select(DetallePresupuesto, APU)
        .join(APU, APU.id == DetallePresupuesto.id_apu)
        .where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
        .order_by(DetallePresupuesto.id)
    ).all()


def _renderDetalle(
    request: Request,
    usuario,
    presupuesto: Presupuesto,
    session: Session,
    datos: dict | None = None,
    apu: APU | None = None,
    error: str | None = None,
    status_code: int = 200,
):
    """Dibuja presupuesto_detalle.html. `datos` y `error` re-muestran lo escrito tras un error."""
    return templates.TemplateResponse(
        request=request,
        name="presupuesto_detalle.html",
        context={
            "usuario": usuario,
            "presupuesto": presupuesto,
            "datos": datos,
            "apu": apu,
            "costo_apu": costoApu(session, apu) if apu else None,
            "error": error,
            "items": _itemsDelPresupuesto(session, presupuesto),
        },
        status_code=status_code,
    )


# Búsqueda y autocompletado de APU (fragmentos HTMX)
# ==========================================

@router.get("/api/apu/buscar")
def buscarApus(
    request: Request,
    session: Session = Depends(getSession),
    q: str = "",
):
    """Buscador en vivo: APU activos cuyo código o nombre contengan `q`, con su costo.

    autoescape=True hace que "%" o "_" escritos por el usuario se busquen
    literalmente y no como comodines de SQL.
    """
    termino = q.strip().lower()

    consulta = select(APU).where(APU.is_active.is_(True))
    if termino:
        consulta = consulta.where(
            or_(
                func.lower(APU.code).contains(termino, autoescape=True),
                func.lower(APU.name).contains(termino, autoescape=True),
            )
        )

    apus = session.exec(consulta.order_by(APU.name).limit(MAX_RESULTADOS)).all()
    return templates.TemplateResponse(
        request=request,
        name="partials/apu/buscar_resultados.html",
        context={
            "apus": apus,
            "costos": costosApus(session, [a.id for a in apus]),
            "q": q.strip(),
        },
    )


@router.get("/api/apu/{apu_id}/autocompletar")
def autocompletarApu(
    apu_id: int,
    request: Request,
    session: Session = Depends(getSession),
):
    """Al elegir un APU, devuelve su ficha (unidad y valor de la receta) para el formulario."""
    apu = session.get(APU, apu_id)
    if apu is None or not apu.is_active:
        raise HTTPException(status_code=404, detail="APU no encontrado")

    return templates.TemplateResponse(
        request=request,
        name="partials/apu/autocompletar_campos.html",
        context={"apu": apu, "costo_apu": costoApu(session, apu)},
    )


# Detalle del presupuesto
# ==========================================

@router.get("/presupuestos/{presupuesto_id}/items")
@router.get("/presupuestos/{presupuesto_id}/items/nuevo")
def mostrarDetalle(
    presupuesto_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """Página de detalle del presupuesto: ítems actuales y (en elaboración) el formulario."""
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    return _renderDetalle(request, usuario, presupuesto, session)


# Agregar ítem
# ==========================================

@router.post("/presupuestos/{presupuesto_id}/items")
def crearItem(
    presupuesto_id: int,
    request: Request,
    usuario: CurrentUser,
    id_apu: str = Form(""),
    cantidad: str = Form("1"),
    descripcion: str = Form(""),
    session: Session = Depends(getSession),
):
    """Agrega un APU al presupuesto y recalcula sus totales."""
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    datos = {"cantidad": cantidad, "descripcion": descripcion}

    try:
        apu = session.get(APU, int(id_apu))
    except ValueError:
        apu = None
    apu_valido = apu if apu is not None and apu.is_active else None
    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)

    error = None
    if not presupuesto.es_editable:
        error = _mensajeNoEditable(presupuesto)
    elif apu_valido is None:
        error = "Selecciona un APU activo del catálogo."
    elif session.exec(select(DetalleAPU.id).where(DetalleAPU.id_apu == apu_valido.id)).first() is None:
        error = f"El APU {apu_valido.code} no tiene receta (costo $ 0). Agrégale recursos primero."
    elif cant is None:
        error = MENSAJE_CANTIDAD
    elif len(descripcion.strip()) > 500:
        error = "La descripción no puede superar los 500 caracteres."

    if error:
        return _renderDetalle(
            request, usuario, presupuesto, session,
            datos=datos, apu=apu_valido, error=error, status_code=400,
        )

    item = DetallePresupuesto(
        id_presupuesto=presupuesto.id_presupuesto,
        id_apu=apu_valido.id,
        unit=apu_valido.unit,                  # copia de la unidad del APU
        cantidad=cant,
        estimated_unit_cost=0,                 # lo completa recalcularPresupuesto (receta)
        subtotal=0,
        descripcion=descripcion.strip() or None,
    )
    session.add(item)
    # flush: envía el INSERT (sin confirmar) para que el recálculo ya "vea" el ítem
    session.flush()
    recalcularPresupuesto(session, presupuesto)
    session.commit()

    flash(request, f"APU {apu_valido.code} agregado al presupuesto.", "success")
    return RedirectResponse(_detalleUrl(presupuesto.id_presupuesto), status_code=303)


# Editar / quitar ítem (solo en elaboración)
# ==========================================

def _itemDelPresupuesto(session: Session, presupuesto: Presupuesto, item_id: int):
    """El ítem, solo si pertenece a ESE presupuesto (evita tocar otro cambiando la URL)."""
    item = session.get(DetallePresupuesto, item_id)
    return item if item is not None and item.id_presupuesto == presupuesto.id_presupuesto else None


@router.post("/presupuestos/{presupuesto_id}/items/{item_id}")
def actualizarItem(
    presupuesto_id: int,
    item_id: int,
    request: Request,
    usuario: CurrentUser,
    cantidad: str = Form(...),
    descripcion: str | None = Form(None),
    session: Session = Depends(getSession),
):
    """Cambia la cantidad (y la descripción) de un ítem y recalcula el presupuesto."""
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    destino = _detalleUrl(presupuesto_id)
    item = _itemDelPresupuesto(session, presupuesto, item_id)
    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)

    if item is None:
        flash(request, "El ítem solicitado no existe.", "error")
        return RedirectResponse(destino, status_code=303)
    if not presupuesto.es_editable:
        flash(request, _mensajeNoEditable(presupuesto), "error")
    elif cant is None:
        flash(request, MENSAJE_CANTIDAD, "error")
    elif descripcion is not None and len(descripcion.strip()) > 500:
        flash(request, "La descripción no puede superar los 500 caracteres.", "error")
    else:
        item.cantidad = cant
        if descripcion is not None:
            item.descripcion = descripcion.strip() or None
        session.add(item)
        session.flush()
        recalcularPresupuesto(session, presupuesto)
        session.commit()
        flash(request, "Ítem actualizado correctamente.", "success")

    return RedirectResponse(f"{destino}#item-{item_id}", status_code=303)


@router.post("/presupuestos/{presupuesto_id}/items/{item_id}/eliminar")
def eliminarItem(
    presupuesto_id: int,
    item_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    item = _itemDelPresupuesto(session, presupuesto, item_id)
    if item is None:
        flash(request, "El ítem solicitado no existe.", "error")
    elif not presupuesto.es_editable:
        flash(request, _mensajeNoEditable(presupuesto), "error")
    else:
        session.delete(item)
        session.flush()
        recalcularPresupuesto(session, presupuesto)
        session.commit()
        flash(request, "Ítem quitado del presupuesto.", "success")

    return RedirectResponse(_detalleUrl(presupuesto_id), status_code=303)
