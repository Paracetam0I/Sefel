# Publicar SEFEL en la web con Azure App Service (gratis)

Esta guía deja SEFEL publicado en un link del tipo
`https://sefel-apu.azurewebsites.net`. El cliente abre ese link, inicia sesión
y usa todo desde el navegador, sin instalar nada.

Se usa **Azure App Service**, un servicio administrado: ustedes suben el código
y Azure se encarga del servidor, del HTTPS y de reiniciar la app si se cae.
No hay que administrar ninguna máquina.

## Índice
1. [Antes de empezar](#1-antes-de-empezar)
2. [Activar Azure for Students](#2-activar-azure-for-students)
3. [Crear la Web App](#3-crear-la-web-app)
4. [Variables de entorno](#4-variables-de-entorno)
5. [Comando de inicio](#5-comando-de-inicio)
6. [Conectar el repositorio de GitHub](#6-conectar-el-repositorio-de-github)
7. [Primer ingreso](#7-primer-ingreso)
8. [Entregar el link al cliente](#8-entregar-el-link-al-cliente)
9. [Respaldos de la base de datos](#9-respaldos-de-la-base-de-datos)
10. [Límites del plan gratuito](#10-límites-del-plan-gratuito)
11. [Problemas comunes](#11-problemas-comunes)
12. [Qué cambió en el código](#12-qué-cambió-en-el-código)

---

## 1. Antes de empezar

Necesitan:
- Un correo institucional de estudiante, para Azure for Students.
- Acceso de administrador al repositorio en GitHub, para que Azure pueda
  agregar el flujo de despliegue.
- Que los cambios de esta guía ya estén en la rama que se va a publicar
  (normalmente `main`).

## 2. Activar Azure for Students

1. Entrar a <https://azure.microsoft.com/free/students/> e iniciar sesión con
   el correo institucional.
2. Verificar la condición de estudiante. **No se pide tarjeta de crédito.**
3. Al terminar queda una suscripción llamada *Azure for Students*. Incluye
   servicios con nivel gratuito y un crédito anual que se renueva mientras
   sigan siendo estudiantes.

> El plan F1 que usa esta guía es gratuito y no consume ese crédito.

## 3. Crear la Web App

En <https://portal.azure.com>: **App Services → Crear → Aplicación web**.

| Campo | Valor |
|---|---|
| Suscripción | Azure for Students |
| Grupo de recursos | Crear nuevo: `sefel-rg` |
| Nombre | `sefel-apu` (u otro libre). **Define el link:** `https://<nombre>.azurewebsites.net` |
| Publicar | Código |
| Pila del entorno de ejecución | **Python 3.12** |
| Sistema operativo | **Linux** |
| Región | La más cercana que ofrezca el plan gratuito (por ejemplo, *Brazil South* o *East US*) |
| Plan de precios | **Gratis F1** (en "Explorar planes de precios", pestaña *Desarrollo/prueba*) |

En la pestaña **Implementación** se puede dejar la integración con GitHub
desactivada; se conecta después (paso 6). Luego, **Revisar y crear → Crear**.

## 4. Variables de entorno

En la Web App: **Configuración → Variables de entorno → Configuración de la
aplicación**. Agregar estas variables y pulsar **Aplicar**:

| Nombre | Valor | Para qué |
|---|---|---|
| `SECRET_KEY` | Una clave larga al azar (ver abajo) | Firma las cookies de sesión. Si cambia, todos deben volver a iniciar sesión |
| `SEFEL_DATA_DIR` | `/home/sefel` | Carpeta de la base de datos, los logs, etc. En App Service solo `/home` sobrevive a los reinicios y despliegues |
| `SEFEL_HTTPS` | `1` | La cookie de sesión solo viaja por HTTPS |
| `SEFEL_SQLITE_WAL` | `0` | `/home` es un disco de red, donde el modo WAL de SQLite no funciona |
| `SEFEL_ADMIN_PASSWORD` | Contraseña del primer administrador (mínimo 10 caracteres) | Solo se usa si la base no tiene ningún administrador (primer arranque) |
| `SEFEL_ADMIN_USUARIO` | `admin` (opcional) | Nombre de ese primer administrador |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` | Azure instala `requirements.txt` al desplegar |

Para generar `SECRET_KEY`, en cualquier PC con Python:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

> **No guarden estas claves en el repositorio.** Solo van en el portal de Azure.

## 5. Comando de inicio

En **Configuración → Configuración general → Comando de inicio**:

```
python -m scripts.servidor
```

Guardar. Este comando ([`scripts/servidor.py`](../scripts/servidor.py)) hace tres cosas:

1. Prepara la base: la crea la primera vez y aplica las migraciones pendientes en cada versión nueva.
2. Crea el administrador si no existe ninguno.
3. Levanta el servidor en el puerto que asigna Azure.

## 6. Conectar el repositorio de GitHub

En la Web App: **Implementación → Centro de implementación**.

1. Origen: **GitHub**. Autorizar a Azure.
2. Elegir organización, repositorio y rama (`main`).
3. Guardar.

Azure agrega al repositorio un archivo `.github/workflows/<algo>.yml`. Desde
ese momento, **cada push a esa rama publica la versión nueva**. El avance se
ve en la pestaña *Actions* de GitHub o en *Registros* del Centro de
implementación.

> Si el despliegue falla por autenticación, activar
> **Configuración → Configuración general → Credenciales de publicación de
> autenticación básica de SCM** y repetir el paso.

## 7. Primer ingreso

1. Abrir `https://<nombre>.azurewebsites.net`. La primera carga puede tardar
   unos segundos.
2. Iniciar sesión con `SEFEL_ADMIN_USUARIO` (por defecto `admin`) y la
   contraseña definida en `SEFEL_ADMIN_PASSWORD`.
3. En **Administración → Usuarios**, crear las cuentas reales con su rol
   (materiales, presupuestos, solo lectura).

Para ver qué está pasando: **Supervisión → Secuencia de registro** (*Log
stream*). Ahí aparecen las líneas de arranque, por ejemplo
`Base de datos: /home/sefel/data/sefel.db` y `Administrador: ...`.

Opcional: después de crear el administrador se puede borrar
`SEFEL_ADMIN_PASSWORD`. Ya no se usa mientras exista un administrador activo.

## 8. Entregar el link al cliente

Basta con enviarle `https://<nombre>.azurewebsites.net` y su usuario y
contraseña. Al abrir el link sin sesión, llega al login; con sesión, al
dashboard. Los PDF se descargan como cualquier archivo del navegador.

## 9. Respaldos de la base de datos

El plan F1 **no hace respaldos automáticos**. Toda la información está en
`/home/sefel/data/sefel.db`. Para descargar una copia:

1. Entrar a **Herramientas de desarrollo → SSH → Ir**.
2. Crear una copia consistente (sirve aunque la app esté en uso):
   ```bash
   python -c "import sqlite3; s=sqlite3.connect('/home/sefel/data/sefel.db'); d=sqlite3.connect('/home/sefel/respaldo.db'); s.backup(d); d.close()"
   ```
3. Descargarla desde **Herramientas avanzadas (Kudu) → Ir → Debug console → Bash**,
   navegando a `/home/sefel/` y usando el ícono de descarga junto a `respaldo.db`.

Conviene hacerlo al menos una vez por semana, o antes de un cambio grande.

Para **restaurar**: detener la app, subir el respaldo con Kudu como
`/home/sefel/data/sefel.db` (reemplazando el anterior) e iniciarla de nuevo.

## 10. Límites del plan gratuito

| Límite F1 | Qué se nota |
|---|---|
| Se suspende tras un rato sin visitas | La primera carga después tarda unos segundos |
| Cupo diario de CPU (unos 60 minutos) | Sobra para una demo o para pocos usuarios. Si se agota, el sitio responde con error hasta el día siguiente |
| Unos 1 GB de disco | La base SQLite de SEFEL usa unos pocos MB |
| Sin dominio propio | Se usa `*.azurewebsites.net` (con HTTPS incluido) |

Si el uso crece: **Configuración → Escalar verticalmente → B1**. Se paga con el
crédito estudiantil y no hay que tocar el código.

## 11. Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| "Application Error" al abrir el link | La app no arrancó | Revisar la *Secuencia de registro*. Busquen `ERROR: falta la variable de entorno SECRET_KEY` o `falta SEFEL_ADMIN_PASSWORD` |
| Inicio de sesión correcto pero vuelve al login | `SEFEL_HTTPS=1` y se entró por `http://` | Entrar siempre con `https://`. En *Configuración general*, activar **Solo HTTPS** |
| Todos pierden la sesión tras un cambio | Cambió `SECRET_KEY` | Es esperable. Mantengan siempre la misma clave |
| La base aparece vacía tras un despliegue | Falta `SEFEL_DATA_DIR=/home/sefel` y la base quedó fuera de `/home` | Definir la variable. Si había datos, restaurar un respaldo |
| `database is locked` | Muchas escrituras al mismo tiempo sin WAL | Con pocos usuarios no debería pasar. Si se repite, subir a B1 y mover la base a disco local, o migrar a PostgreSQL |
| `La base de datos ... ya no está` al arrancar | Se borró `sefel.db` pero quedó el registro `instalacion.json` | Restaurar el respaldo, o borrar `/home/sefel/instalacion.json` para empezar con una base nueva |
| Error al instalar dependencias en el despliegue | `requirements.txt` con librerías de Windows | No agregar a `requirements.txt` librerías de escritorio. Van en `requirements-escritorio.txt` |

## 12. Qué cambió en el código

Las rutas, las plantillas y los modelos son los mismos que en la versión de
escritorio. Para la web solo se agregó:

| Cambio | Dónde |
|---|---|
| Arranque sin ventana de escritorio, con admin inicial desde variable de entorno | [`scripts/servidor.py`](../scripts/servidor.py) |
| `SEFEL_DATA_DIR`: carpeta de datos configurable | [`app/core/paths.py`](../app/core/paths.py) |
| `SEFEL_HTTPS` y `SEFEL_SQLITE_WAL` | [`app/core/config.py`](../app/core/config.py), [`app/core/db.py`](../app/core/db.py), [`app/main.py`](../app/main.py) |
| `/` redirige al dashboard (o al login); se quitaron las rutas de prueba | [`app/main.py`](../app/main.py) |
| `requirements.txt` en UTF-8 y sin librerías de escritorio | [`requirements.txt`](../requirements.txt), [`requirements-escritorio.txt`](../requirements-escritorio.txt) |

En local todo sigue igual: `python -m scripts.iniciar` abre la ventana de
escritorio si además se instala `requirements-escritorio.txt`, y
`python -m scripts.iniciar --solo-servidor` sirve la app en el navegador.
