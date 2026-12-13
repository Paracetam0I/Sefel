"""Arranque de SEFEL como sitio web (Azure App Service u otro servidor).

EN SIMPLE
    Es el "botón de encendido" de la versión web. Hace lo mismo que
    scripts/iniciar.py pero sin ventana de escritorio:
      1. Prepara la base de datos (la crea la primera vez o la migra).
      2. Si no hay ningún administrador, crea uno con la contraseña que se
         definió en la variable SEFEL_ADMIN_PASSWORD (nunca una conocida).
      3. Enciende el servidor web. Azure lo publica con HTTPS en
         https://<nombre>.azurewebsites.net, que es el link para el cliente.

TÉCNICO
    No importa client.py (que carga pywebview): el servidor no necesita las
    librerías de escritorio. Escucha en 0.0.0.0 y en el puerto de la variable
    PORT (la define App Service; por defecto 8000). Un solo proceso: con
    SQLite y pocos usuarios no hace falta más, y evita bloqueos de escritura.

    Variables de entorno (ver docs/despliegue-azure.md):
      SECRET_KEY            firma de las cookies de sesión (obligatoria aquí)
      SEFEL_DATA_DIR        carpeta de la base, logs, etc. (Azure: /home/sefel)
      SEFEL_HTTPS=1         cookie de sesión solo por HTTPS
      SEFEL_SQLITE_WAL=0    sin WAL (el /home de Azure es un disco de red)
      SEFEL_ADMIN_PASSWORD  contraseña del admin inicial (solo la 1.ª vez)
      SEFEL_ADMIN_USUARIO   nombre del admin inicial (por defecto "admin")

Uso:  python -m scripts.servidor
"""
from __future__ import annotations

import os
import sys

LARGO_MINIMO_CLAVE = 10


def adminInicial():
    """Admin que se crea si la base no tiene ninguno, con la clave del entorno.

    Devuelve None si falta SEFEL_ADMIN_PASSWORD o es muy corta: en la web no
    se crea el admin con la contraseña de ejemplo ("admin123").
    """
    from app.core.inicializacion import ADMIN_INICIAL, UsuarioInicial

    clave = os.getenv("SEFEL_ADMIN_PASSWORD", "")
    if len(clave) < LARGO_MINIMO_CLAVE:
        return None
    return UsuarioInicial(
        username=os.getenv("SEFEL_ADMIN_USUARIO", ADMIN_INICIAL.username),
        email=ADMIN_INICIAL.email,
        password=clave,
        full_name=ADMIN_INICIAL.full_name,
        role=ADMIN_INICIAL.role,
    )


def prepararDatos() -> int:
    """Base de datos y administrador. Devuelve 0 si todo quedó listo, 1 si no."""
    from app.core import inicializacion

    print(f"Base de datos: {inicializacion.DATABASE_PATH}", flush=True)
    try:
        print(f"  -> {inicializacion.prepararBaseDatos()}", flush=True)
    except inicializacion.BaseDatosFaltante as faltante:
        # La base existía y ya no está: no se crea una vacía sin que alguien lo decida
        print(f"ERROR: {faltante}", file=sys.stderr)
        print(
            "  Restaura el archivo desde un respaldo, o borra instalacion.json de la "
            "carpeta de datos para empezar con una base nueva.",
            file=sys.stderr,
        )
        return 1

    faltantes = inicializacion.verificarTablas()
    if faltantes:
        print(f"ERROR: faltan tablas: {faltantes}", file=sys.stderr)
        return 1

    with inicializacion.Session(inicializacion.engine) as session:
        hay_admin = inicializacion._adminActivo(session) is not None

    if not hay_admin:
        admin = adminInicial()
        if admin is None:
            print(
                "ERROR: no hay ningún administrador y falta SEFEL_ADMIN_PASSWORD "
                f"(mínimo {LARGO_MINIMO_CLAVE} caracteres). Defínela en la "
                "configuración del App Service y reinicia.",
                file=sys.stderr,
            )
            return 1
        print(f"Administrador: {inicializacion.asegurarAdmin([admin])}", flush=True)
    else:
        print("Administrador: OK", flush=True)
    return 0


def main() -> int:
    if not os.getenv("SECRET_KEY"):
        # Sin SECRET_KEY se generaría una clave en el disco; en la web se exige
        # explícita para que no cambie (ni se pierdan las sesiones) por accidente.
        print("ERROR: falta la variable de entorno SECRET_KEY.", file=sys.stderr)
        return 1

    codigo = prepararDatos()
    if codigo:
        return codigo

    import uvicorn

    puerto = int(os.getenv("PORT", "8000"))
    print(f"Servidor web en el puerto {puerto}", flush=True)
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=puerto,
        # Azure atiende el HTTPS y reenvía la petición: así la app sabe que
        # el navegador entró por https.
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
