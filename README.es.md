# Pyladon Guard

[English](README.md) · [简体中文](README.zh-CN.md) · [Français](README.fr.md) · **Español**

<p align="center">
  <img src="brand/out/banner.png" alt="Pyladon Guard · 本地 AI 环境守卫" width="860">
</p>

Un guardián local para entornos de programación con IA. Un solo cliente gratuito protege
**Claude Code**, **Codex** y **Gemini CLI** en la misma máquina: monitorización de las
conexiones de todos los procesos a nivel de interfaz de red, 21 comprobaciones de entorno
en solo lectura y análisis del ritmo de uso de tokens.

Pyladon inspecciona todas las conexiones salientes a **nivel de tarjeta de red** y etiqueta
cada una como `allow` / `warn` / `block`. ¿Por qué no a nivel de dirección de API? Porque
Claude Code no solo llama a una API: abre el navegador, ejecuta scripts de Python, hace
`git pull`. Vigilar únicamente `ANTHROPIC_BASE_URL` deja pasar la mayor parte del tráfico.

## Productos

| Producto | Estado | Notas |
|---|---|---|
| **Pyladon Guard** | Este repositorio · gratuito | Monitorización y protección, Claude Code / Codex / Gemini |
| Pyladon Airlock | Beta privada · de pago | Aislamiento por máquina virtual, destruida al terminar la sesión |
| pyladon-portal | Sitio web | Sitio estático de pyladon.com, sin dependencia de código |

Los tres clientes comparten un mismo motor de recogida y decisión; las diferencias están
solo en `pyladon_guard/profiles/*.json`. Este repositorio se publicaba antes en tres
versiones (`For Claude` / `For Codex` / `For Gemini`) y ahora se distribuye como una sola.

## Funciones

| Capacidad | Detalle |
|---|---|
| Monitorización de red | Tabla de conexiones del sistema, TCP + UDP, todos los procesos. Sin lista blanca por nombre |
| Tres veredictos | `allow` / `warn` / `block`. Un permiso siempre lleva motivo: loopback, red local, proxy local, captura por TUN o proxy desactivado |
| Comprobación de entorno | 21 comprobaciones en solo lectura, cinco grupos, cada una asociada a la capa de aislamiento que la eliminaría (L0–L3) |
| Análisis de comportamiento | Tokens por hora local, ventana de pico de 3 horas, coherencia con el ritmo de la región |
| Referencia regional | Declara el país de la cuenta; zona horaria, idioma y horas de actividad se comparan con esa región |
| Congelación de procesos | Congela el sujeto implicado ante reglas graves; liberación con un clic |

## Instalación

Windows 10 / 11 (x64), archivo portable de unos 24 MB. Descomprima y ejecute: sin
instalador, sin servicio, sin inicio automático. Borre la carpeta para desinstalar.

1. Descargue el último `pyladon-guard.exe` desde [Releases](https://github.com/qingchuang360/pyladon-guard/releases)
2. Ejecútelo: el primer arranque hace una comprobación de entorno (unos 6 segundos)
3. La detección funciona como usuario normal; **cortar** conexiones requiere permisos de
   administrador

Desde el código fuente:

```bash
python -m pyladon_guard --serve      # panel + monitorización
python -m pyladon_guard --selftest   # sonda de salida
python -m pyladon_guard --simulate   # autoprueba de la lógica de veredicto
```

## Cómo funciona

```
1. Recoger   leer la tabla de conexiones una vez por segundo
2. Decidir   comparar cada conexión con el estado del proxy y del TUN
3. Actuar    registrar, notificar o cortar la conexión
```

No se proxifica, reenvía ni tuneliza nada. Pyladon no toca `ANTHROPIC_BASE_URL`,
`HTTPS_PROXY`, el archivo hosts ni el enrutamiento.

## Veredictos

- **Allow** — loopback, dirección privada, salida por el proxy local, captura por TUN o
  ningún proxy activo. El motivo queda registrado junto a la entrada.
- **Warn** — hay proxy activo pero la conexión sale directa a Internet. UDP se degrada
  explícitamente a advertencia porque no se puede cortar.
- **Block** — regla grave activada y corte automático habilitado. Sin permisos de
  administrador se reduce a un registro, y la interfaz lo indica.

## Referencia regional

Toda comprobación necesita una referencia: cómo es un usuario normal de ese país. Elija
una región objetivo en Ajustes (11 regiones), o deje `auto` para deducirla de la zona
horaria del sistema.

La comparación es deliberadamente simple: el desfase horario debe pertenecer a la región
(EE. UU. admite siete zonas), el idioma del sistema debe ser uno de los habituales, y
fallar en ambos a la vez es un hallazgo grave, no un aviso.

El análisis de comportamiento usa la misma referencia, pero convierte las marcas de
tiempo a la **hora local de la región** antes de agruparlas. Declarar EE. UU. trabajando
a las 14:00 UTC+8 equivale a la 01:00 en Nueva York: eso es lo que ve la plataforma.

`auto` es solo una deducción; la interfaz siempre indica «manual» o «deducido».

## Privacidad

Todo se ejecuta en local: sin cuenta, sin punto de telemetría, sin envío alguno. El cliente
lee la tabla de conexiones, los archivos de configuración locales y los registros de sesión
locales; solo escribe su propio registro en `%APPDATA%\pyladon`.

## Alcance y límites

- No descifra TLS: solo se inspeccionan metadatos de conexión.
- No modifica su configuración: ni `settings.json`, ni hosts, ni proxy.
- Solo Windows por ahora; la capa de plataforma está aislada, macOS/Linux no implementados.
- La congelación es de mejor esfuerzo: sin permisos de administrador solo se observa.

## Documentación

Las notas técnicas completas — arquitectura, máquina de estados, clasificación de fugas,
las 21 comprobaciones, el modelo de aislamiento y el empaquetado — están en chino:
[README.zh-CN.md](README.zh-CN.md).

## Licencia

Código disponible para revisión y uso personal. La redistribución comercial requiere
autorización. El nombre y el logotipo Pyladon son marcas de su titular.
