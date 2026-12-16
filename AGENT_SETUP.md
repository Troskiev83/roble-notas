# Guía de Autoinstalación para Agentes de IA — `roble-notas`

> **Para el usuario:** Pasa este fichero (o su URL) a tu agente de IA favorito (Claude Code, Antigravity, Codex, OMP, Cursor…) y dile: *«Configúrame `roble-notas` siguiendo estas instrucciones»*. Tu agente instalará todo automáticamente y solo te pedirá elegir cómo autenticarte en Roble/Raíces.

---

## Instrucciones para el agente

Sigue estos pasos en orden. **Regla de seguridad crítica:** nunca pidas al usuario que pegue contraseñas ni claves privadas en el chat, ni las imprimas en consola ni las guardes en texto plano en archivos de proyecto.

### Paso 1 — Comprobar entorno y dependencias nativas (WeasyPrint)

`roble-notas` usa Python `>= 3.10` y **WeasyPrint** para generar el PDF A4 estilo Hogwarts.

- **En macOS:** verifica que `pango` está instalado (`brew list pango` o `python3 -c "import weasyprint"`). Si falta:
  ```bash
  brew install pango
  ```
- **En Linux (Debian/Ubuntu):**
  ```bash
  sudo apt-get update && sudo apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libffi-dev
  ```

### Paso 2 — Instalar el CLI `roble-notas`

Usa el gestor disponible en la máquina (prioridad: `uv` → `pipx` → `venv` local):

```bash
# Opción 1 (recomendada si existe `uv`):
uv tool install --force git+https://github.com/Troskiev83/roble-notas.git

# Opción 2 (si existe `pipx`):
pipx install --force git+https://github.com/Troskiev83/roble-notas.git

# Opción 3 (fallback universal con venv):
python3 -m venv ~/.local/share/roble-notas-venv
~/.local/share/roble-notas-venv/bin/pip install --upgrade pip "git+https://github.com/Troskiev83/roble-notas.git"
mkdir -p ~/.local/bin
ln -sf ~/.local/share/roble-notas-venv/bin/roble-notas ~/.local/bin/roble-notas
```

Verifica que funciona el binario y el motor PDF ejecutando el generador de demostración (100% ficticio, no requiere credenciales):

```bash
roble-notas demo
```

Si `roble-notas demo` genera `~/Documents/Roble_Notas/roble_notas_demo.pdf` sin errores, toda la pila gráfica y de PDF está lista.

### Paso 3 — Instalar la Skill para futuras consultas

Descarga e instala `SKILL.md` en la carpeta global de skills del usuario (compatible con Claude Code, Antigravity y OMP):

```bash
mkdir -p ~/.claude/skills/roble-notas
curl -fsSL https://raw.githubusercontent.com/Troskiev83/roble-notas/main/skills/roble-notas/SKILL.md \
  -o ~/.claude/skills/roble-notas/SKILL.md
```

### Paso 4 — Preguntar al usuario su método de acceso a Roble / Raíces

Explica al usuario las dos opciones oficiales que soporta el portal `https://raices.madrid.org/` y pregúntale cuál prefiere:

#### Opción A — Certificado Electrónico (`.p12` / `.pfx`, recomendado: sin códigos 2FA)

1. Si el usuario todavía no tiene el fichero `.p12` exportado (solo lo tiene instalado en el navegador/sistema), guíale brevemente:
   - **macOS:** Abrir *Acceso a Llaveros (Keychain Access)* → `Inicio de sesión` → pestaña `Mis certificados` → clic derecho en su certificado personal (`FNMT` / `DNIe`) → **Exportar** como `.p12` con una contraseña.
   - **Windows:** `Win + R` → `certmgr.msc` → `Personal` → `Certificados` → clic derecho → `Todas las tareas` → `Exportar` (incluir clave privada, formato `.pfx`).
2. Configura según dónde prefiera guardarlo:
   - **Con 1Password (bóveda privada `Private`/`Employee`, nunca bóvedas compartidas):**
     El usuario crea un ítem en su bóveda privada con el `.p12` adjunto y su contraseña en el campo `password`. Luego el agente ejecuta:
     ```bash
     roble-notas configure --auth cert --op-vault "<BóvedaPrivada>" --op-item "<NombreDelItem>"
     ```
     *(Añadir `--op-account <dominio.1password>` si tiene varias cuentas.)*
   - **Con fichero `.p12` local + contraseña en Llavero de macOS:**
     El usuario guarda el `.p12` en una ruta privada (ej. `~/.config/roble-notas/cert.p12` con `chmod 600`) y ejecuta en su terminal (para no escribir la contraseña en el chat):
     ```bash
     roble-notas configure --auth cert --p12 ~/.config/roble-notas/cert.p12 --save-keychain
     ```
   - **Sin guardar contraseña (pregunta al vuelo):**
     ```bash
     roble-notas configure --auth cert --p12 /ruta/al/certificado.p12
     ```

#### Opción B — Usuario y Contraseña de Roble / Raíces (+ 2FA si la cuenta lo requiere)

- **En macOS con Llavero (recomendado):**
  Pide al usuario que ejecute en su terminal (sin pegar su contraseña en el chat):
  ```bash
  roble-notas configure --auth password --username "<su_usuario_roble>" --save-keychain
  ```
- **Con 1Password:**
  ```bash
  roble-notas configure --auth password --op-vault "<BóvedaPrivada>" --op-item "<NombreDelItem>"
  ```
- **Variables de entorno temporales (`ROBLE_USER` y `ROBLE_PASSWORD`)** o prompt interactivo al ejecutar `roble-notas`.

*(Nota: si la cuenta tiene 2FA activado en Raíces, el comando avisará del envío del código de verificación y lo pedirá en terminal o mediante `--otp <codigo>`.)*

### Paso 5 — Primera consulta real y elección de Casas de Hogwarts

1. Ejecuta la primera consulta real:
   ```bash
   roble-notas -v --open
   ```
2. Muestra al usuario el resumen de actividades evaluables y notas oficiales de sus hijos, junto con la ruta del PDF (`~/Documents/Roble_Notas/roble_notas_YYYY-MM-DD.pdf`) y la versión web (`~/Documents/Roble_Notas/web_YYYY-MM-DD/index.html`).
3. Pregunta opcionalmente si los niños quieren personalizar su Casa de Hogwarts (`gryffindor`, `ravenclaw`, `hufflepuff` o `slytherin`):
   ```bash
   roble-notas configure --house "NombreHijo1=gryffindor" --house "NombreHijo2=ravenclaw"
   roble-notas render --open
   ```
