# app/models/__init__.py
# Reúne todos los modelos en un solo lugar para poder importar así:
#   from app.models import APU, User, Presupuesto
# Además, al importarlos aquí, SQLModel "conoce" todas las tablas (lo necesitan
# Alembic y la creación de tablas en app/core/inicializacion.py).
from app.models.material import (
    CategoriaRecurso,
    Material,
    MaterialEdicionValidacion,
    MaterialValidacion,
)
from app.models.apu import APU, APUEdicionValidacion, APUValidacion
from app.models.detalle_apu import DetalleAPU
from app.models.categoria_apu import CategoriaAPU
from app.models.cliente import Cliente
from app.models.user import User, UserRole
from app.models.presupuesto import (
    PorcentajesValidacion,
    Presupuesto,
    PresupuestoEdicionValidacion,
    PresupuestoValidacion,
    StatusPresupuestos,
)
from app.models.detalle_presupuesto import DetallePresupuesto
from app.models.auditoria import AccionAuditoria, AuditoriaCuenta

__all__ = [
    "CategoriaRecurso", "Material", "MaterialValidacion", "MaterialEdicionValidacion",
    "APU", "APUValidacion", "APUEdicionValidacion",
    "DetalleAPU",
    "CategoriaAPU",
    "Cliente",
    "User", "UserRole",
    "Presupuesto", "PresupuestoValidacion", "PresupuestoEdicionValidacion",
    "PorcentajesValidacion", "StatusPresupuestos",
    "DetallePresupuesto",
    "AccionAuditoria", "AuditoriaCuenta",
]
