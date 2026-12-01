"""
seguimiento.py — Control de Seguimiento de presupuestos (costo real vs APU).

EN SIMPLE
    Cuando un presupuesto se aprueba, sus precios quedan congelados y empieza
    el seguimiento: para cada APU del presupuesto se ve el VALOR DEL APU (lo
    presupuestado) y SEFEL registra el VALOR REAL (lo que realmente costó).
    El SALDO es la diferencia: positivo = sobra; negativo = sobrecosto.

    Los presupuestos se ven separados por estado: Aprobado, En ejecución y
    Terminado (una pestaña por estado, más "Todos").

TÉCNICO
    Rutas (lectura: ROLES_PRESUPUESTOS_LECTURA, VIEWER incluido):
      GET  /seguimiento?estado=&q=                     lista por estado
      GET  /seguimiento/{id}                           detalle por ítem
      POST /seguimiento/{id}/items/{item_id}           guardar costo real (botón lápiz)
    Al guardar con HTMX se responde la fila actualizada y, fuera de banda
    (hx-swap-oob), las tarjetas de totales y la tabla por categoría.
    Los cálculos (estimado, real, diferencia, avance) están en
    app/core/calculos.py: diferenciaCostos / lineaSeguimiento / resumenCostos.
"""
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app.core.calculos import (
    calcularSaldo,
    lineaSeguimiento,
    lineasSeguimiento,
    recalcularPresupuesto,
    resumenCostos,
    totalesPorCategoria,
)
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.flash import flash
from app.core.permisos import ROLES_PRESUPUESTOS_LECTURA, UsuarioPresupuestosEdicion
from app.core.validaciones import convertirMonto
from app.models.apu import APU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.presupuesto import (
    ESTADOS_SEGUIMIENTO,
    ETIQUETAS_ESTADO,
    Presupuesto,
)
from app.templates import templates

router = APIRouter(
    tags=["seguimiento"],
    dependencies=[Depends(requireRoles(*ROLES_PRESUPUESTOS_LECTURA))],
)

LISTA_URL = "/seguimiento"
VALOR_REAL_MAXIMO = 100_000_000_000   # 100 mil millones: evita errores de tipeo


def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _totales(presupuestos: list[Presupuesto]) -> dict:
    """Suma de los presupuestos visibles en la lista: valor de los APU, valor real y saldo."""
    valor_apu = sum(p.total_cotizado for p in presupuestos)
    valor_real = sum(p.total_real for p in presupuestos)
    return {
        "cantidad": len(presupuestos),
        "valor_apu": valor_apu,
        "valor_real": valor_real,
        "saldo": calcularSaldo(valor_apu, valor_real),
    }


@router.get("/seguimiento")
def listar(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
    estado: str = "",
    q: str = "",
):
    """Lista de presupuestos con seguimiento, filtrada por estado (pestañas) y texto."""
    estados = [e.value for e in ESTADOS_SEGUIMIENTO]
    if estado not in estados:
        estado = ""

    todos = session.exec(
        select(Presupuesto)
        .where(Presupuesto.status.in_(ESTADOS_SEGUIMIENTO))
        .order_by(Presupuesto.updated_at.desc(), Presupuesto.id_presupuesto.desc())
    ).all()

    texto = q.strip().casefold()
    visibles = [
        p for p in todos
        if (not estado or p.status.value == estado)
        and (not texto or texto in f"{p.code} {p.client_name} {p.description}".casefold())
    ]
    conteo = {e: sum(1 for p in todos if p.status.value == e) for e in estados}

    return templates.TemplateResponse(
        request=request,
        name="partials/seguimiento/tabla.html" if _esHtmx(request) else "seguimiento.html",
        context={
            "usuario": usuario,
            "presupuestos": visibles,
            "totales": _totales(visibles),
            "estado": estado,
            "estados": estados,
            "etiquetas_estado": ETIQUETAS_ESTADO,
            "conteo": conteo,
            "total_todos": len(todos),
            "q": q,
        },
    )


def _contextoDetalle(session: Session, usuario, presupuesto: Presupuesto) -> dict:
    """Datos de la vista de seguimiento de un presupuesto.

    - lineas: cada ítem con estimado, real, diferencia y avance (calculos.lineasSeguimiento).
    - categorias: los mismos totales agrupados por categoría de APU.
    - costos: resumen del presupuesto completo (calculos.resumenCostos).
    """
    return {
        "usuario": usuario,
        "presupuesto": presupuesto,
        "lineas": lineasSeguimiento(session, presupuesto),
        "categorias": totalesPorCategoria(session, presupuesto),
        "costos": resumenCostos(presupuesto),
        "etiquetas_estado": ETIQUETAS_ESTADO,
    }


@router.get("/seguimiento/{presupuesto_id}")
def mostrarDetalle(
    presupuesto_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /seguimiento/{id}: seguimiento ítem por ítem de un presupuesto.

    En simple: por cada APU se ve lo presupuestado, lo gastado y la diferencia.
    Si el presupuesto sigue En elaboración no hay nada que seguir: se redirige a su detalle.
    """
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    if not presupuesto.tiene_seguimiento:
        flash(
            request,
            f"El presupuesto {presupuesto.code} está {presupuesto.etiqueta_estado}: "
            "apruébalo para empezar su seguimiento.",
            "warning",
        )
        return RedirectResponse(f"/presupuestos/{presupuesto_id}/items", status_code=303)

    return templates.TemplateResponse(
        request=request,
        name="seguimiento_detalle.html",
        context=_contextoDetalle(session, usuario, presupuesto),
    )


@router.post("/seguimiento/{presupuesto_id}/items/{item_id}")
def guardarValorReal(
    presupuesto_id: int,
    item_id: int,
    request: Request,
    usuario: UsuarioPresupuestosEdicion,
    valor_real: str = Form(""),
    session: Session = Depends(getSession),
):
    """Guarda el valor real de un ítem y recalcula total real y saldo del presupuesto."""
    destino = f"{LISTA_URL}/{presupuesto_id}"
    presupuesto = session.get(Presupuesto, presupuesto_id)
    if presupuesto is None:
        flash(request, "El presupuesto solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    item = session.get(DetallePresupuesto, item_id)
    error = None
    if item is None or item.id_presupuesto != presupuesto.id_presupuesto:
        error = "El ítem solicitado no existe."
    elif not presupuesto.tiene_seguimiento:
        error = "Solo se registran valores reales en presupuestos aprobados, en ejecución o terminados."
    else:
        # Vacío = 0 (todavía sin gasto registrado)
        monto = convertirMonto(valor_real) if valor_real.strip() else 0
        if monto is None or monto > VALOR_REAL_MAXIMO:
            error = "El valor real debe ser un monto entero mayor o igual a 0 (CLP)."

    if error:
        if _esHtmx(request) and item is not None and item.id_presupuesto == presupuesto.id_presupuesto:
            session.refresh(item)
            return _respuestaFila(request, usuario, session, presupuesto, item, error=error)
        flash(request, error, "error")
        return RedirectResponse(destino, status_code=303)

    item.real_subtotal = monto
    session.add(item)
    session.flush()
    recalcularPresupuesto(session, presupuesto)
    session.commit()
    flash(request, "Valor real guardado.", "success")

    if _esHtmx(request):
        return _respuestaFila(request, usuario, session, presupuesto, item)
    return RedirectResponse(f"{destino}#item-{item_id}", status_code=303)


def _respuestaFila(
    request: Request, usuario, session: Session, presupuesto: Presupuesto, item,
    error: str | None = None,
):
    """Fila del ítem + (fuera de banda) tarjetas de totales y tabla por categoría.

    Así toda la pantalla queda al día con cada cambio, sin recargar. Con
    `error`, la fila vuelve con la edición abierta y el mensaje debajo.
    """
    apu = session.get(APU, item.id_apu)
    return templates.TemplateResponse(
        request=request,
        name="partials/seguimiento/fila.html",
        context={
            "usuario": usuario,
            "presupuesto": presupuesto,
            "linea": lineaSeguimiento(item, apu),
            "costos": resumenCostos(presupuesto),
            "categorias": totalesPorCategoria(session, presupuesto),
            "totales_oob": True,
            "error_fila": error,
        },
    )


def urlSeguimiento(estado: str = "", q: str = "") -> str:
    """Para enlaces desde otras vistas (p. ej. el dashboard)."""
    parametros = urlencode({k: v for k, v in {"estado": estado, "q": q}.items() if v})
    return f"{LISTA_URL}?{parametros}" if parametros else LISTA_URL
