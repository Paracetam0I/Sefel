"""categorías de APU (desplegable con opción "Otro…")

Esquema
  + categoria_apu   Categorías agregadas por los usuarios desde el formulario
                    de APU. Nombre único sin distinguir mayúsculas.

No toca la tabla apu: la categoría del APU sigue siendo texto (apu.category).
Las categorías base viven en el código (app/models/categoria_apu.py) y las que
ya usan los APU existentes se leen de apu.category, así que no hace falta
copiar datos.

Revision ID: c3e7a91f5b20
Revises: b8d4f2a61c37
Create Date: 2026-11-30 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c3e7a91f5b20'
down_revision: Union[str, Sequence[str], None] = 'b8d4f2a61c37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE categoria_apu (
            id INTEGER NOT NULL PRIMARY KEY,
            nombre VARCHAR(100) NOT NULL,
            created_at DATETIME NOT NULL
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_categoria_apu_nombre_lower ON categoria_apu (lower(nombre))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_categoria_apu_nombre_lower")
    op.execute("DROP TABLE IF EXISTS categoria_apu")
