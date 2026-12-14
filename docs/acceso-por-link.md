# Acceso por link: cómo entra el cliente a SEFEL

SEFEL es una aplicación web. Se enciende en **un PC de la oficina** (el
"PC servidor") y todos los demás, incluido el cliente, entran **desde el
navegador con un link**. No instalan nada.

No requiere cambios de código: usa el **modo red** que ya trae el proyecto y,
para entrar desde fuera de la oficina, un **túnel gratuito de Cloudflare**.

```
PC servidor (Windows, SEFEL encendido en modo red)
   ├─ En la misma red (oficina, wifi):  http://<IP del PC>:8765            → link local
   └─ Desde cualquier lugar:            https://xxxx.trycloudflare.com     → link público con HTTPS
```

## Índice
1. [Encender SEFEL en modo red](#1-encender-sefel-en-modo-red)
2. [Link público con Cloudflare Tunnel](#2-link-público-con-cloudflare-tunnel)
3. [Antes de compartir el link](#3-antes-de-compartir-el-link)
4. [Qué recibe el cliente](#4-qué-recibe-el-cliente)
5. [Límites y cómo explicarlos](#5-límites-y-cómo-explicarlos)
6. [Problemas comunes](#6-problemas-comunes)

---

## 1. Encender SEFEL en modo red

En el PC servidor, desde la carpeta del proyecto (con el entorno virtual activo):

```powershell
python -m scripts.iniciar --red
```

Al iniciar muestra las direcciones para los demás equipos, por ejemplo
`http://192.168.1.20:8765`. Ese link ya funciona para cualquiera conectado a la
**misma red**.

- La primera vez, Windows pregunta por el firewall: pulsar **Permitir** en
  **redes privadas**.
- Para una instalación real (sin usuarios de prueba), usar `python client.py --red`
  o el ejecutable `MiApp.exe --red`: crean solo el usuario `admin`.
- Más detalle en el README, sección *Varios usuarios a la vez (modo red)*.

## 2. Link público con Cloudflare Tunnel

Sirve para entrar **desde fuera de la oficina** (otra red, datos móviles). Es
gratis y no pide cuenta.

**Instalación, una sola vez** (PowerShell):

```powershell
winget install --id Cloudflare.cloudflared
```

Si `winget` no está disponible, se puede descargar `cloudflared-windows-amd64.exe`
desde la página de releases de Cloudflare en GitHub (`cloudflare/cloudflared`).

**Cada vez que se quiera compartir** (con SEFEL ya encendido, en otra ventana de PowerShell):

```powershell
cloudflared tunnel --url http://localhost:8765
```

Entre los mensajes aparece un recuadro con el link, por ejemplo:

```text
Your quick Tunnel has been created! Visit it at:
https://palabras-al-azar.trycloudflare.com
```

Ese es el link para el cliente. Mientras esa ventana siga abierta, el link
funciona. Al cerrarla (o con `Ctrl+C`) el link deja de existir.

## 3. Antes de compartir el link

Con un link público, cualquiera que lo tenga llega al login. Por eso:

1. Entrar como `admin` → **Administración → Usuarios**.
2. **Cambiar la contraseña de `admin`.** La inicial (`admin123`) es conocida.
3. Si se arrancó con `scripts.iniciar`, existen además `materiales`,
   `presupuestos` y `viewer` con contraseñas conocidas: **cambiarlas o
   desactivarlos**.
4. Crear la cuenta del cliente con su propio rol y contraseña.

La app ya protege el resto: bloquea la cuenta tras 5 intentos fallidos, cierra
la sesión tras 30 minutos sin actividad y valida los permisos en el servidor.

## 4. Qué recibe el cliente

Un mensaje como este:

> Link: https://palabras-al-azar.trycloudflare.com
> Usuario: (su usuario) · Contraseña: (su contraseña)
>
> Funciona en cualquier navegador (PC, tablet o celular). Los PDF se descargan
> como cualquier archivo.

## 5. Límites y cómo explicarlos

| Límite | Explicación |
|---|---|
| El PC servidor debe estar encendido con SEFEL abierto | Es el modelo de "servidor en la oficina": los datos quedan en un equipo del cliente, no en una nube de terceros que puede cambiar de precio o condiciones |
| El link `trycloudflare.com` **cambia cada vez** que se inicia el túnel | Para una demo o uso puntual basta. Para un link fijo: un túnel con nombre (Cloudflare con cuenta y dominio propio) o Tailscale Funnel, ambos gratuitos |
| Los túneles rápidos de Cloudflare son para pruebas, sin garantía de disponibilidad | El uso diario es en la red de la oficina, que no depende de internet; el túnel es para el acceso remoto |
| Respaldos | Toda la información está en un archivo (`sefel.db`) en el PC servidor; respaldarlo es copiar ese archivo con SEFEL cerrado. Ver README, *Dónde se guardan los datos* |

## 6. Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| Desde otro PC de la oficina no carga `http://<IP>:8765` | Firewall de Windows | Permitir SEFEL/Python en redes privadas, o abrir el puerto 8765 |
| El link de Cloudflare muestra error 502 o 1033 | SEFEL no está encendido, o está en otro puerto | Encender SEFEL con `--red` (puerto 8765) y volver a crear el túnel |
| El link antiguo ya no funciona | Se reinició el túnel | Es normal: copiar el link nuevo y reenviarlo |
| `cloudflared` no se reconoce como comando | Se instaló con la terminal abierta | Cerrar y abrir PowerShell |
| El celular entra pero la sesión se cierra | 30 minutos sin actividad | Comportamiento esperado (seguridad); volver a iniciar sesión |
