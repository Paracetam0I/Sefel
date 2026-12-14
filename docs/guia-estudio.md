# Guía de estudio: cómo presentar y defender SEFEL

Esta guía es para **preparar la presentación con poco tiempo**. Dice qué aprender primero, qué mostrar en la demo, en qué orden y qué responder a las preguntas más probables.

- Mapa completo de archivos: [`arquitectura.md`](arquitectura.md).
- Permisos de cada ruta: [`rutas.md`](rutas.md).
- Cómo entra el cliente con un link: [`acceso-por-link.md`](acceso-por-link.md).
- Cada archivo del código empieza con un comentario **EN SIMPLE** (la idea) y **TÉCNICO** (cómo funciona). Al abrir un archivo, lee primero esa cabecera.

---

## 0. Plan de estudio según el tiempo

| Tiempo disponible | Qué estudiar |
|---|---|
| **30 minutos** | Secciones [1](#1-el-proyecto-en-un-minuto), [2](#2-la-cadena-del-negocio-lo-más-importante) y [4](#4-recorrido-fijo-de-la-demo). Con eso puedes presentar. Ensaya una vez el [acceso por link](acceso-por-link.md) |
| **2 horas** | Lo anterior + [3](#3-fórmulas-con-un-ejemplo), [5](#5-cómo-viaja-una-petición-la-arquitectura-en-una-imagen) y [8](#8-preguntas-probables-y-respuestas-cortas). Ensaya la demo una vez |
| **Un día** | Todo + abrir los [10 archivos clave](#9-los-10-archivos-que-hay-que-saber-abrir) y leer sus cabeceras |

**Consejo:** no intentes memorizar todo el código. Memoriza la **cadena del negocio** (sección 2) y **dónde vive cada eslabón**. Ante cualquier pregunta, ubica el eslabón y abre su archivo.

---

## 1. El proyecto en un minuto

> SEFEL es una aplicación web para una constructora. Permite mantener una **base de datos de recursos** con sus precios (materiales, mano de obra, maquinaria, proveedores), armar **APU** (análisis de precios unitarios: cuánto de cada recurso lleva una partida), **armar presupuestos** con esos APU, aplicar gastos generales, utilidad e IVA, **exportar la cotización en PDF** y, una vez aprobado el presupuesto, hacer **seguimiento** de lo que realmente se gastó contra lo presupuestado.
>
> Se enciende en un PC de la oficina y **el cliente y su equipo entran desde el navegador con un link**, sin instalar nada: en la oficina por la red local y desde fuera con un link público con HTTPS (Cloudflare Tunnel). Los datos quedan en un equipo del cliente. Por dentro es FastAPI + SQLite. Tiene 5 roles de usuario, cierre de sesión por inactividad, bloqueo por intentos fallidos y auditoría.

**Stack, en una línea cada uno:**

| Pieza | Para qué | Por qué se eligió |
|---|---|---|
| **FastAPI** | Servidor web: recibe peticiones y responde HTML | Moderno, rápido, inyección de dependencias (`Depends`) para sesión, usuario y permisos |
| **SQLModel / SQLAlchemy** | Modelos = tablas; consultas en Python | Un solo modelo sirve de tabla y de validación (Pydantic) |
| **SQLite** | Base de datos en un archivo | No necesita un servidor de base de datos aparte ni administración: ideal para una empresa pequeña con un PC servidor |
| **Alembic** | Migraciones (cambios de tablas sin perder datos) | Estándar de SQLAlchemy |
| **Jinja2** | Plantillas HTML generadas en el servidor | El servidor arma la página; no hace falta un framework de frontend |
| **HTMX** | Actualizar partes de la página sin recargarla | Interactividad con atributos HTML (`hx-get`, `hx-post`), sin escribir JavaScript |
| **Alpine.js** | Estado pequeño en el navegador (abrir modales, subtotal en vivo) | Liviano; complementa a HTMX |
| **Tailwind CSS** | Estilos | Clases utilitarias; se compila a `output.css` |
| **ReportLab** | Generar el PDF de la cotización | Librería Python madura para PDF |
| **Modo red (`--red`)** | Que otros equipos entren por el navegador | Ya viene en el proyecto: el PC servidor atiende a toda la oficina |
| **Cloudflare Tunnel** | Link público con HTTPS hacia el PC servidor | Gratis, sin cuenta y sin tocar código (ver [`acceso-por-link.md`](acceso-por-link.md)) |
| **pywebview** | Ventana propia en el PC servidor (opcional) | Reutiliza el motor del sistema (WebView2 en Windows) |
| **PyInstaller** | Empaquetar todo en un `.exe` para el PC servidor | En la oficina no hace falta instalar Python |

---

## 2. La cadena del negocio (lo más importante)

Todo el sistema es esta cadena. Si entiendes cada eslabón, entiendes el proyecto.

```mermaid
flowchart LR
    R["1. Recurso<br/>(Base de Datos)<br/>precio unitario"] --> A["2. APU<br/>asignación de recursos<br/>costo = Σ cantidad × precio"]
    A --> I["3. Ítem del presupuesto<br/>cantidad × costo APU"]
    I --> P["4. Presupuesto<br/>+ GG + utilidad + IVA"]
    P -->|aprobar = congelar precios| S["5. Seguimiento<br/>estimado vs. real"]
    P --> PDF["PDF cotización"]
```

| # | Eslabón | En simple | Tabla (modelo) | Archivo principal |
|---|---|---|---|---|
| 1 | **Recurso** | Cada cosa que se compra o se paga: cemento, jornal, betonera, subcontrato. Tiene unidad y precio | `material` (`Material`) | `routers/materiales.py` |
| 2 | **APU** | La "receta" de una partida: *1 m² de radier lleva 0,10 m³ de hormigón + 0,8 h de jornal…*. Su costo **no se escribe, se calcula** | `apu` + `detalle_apu` (`APU`, `DetalleAPU`) | `routers/apu.py`, `routers/detalle_apu.py` |
| 3 | **Ítem** | Un APU dentro de un presupuesto, con su cantidad: *120 m² de radier* | `detalle_presupuesto` (`DetallePresupuesto`) | `routers/items.py` |
| 4 | **Presupuesto** | Cliente, fechas, estado y totales. Suma los ítems y aplica porcentajes | `presupuesto` (`Presupuesto`) | `routers/presupuestos.py` |
| 5 | **Seguimiento** | Tras aprobar: cuánto se gastó realmente en cada ítem y si hubo ahorro o sobrecosto | (columnas `real_*` de los mismos ítems) | `routers/seguimiento.py` |

Toda la matemática está en **un solo archivo**: [`app/core/calculos.py`](../app/core/calculos.py).

### Las 3 reglas de negocio que siempre preguntan

1. **El costo de un APU se calcula, no se guarda.** Si sube el precio del cemento en la Base de Datos, todos los APU que lo usan suben solos.
2. **Precios congelados al aprobar (RN-06).** Mientras el presupuesto está *En elaboración*, sus ítems siguen el precio vigente de los APU (cambiar un recurso recalcula esos borradores: `recalcularBorradoresConApus`). Al **aprobarlo**, el valor queda fijo en el ítem (`estimated_unit_cost`). Así, una cotización ya enviada al cliente no cambia si mañana sube un precio.
3. **Estados y transiciones** (`TRANSICIONES` en [`models/presupuesto.py`](../app/models/presupuesto.py)):

```mermaid
stateDiagram-v2
    [*] --> EnElaboracion
    EnElaboracion --> Aprobado: aprobar (exige ≥ 1 APU)
    Aprobado --> EnElaboracion: volver (descongela)
    Aprobado --> EnEjecucion
    EnEjecucion --> Terminado
    Terminado --> EnEjecucion: reabrir
```

- Solo *En elaboración* se puede **editar ítems** y **eliminar** el presupuesto.
- **Seguimiento** muestra Aprobado, En ejecución y Terminado (no los borradores: aún no tienen un estimado fijo contra el cual comparar).

---

## 3. Fórmulas (con un ejemplo)

Todo en pesos chilenos enteros. Se calcula con `Decimal` (no `float`) y se redondea **0,5 hacia arriba** (`ROUND_HALF_UP`), porque `round()` de Python redondea al par (2,5 → 2).

| Concepto | Fórmula | Ejemplo |
|---|---|---|
| Costo de un APU | Σ (cantidad × precio del recurso) | 0,10 m³ × $95.000 + 0,8 h × $6.250 = **$14.500 / m²** |
| Subtotal de un ítem | cantidad × costo del APU | 120 m² × $14.500 = **$1.740.000** |
| Costo directo | Σ subtotales | $1.000.000 (supongamos) |
| Gastos generales | directo × % GG | 10 % → $100.000 |
| Utilidad | directo × % utilidad | 15 % → $150.000 |
| Neto | directo + GG + utilidad (o un neto fijo acordado, si se ingresó) | **$1.250.000** |
| IVA | neto × % IVA | 19 % → $237.500 |
| **Total** | neto + IVA | **$1.487.500** |
| Diferencia (seguimiento) | estimado − real | positiva = ahorro; negativa = sobrecosto |

**Pregunta típica:** *¿por qué Decimal?* Porque `0.1 + 0.2` en `float` da `0.30000000000000004`. Con dinero eso produce diferencias de $1 entre el desglose y el total.

---

## 4. Recorrido fijo de la demo

Prepara antes (ver [`acceso-por-link.md`](acceso-por-link.md)):
1. `python -m scripts.iniciar --demo --red` (crea base, usuarios de prueba y datos de ejemplo, y comparte la app).
2. En otra ventana: `cloudflared tunnel --url http://localhost:8765` y copia el link `https://...trycloudflare.com`.
3. Prueba el link desde un celular **con datos móviles** antes de empezar.

Duración: **10–12 minutos**. Sigue siempre el mismo orden: va en el mismo sentido que la cadena del negocio.

| # | Qué mostrar | Qué decir (idea clave) | Si preguntan, abrir |
|---|---|---|---|
| 0 | Abrir **el link** en un navegador (idealmente un celular con datos móviles) | "Así entra el cliente: un link, sin instalar nada. El servidor es un PC de la oficina y los datos quedan ahí" | [`acceso-por-link.md`](acceso-por-link.md) |
| 1 | **Login** con `admin`. Mencionar que hay 5 roles | "Contraseñas con bcrypt; 5 intentos fallidos bloquean la cuenta; 30 min de inactividad cierran la sesión" | `app/main.py` (`procesarLogin`), `core/bloqueo.py` |
| 2 | **Dashboard** | "Cada bloque aparece solo si tu rol tiene permiso" | `routers/dashboard.py`, `core/permisos.py` |
| 3 | **Base de Datos**: filtrar por categoría, abrir un recurso | "Cada recurso tiene código automático por categoría (MAT-, RH-, MAQ-, PROV-). Si cambio un precio, se recalculan los presupuestos en elaboración" | `routers/materiales.py`, `core/codigos.py` |
| 4 | **APU** → abrir uno (p. ej. *Radier G-20*) → su asignación de recursos | "El APU no tiene precio escrito: es la suma de sus recursos. Aquí se ve el desglose por categoría" | `routers/detalle_apu.py`, `calculos.asignacionApu` |
| 5 | Agregar un recurso al APU y ver el costo cambiar sin recargar | "Esto es HTMX: el servidor devuelve solo el trozo de HTML que cambia" | `partials/apu/asignacion.html` |
| 6 | **Presupuestos** → *Nuevo*: elegir/crear cliente | "El código PRE-2026-NNN es automático y reinicia cada año" | `routers/presupuestos.py` (`crear`) |
| 7 | **Agregar APU** al presupuesto: buscar, seleccionar (queda marcado), cantidad, agregar | "El subtotal se calcula en vivo; al guardar, el servidor recalcula todo" | `routers/items.py` (`crearItem`) |
| 8 | Botón **%**: gastos generales, utilidad, IVA | Recitar el ejemplo de la sección 3 | `calculos.calcularMontos` |
| 9 | **Aprobar** el presupuesto | "Al aprobar, los precios se congelan (RN-06). Ya no se pueden cambiar los ítems" | `cambiarEstadoPresupuesto` |
| 10 | **Exportar PDF** | "Lo genera ReportLab en el servidor y el navegador lo descarga como cualquier archivo" | `core/pdf_presupuesto.py` |
| 11 | **Seguimiento** → abrir *PRE-2026-001* → registrar un costo real con el lápiz | "Diferencia = estimado − real. Rojo = sobrecosto. Los totales por categoría se actualizan solos" | `routers/seguimiento.py`, `calculos.diferenciaCostos` |
| 12 | Cerrar sesión y entrar como **viewer** (`viewer` / `viewer123`) | "Puede ver y exportar, pero no editar. Si intenta entrar por URL a una página prohibida, el servidor responde 403: ocultar el botón no basta, se valida en el backend" | `core/permisos.py`, `core/handlers.py` |

**Usuarios de prueba** (los crea `scripts.iniciar`): `admin` / `admin123`, `materiales` / `materiales123`, `presupuestos` / `presupuestos123`, `viewer` / `viewer123`.

**Plan B si falla el link público** (sin internet o se cayó el túnel): seguir en el PC servidor con `http://127.0.0.1:8765`, o desde otro equipo en la misma red con `http://<IP del PC>:8765`. Decir: "el uso diario es en la red de la oficina; el túnel es solo para el acceso remoto".

**Plan C si falla el modo red:** `python -m scripts.iniciar --demo --solo-servidor --puerto 8000` y abrir `http://127.0.0.1:8000` en el navegador.

---

## 5. Cómo viaja una petición (la arquitectura en una imagen)

Ejemplo: el usuario pulsa «Agregar al presupuesto».

```mermaid
sequenceDiagram
    participant N as Navegador (HTMX)
    participant M as Middlewares
    participant D as Depends
    participant R as Router (items.py)
    participant C as calculos.py
    participant B as SQLite
    N->>M: POST /presupuestos/5/items (HX-Request: true)
    M->>M: SessionMiddleware lee la cookie firmada
    M->>D: getSession, CurrentUser, requireRoles
    D-->>N: si no hay sesión o rol → login / 403 (handlers.py)
    D->>R: usuario ya validado
    R->>R: valida cantidad y que el presupuesto sea editable
    R->>B: crea DetallePresupuesto
    R->>C: recalcularPresupuesto()
    C->>B: lee costos de los APU, escribe totales
    R->>B: commit
    R-->>M: fragmento HTML (partials/presupuesto/items.html)
    M-->>N: + cabecera HX-Trigger con el aviso «APU agregado»
    N->>N: HTMX reemplaza solo ese panel
```

**Las 5 capas** (de afuera hacia adentro):

1. **Arranque**: `scripts/iniciar.py --red` / `client.py --red` → `core/inicializacion.py` (crea/migra la base y el admin) → uvicorn atendiendo a la red (y, opcionalmente, la ventana en el PC servidor). Para el acceso remoto, Cloudflare Tunnel reenvía el link público a ese uvicorn.
2. **Aplicación**: `app/main.py` (crea FastAPI, middlewares, routers, login).
3. **Routers**: `app/core/routers/*.py` (una sección por archivo).
4. **Lógica y datos**: `app/models/` (tablas) y `app/core/*.py` (cálculos, validaciones, permisos, PDF).
5. **Vista**: `app/templates/` (páginas completas y `partials/` para HTMX).

**Página completa vs. fragmento:** cada router pregunta `_esHtmx(request)`. Si la petición viene de HTMX devuelve solo un `partials/...html`; si es una navegación normal, la página entera. Por eso la app también funciona sin JavaScript.

---

## 6. Seguridad (lo que se debe saber explicar)

| Tema | Cómo funciona | Archivo |
|---|---|---|
| Contraseñas | Se guardan como hash **bcrypt** (con sal aleatoria). Nunca en texto plano | `core/security.py` |
| Sesión | Cookie **firmada** con `SECRET_KEY` (el navegador la lee pero no puede modificarla sin invalidarla) | `main.py` (`SessionMiddleware`), `core/config.py` |
| Inactividad | 30 min sin actividad → sesión cerrada. Lo valida el **servidor** en cada petición; el navegador además avisa "sigo aquí" (`/api/sesion/actividad`) | `core/dependencies.py`, `base.html` |
| Intentos fallidos | 5 seguidos → cuenta desactivada. Si es el **único ADMIN**, solo 15 min de bloqueo (si no, nadie podría desbloquearlo) | `core/bloqueo.py` |
| Roles | 5 roles; una tabla única dice quién entra a qué. Backend: `requireRoles` (403). Frontend: `puede()` solo oculta botones | `core/permisos.py` |
| Auditoría | Bloqueos, reactivaciones y desactivaciones quedan registrados | `models/auditoria.py` |
| Inyección SQL | Las consultas usan el ORM con parámetros; en búsquedas, `autoescape=True` evita que `%` o `_` actúen como comodines | routers |
| XSS | Jinja2 escapa el HTML por defecto | `app/templates.py` |

**Roles:**

| Rol | Puede |
|---|---|
| `ADMIN` | Todo, incluida la gestión de usuarios |
| `MATERIALS` | Base de Datos y APU |
| `BUDGETS` | Presupuestos y seguimiento |
| `BOTH` | MATERIALS + BUDGETS |
| `VIEWER` | Ver y exportar presupuestos y seguimiento, sin editar |

---

## 7. Base de datos (lo que se debe saber explicar)

```mermaid
erDiagram
    MATERIAL ||--o{ DETALLE_APU : "RESTRICT"
    APU ||--o{ DETALLE_APU : "CASCADE"
    APU ||--o{ DETALLE_PRESUPUESTO : "RESTRICT"
    PRESUPUESTO ||--o{ DETALLE_PRESUPUESTO : "CASCADE"
    CLIENTE ||--o{ PRESUPUESTO : ""
    USER ||--o{ PRESUPUESTO : "crea"
```

- **CASCADE**: borrar un presupuesto borra sus ítems; borrar un APU borra su asignación de recursos.
- **RESTRICT**: no se puede borrar un recurso que usa un APU, ni un APU que usa un presupuesto. Por eso existen **activar/desactivar** en lugar de borrar.
- **Claves foráneas activadas**: SQLite las ignora por defecto; `core/db.py` las enciende (`PRAGMA foreign_keys=ON`) en cada conexión.
- **Modo WAL**: permite leer mientras otro escribe. Con él, la app soporta varios usuarios a la vez (medido: 50 usuarios simultáneos sin errores; ver README, «Capacidad»).
- **`mode=rw`**: la app nunca crea una base vacía por accidente. Si el archivo desaparece, avisa en vez de seguir con datos en blanco.
- **Alembic**: cada cambio de tablas es un archivo en `alembic/versions/`. La tabla `alembic_version` dice en qué versión está la base; al arrancar se aplica `upgrade head`.
- **Dónde está la base**: en el PC servidor, en la carpeta de datos del usuario (en Windows, `C:\Users\<usuario>\AppData\Local\inacap\APU sefel\data\sefel.db`; en Linux, `~/.local/share/APU sefel/data/sefel.db`), no dentro del programa, para que actualizar el `.exe` no borre los datos. Todos los que entran por el link trabajan sobre esa misma base.

---

## 8. Preguntas probables y respuestas cortas

**¿Cómo entra el cliente?**
Con un link en el navegador, sin instalar nada. En la oficina, `http://<IP del PC servidor>:8765`; desde fuera, un link `https://...trycloudflare.com` que crea Cloudflare Tunnel. Funciona en PC, tablet o celular.

**¿Por qué no está en la nube (Azure, Render, etc.)?**
Porque los planes gratuitos no conservan una base SQLite o exigen tarjeta, y los de pago son un costo mensual para el cliente. Con un PC de la oficina como servidor, **el cliente es dueño de sus datos**, no depende de un proveedor externo y no paga mensualidad. Si en el futuro lo quisiera en la nube, el código ya es web: se despliega sin reescribirlo.

**¿Es seguro un link público?**
El link solo lleva al login. Las contraseñas están cifradas con bcrypt, 5 intentos fallidos bloquean la cuenta, la sesión se cierra a los 30 minutos sin actividad y cada ruta valida permisos en el servidor. El túnel usa HTTPS, así que la contraseña no viaja en texto plano. Antes de compartirlo se cambian las contraseñas de prueba.

**¿Qué pasa si se apaga el PC servidor?**
Nadie puede entrar hasta que se encienda de nuevo; los datos no se pierden porque están en el archivo `sefel.db`. Es el mismo modelo que un servidor de archivos de oficina.

**¿Por qué una app web y no una app de escritorio "pura"?**
Porque una sola instalación atiende a toda la oficina y a quien entre por el link; una app de escritorio pura exigiría instalarla en cada PC con datos separados. Además HTML + Tailwind es más rápido de desarrollar que una interfaz nativa.

**¿Por qué SQLite y no PostgreSQL o MySQL?**
Es para una empresa pequeña con un PC servidor: SQLite no necesita un servidor de base de datos aparte ni administración, es un solo archivo fácil de respaldar, y con WAL soporta los usuarios simultáneos que se necesitan. Si creciera, SQLAlchemy permite cambiar de motor con pocos cambios.

**¿Por qué HTMX y no React?**
La lógica y el HTML viven en el servidor, en un solo lenguaje (Python). HTMX da la interactividad (actualizar partes de la página) sin un segundo proyecto de frontend ni una API JSON aparte.

**¿Qué pasa si cambia el precio de un material?**
Se recalculan los APU que lo usan (su costo es una suma, no un valor guardado) y los presupuestos **En elaboración** que usan esos APU. Los aprobados no cambian: precios congelados (RN-06).

**¿Cómo evitan que un usuario sin permiso haga algo?**
En el backend: cada ruta declara los roles permitidos con `requireRoles`; si el rol no está, responde 403 antes de ejecutar el código. Ocultar botones en el frontend (`puede()`) es solo comodidad.

**¿Qué pasa si dos personas guardan a la vez?**
SQLite en modo WAL serializa las escrituras: la segunda espera hasta 15 s (`busy_timeout`) en vez de fallar. Los códigos correlativos (PRE-2026-NNN) se reintentan si chocan (`conGuardadoReintentando`).

**¿Qué pasa si alguien se equivoca de contraseña muchas veces?**
A los 5 intentos la cuenta se desactiva y un ADMIN debe reactivarla. Si es el único ADMIN, solo se bloquea 15 min. Todo queda en la auditoría.

**¿Cómo saben que los cálculos están bien?**
Hay **346 pruebas automáticas** (`pytest`) que cubren cálculos, permisos, validaciones, estados, seguimiento y PDF. Por ejemplo, `tests/test_costos_presupuesto.py` y `tests/test_seguimiento.py`.

**¿Qué es un APU?**
Análisis de Precio Unitario: cuánto cuesta producir **una unidad** de una partida (1 m², 1 m³, 1 punto eléctrico), desglosado en los recursos que la componen.

**¿Por qué el estado "Aprobado" congela los precios?**
Porque es el momento en que la cotización se comprometió con el cliente. Si después sube un material, la diferencia aparece en **Seguimiento** como sobrecosto, no como un cambio silencioso del presupuesto.

**¿Cómo se instala en el cliente?**
Solo en **un** PC de la oficina: PyInstaller empaqueta Python, las librerías y las plantillas en un `.exe` (`build.spec`), que se abre con `--red`. Al abrirlo crea o migra la base y el usuario administrador automáticamente. Los demás equipos y el cliente no instalan nada: usan el link.

---

## 9. Los 10 archivos que hay que saber abrir

En este orden. Lee la cabecera de cada uno (los primeros 20–30 renglones).

| # | Archivo | Por qué |
|---|---|---|
| 1 | [`app/core/calculos.py`](../app/core/calculos.py) | Toda la matemática del negocio |
| 2 | [`app/models/presupuesto.py`](../app/models/presupuesto.py) | Estados, transiciones y totales |
| 3 | [`app/core/routers/items.py`](../app/core/routers/items.py) | El flujo completo de agregar un APU a un presupuesto |
| 4 | [`app/core/routers/presupuestos.py`](../app/core/routers/presupuestos.py) | Crear, editar, aprobar (`cambiarEstadoPresupuesto`), PDF |
| 5 | [`app/core/routers/detalle_apu.py`](../app/core/routers/detalle_apu.py) | La asignación de recursos de un APU |
| 6 | [`app/core/permisos.py`](../app/core/permisos.py) | Quién puede qué (una sola tabla) |
| 7 | [`app/core/dependencies.py`](../app/core/dependencies.py) | Sesión, inactividad y `requireRoles` |
| 8 | [`app/core/bloqueo.py`](../app/core/bloqueo.py) | Intentos fallidos y auditoría |
| 9 | [`app/main.py`](../app/main.py) | Cómo se arma la app y el login |
| 10 | [`app/core/db.py`](../app/core/db.py) | Conexión a SQLite, WAL y claves foráneas |

---

## 10. Puntos débiles conocidos (mejor decirlos antes de que los pregunten)

Reconocer límites con una propuesta de mejora suele sumar puntos:

| Límite | Propuesta |
|---|---|
| Los listados cargan todos los registros; con miles de APU o presupuestos serían más lentos | Paginar y filtrar en la consulta SQL |
| Un mismo APU puede agregarse dos veces al mismo presupuesto (no hay restricción única) | Agregar un índice único (`id_presupuesto`, `id_apu`) en `models/detalle_presupuesto.py`, o sumar la cantidad al ítem existente |
| SQLite en modo WAL no funciona si la base está en una carpeta de red compartida | Usar el modo red (`--red`): un PC aloja la base y los demás entran por navegador |
| Quedan rutas de prueba en `app/main.py` (`/protegido`, `/prueba/...`, `/api/saludo`) | Eliminarlas antes de la versión final |
| Tras el login siempre se va al dashboard, no a la página que se pidió | Usar el parámetro `next` que ya se envía |
| El PC servidor debe estar encendido con SEFEL abierto para que el link funcione | Dejarlo como servicio que arranca con Windows, o a futuro desplegarlo en la nube (el código ya es web) |
| El link de `trycloudflare.com` cambia cada vez que se reinicia el túnel | Túnel con nombre fijo (Cloudflare con dominio propio) o Tailscale Funnel, ambos gratuitos |
| Los usuarios de prueba tienen contraseñas conocidas | Cambiarlas o desactivarlos antes de compartir el link; en la instalación real (`client.py` o `.exe`) solo se crea `admin` |
