"""
materiales.py — Base de Datos de recursos: listar, crear, editar, activar/desactivar.

EN SIMPLE
    Es la pestaña "Base de Datos" (la hoja BASE DE DATOS del Excel): todos los
    insumos con su unidad y costo, separados por categoría fija (Materiales,
    Recurso humano, Maquinaria y equipo, Proveedores). Desde aquí se mantienen
    los precios; los APU (asignación de recursos) los usan.

    - Al crear un recurso, el código se asigna solo (MAT-0001, RH-0001...).
    - No se puede repetir un nombre dentro de la misma categoría.
    - Al editar, código, nombre y categoría quedan bloqueados: solo cambian
      unidad, costo y descripción.
    - Recurso humano no se trata como un material: se registra el cargo y su
      valor por hora hombre, día o mes (la unidad se elige de una lista).
    - Si cambia el costo, se recalculan los presupuestos EN ELABORACIÓN que
      usan APU con ese recurso (los aprobados no cambian: precios congelados).
    - No se borra: se desactiva.

TÉCNICO
    Rutas (todas exigen ROLES_BASE_DATOS, puesto en el router):
      GET  /base-datos                   lista (página o solo la tabla si es HTMX)
      GET  /base-datos/nuevo             formulario de creación
      POST /base-datos                   crear
      GET  /base-datos/{id}/editar       formulario de edición
      POST /base-datos/{id}              guardar edición
      POST /base-datos/{id}/estado       activar/desactivar
    Mismo patrón HTMX/normal que apu.py (modal, HX-Retarget, cerrar-modal-*).
"""
from datetime import datetime, timezone
from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import func
from sqlmodel import Session, select

from app.core.calculos import apusQueUsanMateriales, recalcularBorradoresConApus
from app.core.codigos import conGuardadoReintentando, siguienteCodigoMaterial
from app.core.db import getSession
from app.core.dependencies import CurrentUser, requireRoles
from app.core.flash import flash
from app.core.permisos import ROLES_BASE_DATOS
from app.core.validaciones import mensajeDe
from app.models.detalle_apu import DetalleAPU
from app.models.material import (
    ETIQUETAS_CATEGORIA,
    CategoriaRecurso,
    Material,
    MaterialEdicionValidacion,
    MaterialValidacion,
    esRecursoHumano,
    validarUnidadRecursoHumano,
)
from app.templates import templates

router = APIRouter(
    tags=["base-datos"],
    dependencies=[Depends(requireRoles(*ROLES_BASE_DATOS))],
)

MATERIALES_POR_PAGINA = 15
LISTA_URL = "/base-datos"
CONTENEDOR = "#contenido-base-datos"
EVENTO_CERRAR = "cerrar-modal-base-datos"

NOMBRES_CAMPOS = {
    "name": ("El nombre", 150),
    "unit": ("La unidad", 30),
}


# Utilidades
# ==========================================

def _esHtmx(request: Request) -> bool:
    """¿La petición viene de HTMX? (cabecera HX-Request: true).

    En simple: decide si se responde solo un trozo de página (fragmento) o la página completa.
    """
    return request.headers.get("HX-Request") == "true"


def _resumen(todos: list[Material]) -> dict:
    """Tarjetas: total, activos y cuántos hay por categoría."""
    por_categoria = {c.value: 0 for c in CategoriaRecurso}
    for material in todos:
        por_categoria[getattr(material.category, "value", material.category)] += 1
    return {
        "registrados": len(todos),
        "activos": sum(1 for m in todos if m.is_active),
        "por_categoria": [
            {"categoria": clave, "etiqueta": ETIQUETAS_CATEGORIA[clave], "cantidad": cantidad}
            for clave, cantidad in por_categoria.items()
        ],
    }


def _filtrar(todos: list[Material], q: str, categoria: str, estado: str) -> list[Material]:
    """Filtra por texto (código o nombre), categoría fija y estado."""
    texto = q.strip().casefold()
    resultado = []
    for material in todos:
        if texto and texto not in f"{material.code} {material.name}".casefold():
            continue
        if categoria and getattr(material.category, "value", material.category) != categoria:
            continue
        if estado == "activo" and not material.is_active:
            continue
        if estado == "inactivo" and material.is_active:
            continue
        resultado.append(material)
    return resultado


def _mensajeError(exc: ValidationError) -> str:
    """Primer error de pydantic traducido a español."""
    error = exc.errors()[0]
    campo, tipo = error["loc"][0], error["type"]
    if mensajeDe(error):
        return mensajeDe(error)
    if campo == "unit_cost":
        if tipo == "int_parsing":
            return "El costo unitario debe ser un número entero (CLP)."
        return "El costo unitario no puede ser negativo."
    if campo == "category":
        return "Selecciona una categoría de la lista."
    if campo in NOMBRES_CAMPOS:
        nombre, largo = NOMBRES_CAMPOS[campo]
        if tipo == "string_too_long":
            return f"{nombre} no puede superar los {largo} caracteres."
        return f"Revisa el campo {nombre.lower()}."
    return "Revisa los datos ingresados."


def nombreRepetido(
    session: Session, nombre: str, categoria: str, excluir_id: int | None = None
) -> Material | None:
    """Recurso con el mismo nombre en la misma categoría (sin distinguir mayúsculas)."""
    categoria = CategoriaRecurso(getattr(categoria, "value", categoria))
    consulta = select(Material).where(
        Material.category == categoria,
        func.lower(Material.name) == nombre.lower(),
    )
    if excluir_id is not None:
        consulta = consulta.where(Material.id != excluir_id)
    encontrado = session.exec(consulta).first()
    if encontrado is not None:
        return encontrado
    # lower() de SQLite solo convierte ASCII: se compara también en Python
    # para que "Ñandú" y "ñandú" cuenten como el mismo nombre.
    for material in session.exec(select(Material).where(Material.category == categoria)).all():
        if material.id != excluir_id and material.name.casefold() == nombre.casefold():
            return material
    return None


def crearRecurso(session: Session, escrito: dict) -> tuple[Material | None, str | None]:
    """Valida y guarda un recurso nuevo. Devuelve (recurso, None) o (None, mensaje de error).

    La usan la Base de Datos (POST /base-datos) y la creación rápida desde la
    Asignación de Materiales y Recursos de un APU (POST /apu/{id}/recursos/nuevo),
    así ambas aplican las mismas reglas: datos válidos, sin nombre repetido en
    la categoría y código correlativo por categoría (MAT-0001...). Hace commit.
    """
    try:
        datos = MaterialValidacion.model_validate(escrito).model_dump()
    except ValidationError as exc:
        return None, _mensajeError(exc)

    categoria = datos["category"].value
    if esRecursoHumano(categoria):
        error = validarUnidadRecursoHumano(datos["unit"])
        if error:
            return None, error
    repetido = nombreRepetido(session, datos["name"], categoria)
    if repetido is not None:
        return None, (
            f"Ya existe el recurso «{repetido.name}» ({repetido.code}) en "
            f"{ETIQUETAS_CATEGORIA[categoria]}. No se puede duplicar."
        )

    nuevo = Material(**datos, code="")
    if not conGuardadoReintentando(session, nuevo, lambda: siguienteCodigoMaterial(session, categoria)):
        return None, "No se pudo guardar. Comprueba que el nombre no esté repetido en la categoría."
    return nuevo, None


def _renderFormulario(
    request: Request,
    usuario,
    material,
    modo: str,
    error: str | None = None,
    status_code: int = 200,
):
    """Formulario (fragmento del modal o página completa).

    `material` es None (crear), un Material (editar) o un dict con lo escrito.
    """
    return templates.TemplateResponse(
        request=request,
        name=(
            "partials/base_datos/formulario.html" if _esHtmx(request)
            else "base_datos/formulario.html"
        ),
        status_code=status_code,
        context={
            "usuario": usuario,
            "material": material,
            "modo": modo,
            "error": error,
            "categorias": ETIQUETAS_CATEGORIA,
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
    """Listado completo o solo la tabla (HTMX). Orden: categoría y código."""
    todos = session.exec(
        select(Material).order_by(Material.category, Material.code)
    ).all()
    filtrados = _filtrar(todos, q, categoria, estado)

    total = len(filtrados)
    paginas = max(1, ceil(total / MATERIALES_POR_PAGINA))
    if resaltar_id is not None:
        posicion = next((i for i, m in enumerate(filtrados) if m.id == resaltar_id), None)
        if posicion is not None:
            pagina = posicion // MATERIALES_POR_PAGINA + 1
    pagina = min(max(pagina, 1), paginas)
    inicio = (pagina - 1) * MATERIALES_POR_PAGINA
    visibles = filtrados[inicio:inicio + MATERIALES_POR_PAGINA]

    filtros = {k: v for k, v in {"q": q, "categoria": categoria, "estado": estado}.items() if v}
    base_url = LISTA_URL + "?" + (urlencode(filtros) + "&" if filtros else "")

    # Cuántas asignaciones de recursos usan cada recurso visible (para avisar al desactivar)
    usos = dict(session.exec(
        select(DetalleAPU.id_material, func.count())
        .where(DetalleAPU.id_material.in_([m.id for m in visibles] or [0]))
        .group_by(DetalleAPU.id_material)
    ).all())

    return templates.TemplateResponse(
        request=request,
        name="partials/base_datos/tabla.html" if _esHtmx(request) else "base_datos.html",
        context={
            "usuario": usuario,
            "materiales": visibles,
            "usos": usos,
            "resumen": _resumen(todos),
            "categorias": ETIQUETAS_CATEGORIA,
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


def _respuestaGuardado(request, usuario, session, material_id: int):
    """Tras crear/editar: tabla actualizada (HTMX) o redirección (normal)."""
    if _esHtmx(request):
        respuesta = _renderLista(request, usuario, session, resaltar_id=material_id)
        respuesta.headers["HX-Retarget"] = CONTENEDOR
        respuesta.headers["HX-Reswap"] = "innerHTML"
        # Cerrar el modal DESPUÉS del swap (si no, HTMX descarta el reemplazo)
        respuesta.headers["HX-Trigger-After-Settle"] = EVENTO_CERRAR
        return respuesta
    return RedirectResponse(LISTA_URL, status_code=303)


# Listado
# ==========================================

@router.get("/base-datos")
def listar(
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
    q: str = "",
    categoria: str = "",
    estado: str = "",
    pagina: int = 1,
):
    """GET /base-datos. Al filtrar o paginar, HTMX pide solo la tabla."""
    return _renderLista(
        request, usuario, session, q=q, categoria=categoria, estado=estado, pagina=pagina,
    )


# Crear
# ==========================================

@router.get("/base-datos/nuevo")
def mostrarFormulario(request: Request, usuario: CurrentUser, categoria: str = ""):
    """Formulario vacío (la categoría puede venir preseleccionada desde el filtro)."""
    datos = {"category": categoria} if categoria in ETIQUETAS_CATEGORIA else None
    return _renderFormulario(request, usuario, datos, "crear")


@router.post("/base-datos")
def crear(
    request: Request,
    usuario: CurrentUser,
    name: str = Form(""),
    category: str = Form(""),
    unit: str = Form(""),
    unit_cost: str = Form(""),
    description: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /base-datos: valida, revisa nombre repetido en la categoría y guarda con código correlativo."""
    escrito = {
        "name": name, "category": category, "unit": unit,
        "unit_cost": unit_cost, "description": description,
    }
    estado_error = 200 if _esHtmx(request) else 400

    nuevo, error = crearRecurso(session, escrito)
    if error:
        return _renderFormulario(request, usuario, escrito, "crear", error, estado_error)

    flash(request, f"Recurso {nuevo.code} creado correctamente.", "success")
    return _respuestaGuardado(request, usuario, session, nuevo.id)


# Editar (solo unidad, costo y descripción)
# ==========================================

@router.get("/base-datos/{material_id}/editar")
def mostrarEdicion(
    material_id: int,
    request: Request,
    usuario: CurrentUser,
    session: Session = Depends(getSession),
):
    """GET /base-datos/{id}/editar: formulario de edición de un recurso.

    Código, nombre y categoría quedan bloqueados; se editan unidad, costo y descripción.
    """
    material = session.get(Material, material_id)
    if material is None:
        flash(request, "El recurso solicitado no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)
    return _renderFormulario(request, usuario, material, "editar")


@router.post("/base-datos/{material_id}")
def actualizar(
    material_id: int,
    request: Request,
    usuario: CurrentUser,
    unit: str = Form(""),
    unit_cost: str = Form(""),
    description: str = Form(""),
    session: Session = Depends(getSession),
):
    """POST /base-datos/{id}: código, nombre y categoría se ignoran aunque se envíen.

    Si cambia el costo, se recalculan los presupuestos en elaboración afectados.
    """
    material = session.get(Material, material_id)
    if material is None:
        flash(request, "El recurso solicitado ya no existe.", "error")
        return RedirectResponse(LISTA_URL, status_code=303)

    escrito = {"unit": unit, "unit_cost": unit_cost, "description": description}
    try:
        datos = MaterialEdicionValidacion.model_validate(escrito).model_dump()
    except ValidationError as exc:
        # Se muestran los datos bloqueados del recurso + lo escrito
        vista = {
            "id": material.id, "code": material.code, "name": material.name,
            "category": getattr(material.category, "value", material.category),
            **escrito,
        }
        return _renderFormulario(
            request, usuario, vista, "editar", _mensajeError(exc),
            200 if _esHtmx(request) else 400,
        )

    if esRecursoHumano(material.category):
        error = validarUnidadRecursoHumano(datos["unit"], actual=material.unit)
        if error:
            vista = {
                "id": material.id, "code": material.code, "name": material.name,
                "category": getattr(material.category, "value", material.category),
                **escrito,
            }
            return _renderFormulario(
                request, usuario, vista, "editar", error, 200 if _esHtmx(request) else 400,
            )

    cambio_costo = datos["unit_cost"] != material.unit_cost
    for campo, valor in datos.items():
        setattr(material, campo, valor)
    material.updated_at = datetime.now(timezone.utc)
    session.add(material)

    recalculados = 0
    if cambio_costo:
        recalculados = recalcularBorradoresConApus(
            session, apusQueUsanMateriales(session, [material.id]),
        )
    session.commit()

    mensaje = f"Recurso {material.code} actualizado correctamente."
    if recalculados:
        mensaje += f" Se recalcularon {recalculados} presupuesto(s) en elaboración."
    flash(request, mensaje, "success")
    return _respuestaGuardado(request, usuario, session, material.id)


# Activar / desactivar
# ==========================================

@router.post("/base-datos/{material_id}/estado")
def cambiarEstado(
    material_id: int,
    request: Request,
    usuario: CurrentUser,
    q: str = Form(""),
    categoria: str = Form(""),
    estado: str = Form(""),
    pagina: int = Form(1),
    session: Session = Depends(getSession),
):
    """Invierte activo <-> inactivo. Un recurso inactivo no se puede agregar a
    asignaciones de recursos nuevas; las asignaciones de recursos que ya lo tienen lo conservan."""
    material = session.get(Material, material_id)
    if material is None:
        flash(request, "El recurso solicitado no existe.", "error")
    else:
        material.is_active = not material.is_active
        material.updated_at = datetime.now(timezone.utc)
        session.add(material)
        session.commit()
        flash(
            request,
            f"El recurso '{material.code}' ahora está "
            f"{'activo' if material.is_active else 'inactivo'}.",
            "success",
        )

    if _esHtmx(request):
        respuesta = _renderLista(
            request, usuario, session, q=q, categoria=categoria, estado=estado, pagina=pagina,
        )
        respuesta.headers["HX-Retarget"] = CONTENEDOR
        respuesta.headers["HX-Reswap"] = "innerHTML"
        return respuesta

    parametros = urlencode({
        k: v for k, v in {"q": q, "categoria": categoria, "estado": estado, "pagina": pagina}.items()
        if v not in ("", None)
    })
    destino = f"{LISTA_URL}?{parametros}" if parametros else LISTA_URL
    return RedirectResponse(f"{destino}#material-{material_id}", status_code=303)
