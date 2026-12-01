"""
items.py — Ítems de un presupuesto: agregar APU (asignación de recursos), cambiar cantidad y quitar.

EN SIMPLE
    Es la pantalla de detalle de un presupuesto. Se busca un APU del catálogo,
    se indica la cantidad (acepta decimales) y se agrega. El valor unitario NO
    se escribe: es el costo de la asignación de recursos del APU. Debajo se ven los ítems ya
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
    recalcularPresupuesto (toma el costo vigente de la asignación de recursos) -> commit.

    Dos modos de respuesta para agregar/cambiar/quitar:
      - HTMX (detalle o modal "Editar presupuesto"): devuelve solo el panel
        partials/presupuesto/items.html ya actualizado (los errores también,
        con 200 para que HTMX los muestre) y dispara "recargar-presupuestos"
        para refrescar el listado de presupuestos que queda detrás del modal.
      - Normal (sin JavaScript): redirección 303 al detalle, o la página con
        el error (400).
"""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlmodel import Session, select

from app.core.calculos import costoApu, costosApus, recalcularPresupuesto, resumenCostos
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.permisos import ROLES_PRESUPUESTOS_EDICION
from app.core.flash import flash, redirigirHtmx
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
    """URL de la página de ítems (APU) de un presupuesto."""
    return f"/presupuestos/{presupuesto_id}/items"


def _mensajeNoEditable(presupuesto: Presupuesto) -> str:
    """Mensaje cuando se intenta tocar ítems de un presupuesto ya aprobado (RN-06: precios congelados)."""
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


def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _vista(valor: str | None) -> str:
    """Dónde está el panel: "modal" (Editar presupuesto) o "detalle" (página)."""
    return "modal" if valor == "modal" else "detalle"


def contextoItems(
    session: Session,
    presupuesto: Presupuesto,
    vista: str = "detalle",
    *,
    datos: dict | None = None,
    apu: APU | None = None,
    error: str | None = None,
    aviso: str | None = None,
    resaltar_item_id: int | None = None,
) -> dict:
    """Variables que necesita partials/presupuesto/items.html.

    Lo usa también routers/presupuestos.py para mostrar el panel en el modal de edición.
    """
    return {
        "presupuesto": presupuesto,
        "items": _itemsDelPresupuesto(session, presupuesto),
        "vista": _vista(vista),
        "datos": datos,
        "apu": apu,
        "costo_apu": costoApu(session, apu) if apu else None,
        "error": error,
        "aviso": aviso,
        "costos": resumenCostos(presupuesto),
        "resaltar_item_id": resaltar_item_id,
    }


def _renderPanel(request: Request, session: Session, presupuesto: Presupuesto, vista: str, **extra):
    """Respuesta HTMX: el panel de ítems actualizado (+ totales del detalle, fuera de banda)."""
    contexto = contextoItems(session, presupuesto, vista, **extra)
    contexto["oob_totales"] = contexto["vista"] == "detalle"
    respuesta = templates.TemplateResponse(
        request=request,
        name="partials/presupuesto/items.html",
        context=contexto,
    )
    # El listado de presupuestos (si está en pantalla, detrás del modal) recalcula sus totales
    respuesta.headers["HX-Trigger"] = "recargar-presupuestos"
    return respuesta


def _volverAlListado(request: Request, mensaje: str):
    """"Guardar y salir": aviso + listado de presupuestos (HX-Redirect con HTMX)."""
    flash(request, mensaje, "success")
    if _esHtmx(request):
        return redirigirHtmx(LISTA_URL)
    return RedirectResponse(LISTA_URL, status_code=303)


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
            "costos": resumenCostos(presupuesto),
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
    """Al elegir un APU, devuelve su ficha (unidad y valor de la asignación de recursos) para el formulario."""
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
    # None (y no "1") por defecto: FastAPI cambia un campo vacío por su valor por
    # defecto, y una cantidad borrada no debe guardarse como 1.
    cantidad: str | None = Form(None),
    descripcion: str = Form(""),
    vista: str = Form("detalle"),
    salir: str = Form(""),
    session: Session = Depends(getSession),
):
    """Agrega un APU al presupuesto y recalcula sus totales.

    Con `salir` ("Guardar y salir"): si hay un APU seleccionado lo agrega y
    después vuelve al listado; si no hay ninguno, vuelve directo (cada cambio
    ya quedó guardado al hacerlo). Si hay un error, se queda para mostrarlo.
    """
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    if salir and not id_apu.strip():
        return _volverAlListado(request, f"Presupuesto {presupuesto.code} guardado.")

    datos = {"cantidad": cantidad or "", "descripcion": descripcion}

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
        error = f"El APU {apu_valido.code} no tiene recursos asignados (costo $ 0). Agrégale recursos primero."
    elif cant is None:
        error = MENSAJE_CANTIDAD
    elif len(descripcion.strip()) > 500:
        error = "La descripción no puede superar los 500 caracteres."

    if error:
        if _esHtmx(request):
            return _renderPanel(request, session, presupuesto, vista, datos=datos, apu=apu_valido, error=error)
        return _renderDetalle(
            request, usuario, presupuesto, session,
            datos=datos, apu=apu_valido, error=error, status_code=400,
        )

    item = DetallePresupuesto(
        id_presupuesto=presupuesto.id_presupuesto,
        id_apu=apu_valido.id,
        unit=apu_valido.unit,                  # copia de la unidad del APU
        cantidad=cant,
        estimated_unit_cost=0,                 # lo completa recalcularPresupuesto (asignación de recursos)
        subtotal=0,
        descripcion=descripcion.strip() or None,
    )
    session.add(item)
    # flush: envía el INSERT (sin confirmar) para que el recálculo ya "vea" el ítem
    session.flush()
    recalcularPresupuesto(session, presupuesto)
    session.commit()

    mensaje = f"APU {apu_valido.code} agregado al presupuesto."
    if salir:
        return _volverAlListado(request, f"{mensaje} Presupuesto {presupuesto.code} guardado.")
    if _esHtmx(request):
        return _renderPanel(request, session, presupuesto, vista, aviso=mensaje, resaltar_item_id=item.id)
    flash(request, mensaje, "success")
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
    cantidad: str | None = Form(None),
    descripcion: str | None = Form(None),
    vista: str = Form("detalle"),
    session: Session = Depends(getSession),
):
    """Cambia la cantidad (y la descripción) de un ítem y recalcula el presupuesto."""
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    item = _itemDelPresupuesto(session, presupuesto, item_id)
    cant = convertirCantidad(cantidad, CANTIDAD_MAXIMA)

    error = None
    if item is None:
        error = "El ítem solicitado no existe."
    elif not presupuesto.es_editable:
        error = _mensajeNoEditable(presupuesto)
    elif cant is None:
        error = MENSAJE_CANTIDAD
    elif descripcion is not None and len(descripcion.strip()) > 500:
        error = "La descripción no puede superar los 500 caracteres."
    else:
        item.cantidad = cant
        if descripcion is not None:
            item.descripcion = descripcion.strip() or None
        session.add(item)
        session.flush()
        recalcularPresupuesto(session, presupuesto)
        session.commit()

    mensaje = "Ítem actualizado correctamente."
    if _esHtmx(request):
        return _renderPanel(
            request, session, presupuesto, vista,
            error=error, aviso=None if error else mensaje,
            resaltar_item_id=None if error else item_id,
        )
    flash(request, error or mensaje, "error" if error else "success")
    destino = _detalleUrl(presupuesto_id)
    return RedirectResponse(destino if item is None else f"{destino}#item-{item_id}", status_code=303)


@router.post("/presupuestos/{presupuesto_id}/items/{item_id}/eliminar")
def eliminarItem(
    presupuesto_id: int,
    item_id: int,
    request: Request,
    usuario: CurrentUser,
    vista: str = Form("detalle"),
    session: Session = Depends(getSession),
):
    """Quita un ítem del presupuesto (solo en elaboración) y recalcula los totales."""
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    item = _itemDelPresupuesto(session, presupuesto, item_id)
    error = None
    if item is None:
        error = "El ítem solicitado no existe."
    elif not presupuesto.es_editable:
        error = _mensajeNoEditable(presupuesto)
    else:
        session.delete(item)
        session.flush()
        recalcularPresupuesto(session, presupuesto)
        session.commit()

    mensaje = "Ítem quitado del presupuesto."
    if _esHtmx(request):
        return _renderPanel(
            request, session, presupuesto, vista,
            error=error, aviso=None if error else mensaje,
        )
    flash(request, error or mensaje, "error" if error else "success")
    return RedirectResponse(_detalleUrl(presupuesto_id), status_code=303)
