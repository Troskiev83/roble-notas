---
name: roble-notas
description: Consulta rápida de actividades evaluables y notas oficiales de los hijos en el portal Roble / Raíces (Comunidad de Madrid) vía certificado digital (.p12) o usuario/contraseña (2FA), detectando novedades y generando un Pergamino de Calificaciones estilo Hogwarts en PDF A4 y web responsive. Úsala cuando el usuario pida "ver las notas de los niños", "consultar Roble", "actividades evaluables", "boletín de notas" o "informe PDF de notas".
---

# Roble / Raíces — Consulta Rápida de Notas y Pergamino Hogwarts

Esta skill utiliza el CLI `roble-notas` para consultar directamente el portal **Roble / Raíces** (`https://raices.madrid.org/`) en local, sin abrir navegador, y generar un **Pergamino de Calificaciones estilo Hogwarts** en PDF A4 + versión web responsive lista para compartir con los hijos y abuelos.

## Comandos habituales

```bash
# Consulta completa (todos los hijos, evaluación actual, novedades + PDF + Web local)
roble-notas --open

# Filtrar por hijo o evaluación concreta
roble-notas --hijo Sofia
roble-notas --eval 2

# Incluir trayectoria escolar histórica u observaciones del profesorado
roble-notas --historico --observaciones

# Salida estructurada en JSON (ideal para que el agente resuma novedades)
roble-notas --json

# Regenerar PDF/Web tras cambiar de Casa sin volver a conectar
roble-notas render --open

# Probar instalación con datos ficticios
roble-notas demo --open
```

## Personalizar Casas de Hogwarts y nombre de familia

```bash
roble-notas configure --house "Nombre1=gryffindor" --house "Nombre2=ravenclaw"
roble-notas configure --family-name "Familia García López"
```

Casas disponibles (todas con escudo ilustrado propio): `gryffindor`, `ravenclaw`, `hufflepuff`, `slytherin`.

## Flujo recomendado para el agente

1. Ejecuta `roble-notas --json`.
2. Si devuelve error porque falta configurar credenciales, guía al usuario usando `AGENT_SETUP.md` (certificado `.p12`/`.pfx` en local o 1Password, o usuario y contraseña de Roble).
   - **Seguridad:** nunca pidas al usuario que pegue contraseñas en el chat; indícale que ejecute `roble-notas configure ... --save-keychain` en su terminal o use su bóveda privada de 1Password.
3. Si la cuenta usa usuario+contraseña con 2FA, ejecuta `roble-notas` en terminal interactiva o pasa `--otp <codigo>` tras recibir el SMS/email.
4. Resume al usuario:
   - **Novedades** (actividades nuevas o notas modificadas desde la consulta anterior).
   - **Resumen por hijo** (media, rango T.I.M.O., nota más alta y estado del boletín oficial).
   - **Rutas del PDF A4 y la versión web local** (`pdf_path` y `web_index`).
