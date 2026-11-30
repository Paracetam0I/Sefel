"""
clientes.py — Buscador de clientes para el formulario de presupuestos.

EN SIMPLE
    Al escribir el cliente en un presupuesto aparece una lista con los
    clientes que coinciden (con su RUT, si lo tienen). Se elige uno, o se
    pulsa "Crear cliente nuevo" si no está. Si hay varios clientes con el
    mismo nombre, aparecen todos para elegir el correcto.

TÉCNICO
    GET /api/clientes/buscar?q=...  -> fragmento HTMX (partials/presupuesto/clientes.html)
    resolverCliente() la usa routers/presupuestos.py al guardar:
      - id_cliente enviado         -> ese cliente (debe existir y estar activo)
      - crear_cliente = "1"        -> crea uno nuevo con el nombre escrito
      - solo el nombre:
          0 coincidencias exactas  -> crea uno nuevo
          1 coincidencia exacta    -> usa ese
          2 o más                  -> error: hay que elegir uno de la lista
"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func
from sqlmodel import Session, select

from app.core.db import getSession
from app.core.dependencies import requireRoles
from app.core.permisos import ROLES_PRESUPUESTOS_EDICION
from app.core.validaciones import ErrorValidacion, normalizarTexto
from app.models.cliente import Cliente, validarNombreCliente, validarRut
from app.templates import templates

router = APIRouter(
    tags=["clientes"],
    dependencies=[Depends(requireRoles(*ROLES_PRESUPUESTOS_EDICION))],
)

MAX_RESULTADOS = 8


def clientesConNombre(session: Session, nombre: str) -> list[Cliente]:
    """Clientes activos con exactamente ese nombre (sin distinguir mayúsculas ni tildes compuestas)."""
    buscado = normalizarTexto(nombre).casefold()
    if not buscado:
        return []
    # lower() de SQLite solo cubre ASCII: se prefiltra en SQL y se confirma en Python
    candidatos = session.exec(
        select(Cliente).where(
            Cliente.is_active.is_(True),
            func.length(Cliente.name) == len(normalizarTexto(nombre)),
        )
    ).all()
    return [c for c in candidatos if normalizarTexto(c.name).casefold() == buscado]


def resolverCliente(
    session: Session,
    *,
    nombre: str,
    id_cliente: str = "",
    crear: bool = False,
    rut: str = "",
) -> tuple[Cliente | None, str | None]:
    """Decide qué cliente usar al guardar un presupuesto.

    Devuelve (cliente, None) o (None, mensaje_de_error). Un cliente nuevo se
    agrega a la sesión pero NO se confirma (lo hace el commit del presupuesto).
    """
    if id_cliente.strip():
        try:
            cliente = session.get(Cliente, int(id_cliente))
        except ValueError:
            cliente = None
        if cliente is None or not cliente.is_active:
            return None, "El cliente seleccionado ya no existe. Búscalo de nuevo."
        return cliente, None

    try:
        nombre_valido = validarNombreCliente(nombre)
        rut_valido = validarRut(rut)
    except ErrorValidacion as exc:
        return None, str(exc)

    iguales = clientesConNombre(session, nombre_valido)
    if not crear:
        if len(iguales) == 1:
            return iguales[0], None
        if len(iguales) > 1:
            return None, (
                f"Hay {len(iguales)} clientes llamados «{nombre_valido}». "
                "Elige el correcto en la lista o pulsa «Crear cliente nuevo»."
            )

    if rut_valido and session.exec(select(Cliente).where(Cliente.rut == rut_valido)).first():
        return None, f"Ya existe un cliente con el RUT {rut_valido}. Búscalo en la lista."

    nuevo = Cliente(name=nombre_valido, rut=rut_valido)
    session.add(nuevo)
    return nuevo, None


@router.get("/api/clientes/buscar")
def buscarClientes(
    request: Request,
    session: Session = Depends(getSession),
    q: str = "",
    client_name: str = "",
):
    """Clientes activos cuyo nombre o RUT contenga `q` + si hay coincidencia exacta.

    El input del formulario se llama client_name: HTMX lo envía con ese nombre.
    """
    termino = normalizarTexto(q or client_name)
    clientes: list[Cliente] = []
    if termino:
        clientes = session.exec(
            select(Cliente)
            .where(Cliente.is_active.is_(True))
            .where(
                func.lower(Cliente.name).contains(termino.lower(), autoescape=True)
                | func.coalesce(Cliente.rut, "").contains(
                    termino.replace(".", "").upper(), autoescape=True,
                )
            )
            .order_by(Cliente.name, Cliente.id)
            .limit(MAX_RESULTADOS)
        ).all()
        # Coincidencias con tildes/ñ en mayúscula que lower() de SQLite no encuentra
        if len(clientes) < MAX_RESULTADOS:
            ids = {c.id for c in clientes}
            for c in clientesConNombre(session, termino):
                if c.id not in ids:
                    clientes.append(c)

    iguales = sum(1 for c in clientes if c.name.casefold() == termino.casefold())
    return templates.TemplateResponse(
        request=request,
        name="partials/presupuesto/clientes.html",
        context={"clientes": clientes, "q": termino, "iguales": iguales},
    )
