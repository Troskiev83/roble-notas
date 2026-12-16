# 🦉 roble-notas — Pergamino de Calificaciones estilo Hogwarts para Roble / Raíces

Consulta rápida desde terminal (o desde tu agente de IA) de las **actividades evaluables** y **notas oficiales** de tus hijos en el portal **Roble / Raíces de la Comunidad de Madrid**, generando automáticamente:

- 📜 **Pergamino PDF A4 estilo Hogwarts** (portada familiar con castillo ilustrado + una caja de Casa por hijo + un pergamino individual imprimible por cada alumno con sus colores y escudo).
- 📈 **Gráficos vectoriales SVG** de evolución cronológica de notas (con línea de media y estrella en el pico) y barras comparativas (**Nota más alta / Nota media / Nota más baja** + medias por asignatura con rango mín.–máx.).
- ✨ **Versión Web responsive** (`index.html` + botón de descarga PDF A4) con fondo nocturno estrellado, perfecta para compartir por WhatsApp con los niños y los abuelos.
- 🔔 **Detección automática de novedades** (*Correo de Lechuzas*) comparando contra la última consulta.
- 🔐 **Dos modos de acceso, 100% local:** **Certificado Digital (`.p12`/`.pfx` vía mTLS)** o **Usuario y Contraseña de Roble (con soporte 2FA)**.

![Vista previa del Pergamino de Calificaciones (datos ficticios de demostración)](docs/preview_cover.png)

---

## ⚡ Instalación en 10 segundos con tu Agente de IA

Si usas **Claude Code**, **Antigravity**, **Codex**, **OMP**, **Cursor** o cualquier agente con acceso a terminal, simplemente copia y pega esto en tu chat:

```text
Instálame y configúrame roble-notas siguiendo paso a paso:
https://raw.githubusercontent.com/Troskiev83/roble-notas/main/AGENT_SETUP.md
```

Tu agente instalará las dependencias, comprobará que el PDF se genera bien con una demo, instalará la skill para futuras consultas y **solo te pedirá elegir cómo autenticarte en Raíces** (sin exponerte contraseñas en el chat).

---

## 🛠️ Instalación manual

Requiere **Python 3.10+** y librerías nativas de Pango para WeasyPrint (`brew install pango` en macOS; `sudo apt install libpango-1.0-0 libpangoft2-1.0-0` en Debian/Ubuntu).

```bash
# Con uv (recomendado)
uv tool install git+https://github.com/Troskiev83/roble-notas.git

# O con pipx
pipx install git+https://github.com/Troskiev83/roble-notas.git
```

### Prueba rápida sin credenciales (datos ficticios)

```bash
roble-notas demo --open
```

Genera un boletín de ejemplo en `~/Documents/Roble_Notas/roble_notas_demo.pdf` y `~/Documents/Roble_Notas/web_demo/index.html`.

---

## 🔐 Configuración de acceso

### Opción 1 — Certificado Digital (`.p12` / `.pfx`, sin códigos 2FA)

```bash
# Con fichero .p12 local y contraseña guardada en el Llavero de macOS
roble-notas configure --auth cert --p12 ~/.config/roble-notas/cert.p12 --save-keychain

# O leyendo .p12 + contraseña al vuelo desde tu bóveda privada de 1Password
roble-notas configure --auth cert --op-vault "Private" --op-item "Certificado FNMT"
```

### Opción 2 — Usuario y Contraseña de Roble / Raíces (con 2FA si aplica)

```bash
# Guardando la contraseña en el Llavero de macOS
roble-notas configure --auth password --username "tu_usuario_roble" --save-keychain

# O leyendo usuario y contraseña desde 1Password
roble-notas configure --auth password --op-vault "Private" --op-item "Roble Raíces"
```

---

## 🏰 Personalizar Casas de Hogwarts y uso diario

```bash
# Consulta completa (todos los hijos, evaluación actual, PDF + Web + abrir PDF)
roble-notas --open

# Elegir la Casa de cada hijo (gryffindor, ravenclaw, hufflepuff, slytherin)
roble-notas configure --house "Sofia=gryffindor" --house "Mateo=ravenclaw"
roble-notas render --open

# Consultar otra evaluación, trayectoria escolar histórica u observaciones
roble-notas --eval 2
roble-notas --historico --observaciones

# Salida JSON para automatizaciones o agentes
roble-notas --json
```

---

## 🔒 Privacidad, Seguridad y Aviso Legal

- **100% local:** tus credenciales, certificado y calificaciones **nunca salen de tu ordenador** salvo las conexiones HTTPS directas oficiales a `raices.madrid.org`, `gestiona3.madrid.org` y `gestiona2.comunidad.madrid`.
- **Cero secretos en disco plano:** `~/.config/roble-notas/config.json` (permisos `0600`) solo guarda rutas o referencias de Llavero/1Password. Al negociar mTLS con certificado `.p12`, el material temporal se crea con permisos `0600`, se sobreescribe con ceros y se elimina inmediatamente en `finally:`.
- **Proyecto no oficial:** esta herramienta es un cliente de solo lectura independiente para uso personal de familias de la Comunidad de Madrid y no está afiliada ni avalada por la Consejería de Educación de la Comunidad de Madrid ni por Warner Bros. / Wizarding World.

## Licencia

MIT
