"""Cálculos: costo de los APU (asignación de recursos), ítems, totales, porcentajes y saldo.

EN SIMPLE
    Es la "calculadora" del sistema:
      1. Costo de un APU = suma de (cantidad x costo unitario) de cada recurso
         de su asignación de recursos. Ej.: 0,10 m3 hormigón a $95.000 + 0,8 h jornal a
         $6.250 -> $ 9.500 + $ 5.000 = $ 14.500 por m2.
      2. Cada ítem del presupuesto: cantidad x valor del APU = subtotal.
      3. El presupuesto suma los subtotales -> costo directo.
      4. Sobre el costo directo se agregan gastos generales (costo indirecto)
         y utilidad -> neto; sobre el neto, el IVA -> total.
      5. Seguimiento: saldo = valor del APU - valor real gastado.
    Ejemplo: costo directo 1.000.000, GG 10 %, utilidad 15 %, IVA 19 %
      -> neto 1.250.000 -> IVA 237.500 -> total 1.487.500.

TÉCNICO
Montos CLP enteros, redondeados al peso (0,5 sube). Aritmética con Decimal.
    costo_apu              = round(sum(cantidad * material.unit_cost))
    subtotal (ítem)        = round(cantidad * estimated_unit_cost)
    base (costo directo)   = total_cotizado = sum(subtotales)
    monto_gastos_generales = base * pct_gastos_generales / 100
    monto_utilidad         = base * pct_utilidad / 100
    monto_costo_neto       = base + gastos generales + utilidad
    neto                   = costo_neto fijo (si > 0) o monto_costo_neto
    monto_iva              = neto * pct_iva / 100
    monto_total            = neto + IVA
    saldo                  = subtotal - real_subtotal

Congelamiento de precios (RN-06): mientras el presupuesto está "En
elaboración" (DRAFT), recalcularPresupuesto() vuelve a leer el costo de cada
asignación de recursos; en cualquier otro estado usa el valor guardado en el ítem.
"""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from sqlmodel import Session, select

from app.models.apu import APU
from app.models.detalle_apu import DetalleAPU
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.material import ETIQUETAS_CATEGORIA, CategoriaRecurso, Material
from app.models.presupuesto import Presupuesto, StatusPresupuestos

SIN_CATEGORIA = "Sin categoría"


def _redondear(valor: Decimal) -> int:
    """Redondea al peso entero "como en el colegio" (0,5 sube): 2,5 -> 3.

    Se usa ROUND_HALF_UP porque round() de Python redondea al par (2,5 -> 2).
    """
    return int(valor.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _decimal(valor: int | float | Decimal) -> Decimal:
    """Convierte a Decimal pasando por str() para no arrastrar el error del float.

    Ej.: Decimal(0.1) = 0.1000000000000000055...; Decimal(str(0.1)) = 0.1 exacto.
    """
    # str() evita arrastrar el error binario del float (0.1 -> 0.1000000000000000055...)
    return valor if isinstance(valor, Decimal) else Decimal(str(valor))


def _porcentaje(monto: int | Decimal, pct: float) -> Decimal:
    """monto * pct / 100 con Decimal (aritmética exacta, sin errores de float)."""
    return _decimal(monto) * _decimal(pct) / Decimal(100)


def costoLinea(cantidad: float, costo_unitario: int) -> Decimal:
    """Costo (sin redondear) de una línea: cantidad x costo unitario."""
    return _decimal(cantidad) * _decimal(costo_unitario)


def calcularSaldo(valor_apu: int, valor_real: int) -> int:
    """Saldo del seguimiento: positivo = sobra; negativo = sobrecosto."""
    return valor_apu - valor_real


# Costo de los APU (asignación de recursos)
# ==========================================

def costosApus(session: Session, ids_apu: Iterable[int] | None = None) -> dict[int, int]:
    """Costo unitario de varios APU en una sola consulta: {id_apu: costo}.

    Los APU sin recursos asignados no aparecen en el dict (su costo es 0: usar .get(id, 0)).
    Se suma con Decimal y se redondea una sola vez al final, para que el
    costo del APU coincida con el total de su asignación de recursos en pantalla.
    """
    consulta = (
        select(DetalleAPU.id_apu, DetalleAPU.cantidad, Material.unit_cost)
        .join(Material, Material.id == DetalleAPU.id_material)
    )
    if ids_apu is not None:
        ids = list(set(ids_apu))
        if not ids:
            return {}
        consulta = consulta.where(DetalleAPU.id_apu.in_(ids))

    sumas: dict[int, Decimal] = defaultdict(Decimal)
    for id_apu, cantidad, costo_unitario in session.exec(consulta).all():
        sumas[id_apu] += costoLinea(cantidad, costo_unitario)
    return {id_apu: _redondear(total) for id_apu, total in sumas.items()}


def costoApu(session: Session, apu: APU | int) -> int:
    """Costo unitario de un APU = suma de su asignación de recursos."""
    apu_id = apu if isinstance(apu, int) else apu.id
    return costosApus(session, [apu_id]).get(apu_id, 0)


def asignacionApu(session: Session, apu: APU) -> dict:
    """Todo lo que muestra la vista de asignación de recursos de un APU.

    Devuelve:
      lineas:        [{"detalle", "material", "costo"}] ordenadas por categoría y nombre
      total:         costo unitario del APU
      por_categoria: [{"categoria", "etiqueta", "monto", "porcentaje"}]
                     (cuánto aporta materiales, mano de obra, equipos...)
    """
    filas = session.exec(
        select(DetalleAPU, Material)
        .join(Material, Material.id == DetalleAPU.id_material)
        .where(DetalleAPU.id_apu == apu.id)
        .order_by(Material.category, Material.name)
    ).all()

    lineas = []
    total_exacto = Decimal(0)
    por_categoria: dict[str, Decimal] = defaultdict(Decimal)
    for detalle, material in filas:
        exacto = costoLinea(detalle.cantidad, material.unit_cost)
        total_exacto += exacto
        por_categoria[getattr(material.category, "value", material.category)] += exacto
        lineas.append({"detalle": detalle, "material": material, "costo": _redondear(exacto)})

    total = _redondear(total_exacto)
    desglose = []
    for categoria in CategoriaRecurso:
        monto = por_categoria.get(categoria.value)
        if monto is None:
            continue
        desglose.append({
            "categoria": categoria.value,
            "etiqueta": ETIQUETAS_CATEGORIA[categoria.value],
            "monto": _redondear(monto),
            "porcentaje": float(monto / total_exacto * 100) if total_exacto else 0.0,
        })

    return {"lineas": lineas, "total": total, "por_categoria": desglose}


def apusQueUsanMateriales(session: Session, ids_material: Iterable[int]) -> set[int]:
    """Ids de los APU cuya asignación de recursos incluye alguno de esos recursos."""
    ids = list(set(ids_material))
    if not ids:
        return set()
    return set(session.exec(
        select(DetalleAPU.id_apu).where(DetalleAPU.id_material.in_(ids))
    ).all())


# Ítems y totales del presupuesto
# ==========================================

def calcularSubtotales(detalle: DetallePresupuesto) -> DetallePresupuesto:
    """Subtotal (valor del APU) de una línea: cantidad x valor unitario."""
    detalle.subtotal = _redondear(costoLinea(detalle.cantidad, detalle.estimated_unit_cost))
    return detalle


def calcularMontos(
    total_cotizado: int,
    pct_gastos_generales: float,
    pct_iva: float,
    pct_utilidad: float,
    costo_neto: int | None = None,
) -> dict:
    """Aplica los porcentajes sobre el costo directo y devuelve los montos derivados.

    costo_neto es un neto "fijado a mano" (precio acordado): si viene y es
    > 0 reemplaza al neto calculado. 0 o None = calcular.
    Devuelve un dict con monto_gastos_generales, monto_utilidad,
    monto_costo_neto, monto_iva y monto_total.
    """
    base = total_cotizado

    monto_gg = _redondear(_porcentaje(base, pct_gastos_generales))
    monto_utilidad = _redondear(_porcentaje(base, pct_utilidad))
    # Suma de montos ya redondeados para que el desglose cuadre
    monto_costo_neto = base + monto_gg + monto_utilidad

    neto = costo_neto if costo_neto else monto_costo_neto
    monto_iva = _redondear(_porcentaje(neto, pct_iva))
    return {
        "monto_gastos_generales": monto_gg,
        "monto_utilidad": monto_utilidad,
        "monto_costo_neto": monto_costo_neto,
        "monto_iva": monto_iva,
        "monto_total": neto + monto_iva,
    }


def recalcularPresupuesto(session: Session, presupuesto: Presupuesto) -> Presupuesto:
    """Recalcula ítems, totales y montos del presupuesto.

    En elaboración (DRAFT) toma el costo vigente de cada asignación de recursos; en los demás
    estados respeta los valores congelados. No hace commit: el llamador
    decide cuándo confirmar la transacción.
    """
    detalles = session.exec(
        select(DetallePresupuesto).where(
            DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto
        )
    ).all()

    if presupuesto.status == StatusPresupuestos.DRAFT and detalles:
        costos = costosApus(session, [d.id_apu for d in detalles])
        for detalle in detalles:
            nuevo = costos.get(detalle.id_apu, 0)
            if detalle.estimated_unit_cost != nuevo:
                detalle.estimated_unit_cost = nuevo
            calcularSubtotales(detalle)
            session.add(detalle)

    presupuesto.total_cotizado = sum(d.subtotal for d in detalles)
    presupuesto.total_real = sum(d.real_subtotal for d in detalles)

    montos = calcularMontos(
        presupuesto.total_cotizado,
        presupuesto.pct_gastos_generales,
        presupuesto.pct_iva,
        presupuesto.pct_utilidad,
        presupuesto.costo_neto,
    )
    for campo, valor in montos.items():
        setattr(presupuesto, campo, valor)

    presupuesto.updated_at = datetime.now(timezone.utc)
    session.add(presupuesto)
    return presupuesto


def recalcularBorradoresConApus(session: Session, ids_apu: Iterable[int]) -> int:
    """Tras cambiar un recurso o una asignación de recursos: recalcula los presupuestos EN
    ELABORACIÓN que usan esos APU (los aprobados no cambian: precios congelados).

    Devuelve cuántos presupuestos se recalcularon. No hace commit.
    """
    ids = list(set(ids_apu))
    if not ids:
        return 0
    session.flush()   # que las consultas de abajo vean los cambios pendientes
    presupuestos = session.exec(
        select(Presupuesto)
        .where(Presupuesto.status == StatusPresupuestos.DRAFT)
        .where(
            Presupuesto.id_presupuesto.in_(
                select(DetallePresupuesto.id_presupuesto)
                .where(DetallePresupuesto.id_apu.in_(ids))
            )
        )
    ).all()
    for presupuesto in presupuestos:
        recalcularPresupuesto(session, presupuesto)
    return len(presupuestos)


def totalesPorCategoria(session: Session, presupuesto: Presupuesto) -> list[dict]:
    """Suma valor del APU y valor real de los ítems agrupados por categoría del APU.

    Ej.: [{"categoria": "Obra gruesa", "cantidad_items": 3, "cotizado": ..., "real": ...}, ...]
    """
    filas = session.exec(
        select(DetallePresupuesto, APU.category)
        .join(APU, APU.id == DetallePresupuesto.id_apu)
        .where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
    ).all()

    grupos: dict[str, dict] = defaultdict(
        lambda: {"cantidad_items": 0, "cotizado": 0, "real": 0}
    )
    for detalle, categoria in filas:
        grupo = grupos[categoria or SIN_CATEGORIA]
        grupo["cantidad_items"] += 1
        grupo["cotizado"] += detalle.subtotal
        grupo["real"] += detalle.real_subtotal

    return [
        {
            "categoria": nombre, **valores,
            "saldo": calcularSaldo(valores["cotizado"], valores["real"]),
            **diferenciaCostos(valores["cotizado"], valores["real"]),
        }
        for nombre, valores in sorted(grupos.items())
    ]


def diferenciaCostos(estimado: int, real: int) -> dict:
    """Costo estimado vs. costo real de un ítem, una categoría o un presupuesto.

    - estimado: lo calculado con los APU (cantidad × costo de su asignación de
      recursos; congelado al aprobar).
    - real: lo que SEFEL registra en el seguimiento.
    - diferencia = estimado − real: positiva = ahorro; negativa = sobrecosto.
    - avance: % del estimado ya gastado (None si el estimado es 0).
    - estado: "ahorro", "sobrecosto" o "igual" (para colorear en pantalla).

    Ej.: diferenciaCostos(100_000, 120_000) ->
         {"estimado": 100000, "real": 120000, "diferencia": -20000,
          "avance": 120.0, "estado": "sobrecosto"}
    """
    diferencia = calcularSaldo(estimado, real)
    return {
        "estimado": estimado,
        "real": real,
        "diferencia": diferencia,
        "avance": round(real / estimado * 100, 1) if estimado else None,
        "estado": "sobrecosto" if diferencia < 0 else "ahorro" if diferencia > 0 else "igual",
    }


def resumenCostos(presupuesto: Presupuesto) -> dict:
    """diferenciaCostos() del presupuesto completo (sus totales ya recalculados)."""
    return diferenciaCostos(presupuesto.total_cotizado, presupuesto.total_real)


def lineaSeguimiento(detalle: DetallePresupuesto, apu: APU) -> dict:
    """Una fila del seguimiento: el ítem, su APU y su diferencia de costos.

    Mantiene las claves históricas (valor_apu, valor_real, saldo) además de
    las de diferenciaCostos (estimado, real, diferencia, avance, estado).
    """
    costos = diferenciaCostos(detalle.subtotal, detalle.real_subtotal)
    return {
        "detalle": detalle,
        "apu": apu,
        **costos,
        "valor_apu": costos["estimado"],
        "valor_real": costos["real"],
        "saldo": costos["diferencia"],
    }


def lineasSeguimiento(session: Session, presupuesto: Presupuesto) -> list[dict]:
    """Ítems del presupuesto para el Control de Seguimiento (ver lineaSeguimiento)."""
    filas = session.exec(
        select(DetallePresupuesto, APU)
        .join(APU, APU.id == DetallePresupuesto.id_apu)
        .where(DetallePresupuesto.id_presupuesto == presupuesto.id_presupuesto)
        .order_by(DetallePresupuesto.id)
    ).all()
    return [lineaSeguimiento(detalle, apu) for detalle, apu in filas]
