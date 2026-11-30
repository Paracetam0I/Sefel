# Arquitectura: mapa de archivos y conexiones

Esta guía explica **dónde está cada cosa**, **qué archivos trabajan juntos** y **qué pantalla ve el usuario** gracias a ellos.

- Instalar, arrancar y ver datos de prueba: [`README.md`](../README.md).
- Protección de cada ruta: [`docs/rutas.md`](rutas.md).

> El proyecto sigue en desarrollo. Si cambias una ruta, una plantilla o un modelo, revisa la [lista de mantenimiento](#9-cómo-mantener-esta-guía) al final.

---

## Índice
1. [Las 5 capas](#1-las-5-capas)
2. [Recorrido de una petición (ejemplo completo)](#2-recorrido-de-una-petición-ejemplo-completo)
3. [Modelos y cómo se relacionan](#3-modelos-y-cómo-se-relacionan)
4. [Módulos funcionales](#4-módulos-funcionales)
5. [Mapa pantalla → URL → código](#5-mapa-pantalla--url--código)
6. [Archivos transversales (los usan todos)](#6-archivos-transversales-los-usan-todos)
7. [Plantillas: páginas completas y fragmentos HTMX](#7-plantillas-páginas-completas-y-fragmentos-htmx)
8. [Estado del desarrollo y pendientes](#8-estado-del-desarrollo-y-pendientes)
9. [Cómo mantener esta guía](#9-cómo-mantener-esta-guía)

---

## 1. Las 5 capas

Toda funcionalidad pasa por las mismas capas. Si conoces la capa, sabes en qué carpeta buscar.

| # | Capa | Carpeta | Qué hace |
|---|---|---|---|
| 1 | **Arranque** | `client.py`, `scripts/iniciar.py`, `app/core/inicializacion.py` | Prepara la base de datos y el usuario admin, levanta el servidor y abre la ventana |
| 2 | **Aplicación** | `app/main.py` | Crea FastAPI, registra los middlewares y los routers. Contiene el login y el logout |
| 3 | **Rutas (routers)** | `app/core/routers/` | Reciben la petición, validan permisos y datos, y eligen qué plantilla devolver |
| 4 | **Lógica y datos** | `app/models/`, `app/core/*.py` | Tablas (modelos), cálculos, validaciones, permisos, PDF |
| 5 | **Vista** | `app/templates/`, `app/static/` | El HTML que ve el usuario (Jinja2 + HTMX + Alpine + Tailwind) |

```mermaid
flowchart LR
    A[client.py / scripts.iniciar] --> B[inicializacion.py<br/>BD + admin]
    A --> C[app/main.py]
    C --> R1[routers/dashboard.py]
    C --> R2[routers/apu.py]
    C --> R3[routers/presupuestos.py]
    C --> R4[routers/items.py]
    C --> R5[routers/admin.py]
    R2 & R3 & R4 --> M[(models/)]
    R3 & R4 --> CAL[core/calculos.py]
    R3 --> PDF[core/pdf_presupuesto.py]
    R1 & R2 & R3 & R4 & R5 --> T[templates/]
```

---

## 2. Recorrido de una petición (ejemplo completo)

**Caso: el usuario agrega un APU (asignación de recursos) a un presupuesto.** Sirve como modelo mental para cualquier otra acción.

| Paso | Qué ocurre | Archivo |
|---|---|---|
| 1 | En **Presupuestos**, el usuario pulsa el código o el nombre de una fila (o el ícono 👁) | `templates/partials/presupuesto/tabla.html` |
| 2 | Se abre `GET /presupuestos/{id}/items` | `core/routers/items.py` (`mostrarDetalle`) |
| 3 | `requireRoles(...)` comprueba la sesión y el rol (BUDGETS, BOTH o ADMIN) | `core/dependencies.py` + `core/permisos.py` |
| 4 | Se muestra el detalle del presupuesto con sus APU | `templates/presupuesto_detalle.html` |
| 5 | El usuario escribe en el buscador → HTMX llama a `GET /api/apu/buscar` (con el costo de cada asignación de recursos) | `routers/items.py` → `partials/apu/buscar_resultados.html` |
| 6 | Al elegir un APU → `GET /api/apu/{id}/autocompletar` muestra unidad y valor de la asignación de recursos | `routers/items.py` → `partials/apu/autocompletar_campos.html` |
| 7 | Envía cantidad → `POST /presupuestos/{id}/items` | `routers/items.py` (`crearItem`) |
| 8 | Se crea un `DetallePresupuesto`; `recalcularPresupuesto()` le pone el costo vigente de la asignación de recursos (`costosApus`) y suma los totales | `models/detalle_presupuesto.py` + `core/calculos.py` |
| 9 | `flash(...)` deja el aviso y se redirige al detalle | `core/flash.py` → `partials/flash.html` |
| 10 | Al **aprobar** el presupuesto (`POST /presupuestos/{id}/estado`), los valores quedan congelados y aparece en **Seguimiento** | `routers/presupuestos.py` (`cambiarEstadoPresupuesto`) |

---

## 3. Modelos y cómo se relacionan

Los modelos están en `app/models/`. Cada uno es una tabla de SQLite. Las migraciones de Alembic en `alembic/versions/` definen cómo se crean y cambian esas tablas (la del paso a asignaciones de recursos es `b8d4f2a61c37`).

```mermaid
erDiagram
    MATERIAL ||--o{ DETALLE_APU : "recurso de la asignación de recursos (id_material, RESTRICT)"
    APU ||--o{ DETALLE_APU : "asignación de recursos (id_apu, CASCADE)"
    APU ||--o{ DETALLE_PRESUPUESTO : "ítem (id_apu, RESTRICT)"
    PRESUPUESTO ||--o{ DETALLE_PRESUPUESTO : "ítems (id_presupuesto, CASCADE)"
    CLIENTE ||--o{ PRESUPUESTO : "cliente (id_cliente)"
    USER ||--o{ PRESUPUESTO : "crea (id_usuario)"
    USER ||--o{ AUDITORIA_CUENTAS : "cuenta afectada / actor"
```

| Modelo (archivo) | Tabla | Qué representa | Conectado con |
|---|---|---|---|
| `Material` (`material.py`) | `material` | **Base de Datos**: recurso con categoría fija (`CategoriaRecurso`), código correlativo, unidad y costo unitario | `DetalleAPU` |
| `APU` (`apu.py`) | `apu` | Partida reutilizable (**asignación de recursos**); su costo se calcula, no se guarda | `DetalleAPU`, `DetallePresupuesto` |
| `DetalleAPU` (`detalle_apu.py`) | `detalle_apu` | Línea de la asignación de recursos: recurso × cantidad | `APU`, `Material` |
| `Cliente` (`cliente.py`) | `cliente` | Cliente (el nombre puede repetirse; el RUT, si existe, es único) | `Presupuesto` |
| `Presupuesto` (`presupuesto.py`) | `presupuesto` | Cabecera: código, cliente, fechas, estado, porcentajes y totales | `User`, `Cliente`, `DetallePresupuesto` |
| `DetallePresupuesto` (`detalle_presupuesto.py`) | `detalle_presupuesto` | Ítem: APU, cantidad, valor del APU (congelado al aprobar) y valor real | `Presupuesto`, `APU` |
| `User` (`user.py`) | `user` | Cuentas, rol, bloqueo por intentos fallidos | `Presupuesto`, `AuditoriaCuenta` |
| `AuditoriaCuenta` (`auditoria.py`) | `auditoria_cuentas` | Registro de bloqueos, reactivaciones y desactivaciones | `User` |

### Costo de un APU
`core/calculos.py::costosApus` suma `cantidad × material.unit_cost` de cada línea de la asignación de recursos (con `Decimal`, redondeando una vez al final). `asignacionApu` agrega el desglose por categoría para la pantalla de la asignación de recursos.

### `presupuesto` y `detalle_presupuesto`
- Un `Presupuesto` tiene muchos `DetallePresupuesto` (`cascade="all, delete-orphan"` y `ON DELETE CASCADE`).
- `recalcularPresupuesto` escribe en el presupuesto `total_cotizado` (costo directo), `total_real`, gastos generales, utilidad, IVA y total.
- **Congelamiento (RN-06):** en *En elaboración* `recalcularPresupuesto` vuelve a leer el costo de cada asignación de recursos; en los demás estados respeta `estimated_unit_cost`. `recalcularBorradoresConApus` se llama al cambiar un recurso o una asignación de recursos.
- **Seguimiento:** `real_subtotal` es el valor real que registra SEFEL; `saldo = subtotal − real_subtotal`.

### `user`, `presupuesto` y `auditoria_cuentas`
- `presupuesto.id_usuario` indica quién lo creó. No limita quién puede editarlo: cualquier rol de edición edita todos los presupuestos.
- `core/bloqueo.py` modifica `User` (intentos, bloqueo) y escribe en `AuditoriaCuenta` en la misma operación.

### Modelos de validación (no son tablas)
`MaterialValidacion`/`MaterialEdicionValidacion`, `APUValidacion`/`APUEdicionValidacion`, `PresupuestoValidacion`/`PresupuestoEdicionValidacion` y `PorcentajesValidacion`. Las versiones de edición no incluyen los campos bloqueados (código, nombre, categoría). Usan las reglas de `core/validaciones.py`.

---

## 4. Módulos funcionales

Formato de cada módulo: **qué hace · archivos conectados · dónde lo ve el usuario · quién puede entrar**.

### 4.1 Arranque y app de escritorio
- **Qué hace:** crea o migra la base de datos, asegura que haya un ADMIN, elige el puerto, levanta uvicorn y abre la ventana de pywebview.
- **Archivos:**
  - `client.py`: lanzador de la ventana. Su clase `ApiEscritorio.guardarPdf` muestra el diálogo de guardado nativo del PDF.
  - `scripts/iniciar.py`: el mismo arranque, pero para desarrollo (crea los 4 usuarios de prueba y acepta `--demo`).
  - `app/core/inicializacion.py`: lógica compartida por los dos anteriores (`prepararBaseDatos`, `asegurarAdmin`, `BaseDatosFaltante`). Usa Alembic (`alembic/`, `alembic.ini`).
  - `app/core/config.py` + `app/core/paths.py`: ruta de la base de datos, `SECRET_KEY`, datos de la empresa.
  - `app/core/db.py`: motor SQLite (modo WAL) y `getSession`.
  - `build.spec`: empaqueta todo lo anterior con PyInstaller.
- **Usuario:** ventana de escritorio. Si la base no está, aparece un cuadro de diálogo.

### 4.2 Login, sesión y seguridad
- **Qué hace:** inicia y cierra sesión, cierra la sesión tras 30 min de inactividad y bloquea la cuenta después de 5 intentos fallidos.
- **Archivos:**
  - `app/main.py`: rutas `/login`, `/logout` y `/api/sesion/actividad`.
  - `app/core/security.py`: hash y verificación de contraseñas (bcrypt).
  - `app/core/dependencies.py`: `CurrentUser`, `OptionalUser`, `requireRoles`, control de inactividad.
  - `app/core/permisos.py`: qué roles entran a cada módulo (`ROLES_APU`, `ROLES_PRESUPUESTOS_*`). La función `puede()` se usa en las plantillas.
  - `app/core/bloqueo.py`: intentos fallidos, bloqueo temporal y auditoría (`models/auditoria.py`).
  - `app/core/handlers.py`: convierte "sin sesión" o "sin permiso" en una redirección, la página 403 o un JSON, según el tipo de petición.
  - Plantillas: `auth/login.html`, `errors/403.html`.
- **Usuario:** pantalla de login y avisos como *"Tu sesión se ha cerrado por inactividad."*.
- **Roles:** público (login).

### 4.3 Dashboard
- **Qué hace:** muestra un resumen de los módulos a los que tiene acceso el usuario.
- **Archivos:** `routers/dashboard.py` (`_resumenPresupuestos`, `_resumenApu`, `_resumenUsuarios`) → `templates/dashboard.html` (usa `stat_card` de `partials/ui.html`). Lee `Presupuesto`, `APU`, `User` y `AuditoriaCuenta`.
- **Usuario:** `/dashboard`, la primera pantalla después del login. Cada bloque aparece solo si `puede(usuario, ...)`.
- **Roles:** todos los autenticados.

### 4.4 Base de Datos de recursos
- **Qué hace:** crea, edita (unidad, costo, descripción), activa o desactiva recursos, con filtros por categoría fija, texto y estado.
- **Archivos:** `routers/materiales.py` → `models/material.py` → `core/codigos.py` (código correlativo) → `core/calculos.py` (recalcula borradores al cambiar un costo) → `templates/base_datos.html`, `partials/base_datos/tabla.html`, `partials/base_datos/formulario.html`.
- **Usuario:** menú lateral **Base de Datos** → `/base-datos`.
- **Roles:** MATERIALS, BOTH, ADMIN.

### 4.5 Catálogo de APU y su asignación de recursos
- **Qué hace:** crea APU (código opcional), edita sus datos (código y nombre bloqueados), los activa o desactiva, y arma su **asignación de recursos** con recursos de la Base de Datos (costo en tiempo real).
- **Archivos:**
  - `routers/apu.py` (catálogo) y `routers/detalle_apu.py` (asignación de recursos y `/api/materiales/buscar`) → `models/apu.py`, `models/detalle_apu.py` → `core/calculos.py`.
  - Catálogo: `templates/apu.html` + `partials/apu/tabla.html` + `partials/apu/formulario.html`.
  - Asignación de recursos: `templates/apu_asignacion.html` + `partials/apu/asignacion.html` + `partials/apu/buscar_materiales.html`.
- **Usuario:** menú lateral **APU** → `/apu`; el nombre o el ícono 📋 abre la asignación de recursos `/apu/{id}`.
- **Roles:** MATERIALS, BOTH, ADMIN.

### 4.6 Presupuestos (cabecera y estados)
- **Qué hace:** lista (filtro por estado), crea (código correlativo, cliente con autocompletado), edita (código y nombre bloqueados), cambia el estado según `TRANSICIONES` y elimina borradores.
- **Archivos:**
  - `routers/presupuestos.py` → `models/presupuesto.py` → `routers/clientes.py` (`resolverCliente`, `/api/clientes/buscar`) → `core/codigos.py`.
  - Página: `templates/presupuesto.html` (+ `partials/presupuesto/resumen.html`, `tabla.html`). Formulario: `partials/presupuesto/formulario.html` + `partials/presupuesto/clientes.html` (o `presupuesto/formulario.html` sin HTMX).
- **Usuario:** menú lateral **Presupuestos** → `/presupuestos`. Cada fila tiene editar ✎, **%**, detalle 👁, seguimiento 📈 (si está aprobado) y eliminar 🗑 (si está en elaboración). Ya no hay "+".
- **Roles:** ver: BUDGETS, BOTH, ADMIN, VIEWER · editar: BUDGETS, BOTH, ADMIN.

### 4.7 Ítems del presupuesto (`detalle_presupuesto`)
- **Qué hace:** agrega APU con su cantidad, cambia cantidades y quita ítems (solo en elaboración).
- **Archivos:** `routers/items.py` → `models/detalle_presupuesto.py` + `models/apu.py` → `core/calculos.py` → `templates/presupuesto_detalle.html`, `partials/apu/buscar_resultados.html`, `partials/apu/autocompletar_campos.html`.
- **Usuario:** código o nombre del presupuesto en el listado → `/presupuestos/{id}/items`.
- **Roles:** BUDGETS, BOTH, ADMIN.

### 4.7b Porcentajes y totales
- **Qué hace:** define el % de gastos generales, utilidad e IVA y un precio neto acordado opcional (solo en elaboración). El costo directo y el indirecto se calculan.
- **Archivos:** `routers/presupuestos.py` (`/presupuestos/{id}/porcentajes`) → `PorcentajesValidacion` → `core/calculos.py` → `presupuesto_porcentajes.html` / `partials/presupuesto/porcentajes.html`.
- **Usuario:** botón **%** del listado de Presupuestos.
- **Roles:** ver: incluye VIEWER · guardar: BUDGETS, BOTH, ADMIN.

### 4.7c Control de Seguimiento
- **Qué hace:** por cada APU de un presupuesto aprobado, en ejecución o terminado muestra el valor del APU, permite registrar el valor real y calcula el saldo. Lista separada por estado.
- **Archivos:** `routers/seguimiento.py` → `core/calculos.py` (`lineasSeguimiento`, `calcularSaldo`) → `templates/seguimiento.html`, `seguimiento_detalle.html`, `partials/seguimiento/*.html`.
- **Usuario:** menú lateral **Seguimiento** → `/seguimiento`.
- **Roles:** ver: BUDGETS, BOTH, ADMIN, VIEWER · registrar: BUDGETS, BOTH, ADMIN.

### 4.8 Exportar PDF
- **Qué hace:** genera la cotización en PDF con ReportLab.
- **Archivos:** `routers/presupuestos.py` (`/presupuestos/exportar` = selector, `/presupuestos/{id}/pdf` = archivo) → `core/pdf_presupuesto.py` (lee `Presupuesto`, `DetallePresupuesto`, `APU` y `DATOS_EMPRESA` de `config.py`, y usa `static/img/logo_sefel.png`) → `partials/presupuesto/exportar.html`. En la app de escritorio, `client.py::ApiEscritorio.guardarPdf` guarda el archivo.
- **Usuario:** botón **Exportar** en Presupuestos.
- **Roles:** incluye VIEWER.

### 4.9 Usuarios (administración)
- **Qué hace:** crea y edita cuentas, cambia roles y activa o reactiva cuentas.
- **Archivos:** `routers/admin.py` → `models/user.py` → `core/security.py` (hash) + `core/bloqueo.py` (`desactivarCuenta`, `reactivarCuenta`) → `templates/admin-panel/list.html`.
- **Usuario:** menú lateral **Usuarios** → `/admin/users`.
- **Roles:** ADMIN.

### 4.10 Avisos y errores
- **Avisos:** `core/flash.py` (`flash()` guarda el mensaje y el middleware `NotificacionesHtmx` lo envía en la cabecera `HX-Trigger`) → `partials/flash.html`. Así se muestran las notificaciones flotantes del tipo "APU creado correctamente.".
- **Errores de base de datos:** `core/errores_bd.py` (explica cada error) → `core/handlers.py` → `errors/base_datos.html`.
- **Registro (log):** `core/logging.py`. Escribe en `logs/sefel.log` dentro de la carpeta de datos del usuario.

---

## 5. Mapa pantalla → URL → código

| Lo que ve el usuario | URL | Router (función) | Plantilla |
|---|---|---|---|
| Login | `/login` | `main.py` (`mostrarLogin` / `procesarLogin`) | `auth/login.html` |
| Dashboard | `/dashboard` | `dashboard.py` | `dashboard.html` |
| Base de Datos | `/base-datos` | `materiales.py` | `base_datos.html` + `partials/base_datos/*.html` |
| Listado de APU | `/apu` | `apu.py` | `apu.html` + `partials/apu/tabla.html` |
| Asignación de Materiales y Recursos de un APU | `/apu/{id}` | `detalle_apu.py` | `apu_asignacion.html` + `partials/apu/asignacion.html` |
| Nuevo / editar APU | `/apu/nuevo`, `/apu/{id}/editar` | `apu.py` | `partials/apu/formulario.html` (o `apu/formulario.html`) |
| Listado de presupuestos | `/presupuestos` | `presupuestos.py` | `presupuesto.html` + `partials/presupuesto/tabla.html` + `resumen.html` |
| Nuevo / editar presupuesto | `/presupuestos/nuevo`, `/presupuestos/{id}/editar` | `presupuestos.py` | `partials/presupuesto/formulario.html` |
| Porcentajes (botón %) | `/presupuestos/{id}/porcentajes` | `presupuestos.py` | `presupuesto_porcentajes.html` / `partials/presupuesto/porcentajes.html` |
| Exportar (selector) | `/presupuestos/exportar` | `presupuestos.py` | `partials/presupuesto/exportar.html` |
| PDF | `/presupuestos/{id}/pdf` | `presupuestos.py` → `pdf_presupuesto.py` | (archivo PDF) |
| Detalle del presupuesto (APU) | `/presupuestos/{id}/items` | `items.py` | `presupuesto_detalle.html` |
| Seguimiento | `/seguimiento`, `/seguimiento/{id}` | `seguimiento.py` | `seguimiento.html`, `seguimiento_detalle.html` |
| Buscador de APU (dentro de ítems) | `/api/apu/buscar` | `items.py` | `partials/apu/buscar_resultados.html` |
| Usuarios | `/admin/users` | `admin.py` | `admin-panel/list.html` |
| Sin permiso | (cualquiera) | `handlers.py` | `errors/403.html` |
| Error de base de datos | (cualquiera) | `handlers.py` | `errors/base_datos.html` |

---

## 6. Archivos transversales (los usan todos)

| Archivo | Para qué sirve | Quién lo usa |
|---|---|---|
| `app/templates.py` | Configura Jinja2 y expone a las plantillas `puede`, `REGLAS_HTML`, `get_flashed_messages` y los filtros `clp`, `fecha`, `rol_label`, `iniciales`, `cantidad`, `cantidad_input`, `estado_label` y `categoria_label` | Todos los routers |
| `core/db.py` | `getSession` (una sesión de BD por petición) | Todos los routers, `inicializacion.py` |
| `core/dependencies.py` | Usuario actual y verificación de roles | Todos los routers |
| `core/permisos.py` | Fuente única de "qué rol entra a qué" | Routers y plantillas (`sidebar.html`) |
| `core/validaciones.py` | Reglas de texto y fechas. `REGLAS_HTML` aplica los mismos patrones en los formularios | Modelos de validación y plantillas |
| `core/formato.py` | Formato de pesos chilenos (CLP), fechas y etiquetas de rol | `templates.py` |
| `templates/base.html` | Esqueleto de todas las páginas (incluye navbar, sidebar y flash) | Todas las páginas |
| `partials/ui.html` | Macros reutilizables: `icono`, `encabezado`, `stat_card`, `paginacion`, `interruptor` | Listados y dashboard |
| `static/js/htmx.min.js`, `alpine.min.js` | Interactividad sin recargar la página | `base.html` |
| `static/css/input.css` → `output.css` | Estilos de Tailwind (se compilan) | `base.html` |

---

## 7. Plantillas: páginas completas y fragmentos HTMX

La mayoría de las rutas responden de dos formas:

- **Petición normal** (escribir la URL, recargar): devuelven una **página completa** que hereda de `base.html`.
- **Petición HTMX** (cabecera `HX-Request: true`, al pulsar un botón): devuelven solo un **fragmento** de `partials/` que reemplaza una parte de la página.

El router decide entre las dos así:

```python
name = "partials/apu/tabla.html" if es_htmx else "apu.html"
```

**Regla práctica:** si existe `partials/X/algo.html`, normalmente también existe una página que lo envuelve. Por ejemplo, `apu.html` incluye `partials/apu/tabla.html`.

---

## 8. Estado del desarrollo y pendientes

Encontrado al revisar el código el 26/11/2026:

| Tema | Detalle | Archivo |
|---|---|---|
| ⚠️ Plantilla que falta | `_renderFormulario` usa `presupuesto/formulario.html` cuando la petición **no** es HTMX, pero ese archivo no existe. Abrir `/presupuestos/nuevo` o `/presupuestos/{id}/editar` recargando la página o en otra pestaña da error 500. Los tests solo prueban la versión HTMX. Solución sugerida: crear `templates/presupuesto/formulario.html` igual a `apu/formulario.html` (que extienda `base.html` e incluya el partial) | `routers/presupuestos.py:252` |
| Plantilla sin uso aparente | Ningún router renderiza `admin-panel/form.html`. El formulario de usuarios vive en `list.html` (`?nuevo=1`) | `templates/admin-panel/form.html` |
| Rutas de prueba | `/protegido`, `/prueba/solo-admin`, `/prueba/presupuestos` y `/api/saludo` se eliminarán más adelante | `app/main.py` |
| Redirección después del login | Siempre va a `/dashboard`. Hay un comentario para usar `next_url` | `app/main.py` |
| APU repetido en un presupuesto | La restricción única está comentada: hoy un APU puede repetirse en el mismo presupuesto | `models/detalle_presupuesto.py` |
| Codificación de `requirements.txt` | El archivo está en UTF-16, no en UTF-8. `pip` lo lee, pero algunas herramientas no | `requirements.txt` |

---

## 9. Cómo mantener esta guía

Al agregar o cambiar algo, sigue esta lista:

1. **Ruta nueva:** agrégala a la tabla de [la sección 5](#5-mapa-pantalla--url--código) y al inventario de [`rutas.md`](rutas.md). Comprueba las rutas con `python -m scripts.listar_rutas`.
2. **Modelo nuevo o con relaciones nuevas:** actualiza el [diagrama y la tabla de la sección 3](#3-modelos-y-cómo-se-relacionan). Además, impórtalo en `app/models/__init__.py` y `alembic/env.py`, y genera la migración.
3. **Módulo nuevo:** agrega una subsección en la [sección 4](#4-módulos-funcionales) con el mismo formato: qué hace, archivos, dónde lo ve el usuario y roles.
4. **Pendiente resuelto:** quítalo de la [sección 8](#8-estado-del-desarrollo-y-pendientes).
