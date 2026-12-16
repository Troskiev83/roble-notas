"""
client.py — Cliente HTTP/mTLS y Usuario+Contraseña (2FA) para Roble / Raíces (Comunidad de Madrid).

Soporta dos métodos de autenticación sin abrir navegador:
  1) Certificado electrónico (.p12 / .pfx) vía mTLS + SAML contra gestiona2.comunidad.madrid
  2) Usuario y contraseña de Roble/Raíces (cifrado RSA compatible con cifrado.js + 2FA opcional)

No almacena ni transmite credenciales a terceros: todas las conexiones se realizan
directamente en local contra *.madrid.org y *.comunidad.madrid.
"""

from __future__ import annotations

import base64
import getpass
import json
import os
import random
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import warnings
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import html as lxml_html

CONFIG_DIR = Path.home() / ".config" / "roble-notas"
CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_DIR = Path.home() / ".local" / "share" / "roble-notas"
SNAPSHOT_FILE = STATE_DIR / "last_snapshot.json"
DEFAULT_OUTPUT_DIR = Path.home() / "Documents" / "Roble_Notas"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

RAICES_BASE = "https://raices.madrid.org"
RAICES_JSP = f"{RAICES_BASE}/raiz_app/jsp/"

# Parámetros RSA públicos usados por /raiz_app/scripts/consejeria/cifrado.js en el portal Raíces
_RAICES_RSA_E = 3584956249
_RAICES_RSA_N = 356056806984207294102423357623243547284021

FALLBACK_PAGE_CODES = {
    "RegActEva": "1PSM1h2hO44AJFOiDa46-g",
    "RegNotCurAct": "t3kD8dgawPhSZ6GJIVyBsw",
    "RegExpEle": "98eDKt7EV23t9leQ-bQssg",
    "RegObsComAlu": "4cKlCpg0LK3a0EpqLslJRQ",
    "RegCenAlu": "-RsyeQQoPGJ3JYmmDqLwvg",
    "DetActEvaPas": "R8-dQ4XyKSP8BUqerwHQLQ",
}


# ---------------------------------------------------------------------------
# Modelos de datos
# ---------------------------------------------------------------------------

@dataclass
class EvaluableActivity:
    act_id: str
    subject: str
    teacher: str
    category: str
    daily: str
    title: str
    start_date: str
    end_date: str
    created_date: str
    eval_close_date: str
    grade_raw: str
    grade_num: Optional[float] = None
    is_new: bool = False
    previous_grade: Optional[str] = None


@dataclass
class OfficialGrade:
    subject: str
    grade_raw: str
    grade_num: Optional[float] = None
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class HistoryEntry:
    stage: str
    course: str
    academic_year: str
    school: str
    subject: str
    convocatoria: str
    grade_raw: str


@dataclass
class StudentReport:
    name: str
    course: str
    school: str
    x_alumno: str
    x_matricula_num: str
    x_matricula_hash: str = ""
    academic_year: str = ""
    evaluations: list[dict[str, str]] = field(default_factory=list)
    selected_evaluation: dict[str, str] = field(default_factory=dict)
    activities: list[EvaluableActivity] = field(default_factory=list)
    official_grades: list[OfficialGrade] = field(default_factory=list)
    observations: list[dict[str, str]] = field(default_factory=list)
    history: list[HistoryEntry] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Cifrado RSA compatible con cifrado.js de Raíces
# ---------------------------------------------------------------------------

def cifrar_raices(password: str) -> str:
    """Replica exacta de cifrar() en /raiz_app/scripts/consejeria/cifrado.js."""
    if not password:
        raise ValueError("La contraseña no puede estar vacía.")
    cadascii = int("".join(str(ord(ch)) for ch in password))
    return str(pow(cadascii, _RAICES_RSA_E, _RAICES_RSA_N))


# ---------------------------------------------------------------------------
# Utilidades HTML y parsers de Raíces
# ---------------------------------------------------------------------------

def parse_grade_num(raw: str) -> Optional[float]:
    if not raw:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)", raw.strip())
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def decode_raices(response: httpx.Response) -> str:
    ct = (response.headers.get("content-type") or "").lower()
    if "utf-8" in ct:
        return response.content.decode("utf-8", errors="replace")
    return response.content.decode("iso-8859-1", errors="replace")


def parse_html_str(text: str) -> lxml_html.HtmlElement:
    return lxml_html.fromstring(text)


def clean_ws(text: str) -> str:
    return " ".join((text or "").replace("\xa0", " ").split()).strip()


def split_subject_teacher(raw: str) -> tuple[str, str]:
    txt = clean_ws(raw)
    if " - " in txt:
        subj, teacher = txt.rsplit(" - ", 1)
        return subj.strip(), teacher.strip()
    return txt, ""


def expand_html_table(table_el: lxml_html.HtmlElement) -> tuple[list[str], list[list[str]]]:
    trs = table_el.xpath("./tbody/tr | ./thead/tr | ./tr")
    headers: list[str] = []
    grid: list[list[str]] = []
    pending_rowspans: dict[int, tuple[int, str]] = {}

    for tr in trs:
        ths = tr.xpath("./th")
        if ths and not headers:
            headers = [clean_ws(th.text_content()) for th in ths]
            continue
        tds = tr.xpath("./td")
        if not tds:
            continue

        row: list[str] = []
        col = 0
        td_idx = 0
        while td_idx < len(tds) or col in pending_rowspans:
            if col in pending_rowspans:
                rem, val = pending_rowspans[col]
                row.append(val)
                if rem > 1:
                    pending_rowspans[col] = (rem - 1, val)
                else:
                    del pending_rowspans[col]
                col += 1
            elif td_idx < len(tds):
                td = tds[td_idx]
                td_idx += 1
                val = clean_ws(td.text_content())
                rspan = int(td.get("rowspan") or 1)
                cspan = int(td.get("colspan") or 1)
                for _ in range(cspan):
                    row.append(val)
                    if rspan > 1:
                        pending_rowspans[col] = (rspan - 1, val)
                    col += 1
            else:
                break
        if any(cell for cell in row):
            grid.append(row)

    return headers, grid


def find_innermost_data_table(
    doc: lxml_html.HtmlElement, required_header_substrings: tuple[str, ...]
) -> Optional[lxml_html.HtmlElement]:
    for table in doc.xpath("//table[not(.//table) and .//th]"):
        ths = [clean_ws(th.text_content()).lower() for th in table.xpath(".//th")]
        if all(any(req.lower() in h for h in ths) for req in required_header_substrings):
            return table
    return None


def parse_reg_act_eva(html_text: str) -> dict[str, Any]:
    doc = parse_html_str(html_text)
    evals: list[dict[str, str]] = []
    selected_eval: dict[str, str] = {}
    for opt in doc.xpath("//select[@name='X_CONVCENTRO']/option"):
        val = (opt.get("value") or "").strip()
        label = clean_ws(opt.text_content())
        if not val or val == "-1":
            continue
        item = {"id": val, "label": label}
        evals.append(item)
        if opt.get("selected") is not None:
            selected_eval = item

    hidden = {
        inp.get("name"): (inp.get("value") or "")
        for inp in doc.xpath("//input[@type='hidden' and @name]")
    }

    row_meta: dict[int, dict[str, str]] = {}
    for inp in doc.xpath("//input[starts-with(@name, 'OpEmergente')]"):
        m = re.match(r"OpEmergente(\d+)$", inp.get("name", ""))
        if not m:
            continue
        idx = int(m.group(1)) - 1
        qs = parse_qs(inp.get("value") or "", encoding="iso-8859-1", errors="replace")
        row_meta[idx] = {k: v[0] for k, v in qs.items() if v}

    activities: list[EvaluableActivity] = []
    table = find_innermost_data_table(doc, ("materia", "actividad evaluable"))
    if table is not None:
        _, rows = expand_html_table(table)
        for idx, row in enumerate(rows):
            if len(row) < 7:
                continue
            subject, teacher = split_subject_teacher(row[0])
            meta = row_meta.get(idx, {})
            grade_raw = row[6]
            act_id = meta.get("X_ACTEVA") or f"{subject}|{row[1]}|{row[3]}"
            activities.append(
                EvaluableActivity(
                    act_id=act_id,
                    subject=subject,
                    teacher=teacher,
                    category=row[1],
                    daily=row[2],
                    title=row[3],
                    start_date=row[4],
                    end_date=row[5],
                    created_date=meta.get("F_CREACION", ""),
                    eval_close_date=meta.get("F_FECFINCON", ""),
                    grade_raw=grade_raw,
                    grade_num=parse_grade_num(grade_raw),
                )
            )

    return {
        "evaluations": evals,
        "selected_evaluation": selected_eval,
        "x_matricula_hash": hidden.get("X_MATRICULA", ""),
        "c_anno": hidden.get("C_ANNO", ""),
        "activities": activities,
    }


def parse_reg_not_cur_act(html_text: str) -> dict[str, Any]:
    doc = parse_html_str(html_text)
    full_text = clean_ws(doc.text_content())

    academic_year = ""
    m_year = re.search(r"A[ñn]o acad[ée]mico:\s*([0-9]{4}\s*[-/]\s*[0-9]{4})", full_text)
    if m_year:
        academic_year = m_year.group(1).replace(" ", "")

    evals: list[dict[str, str]] = []
    selected_eval: dict[str, str] = {}
    for opt in doc.xpath("//select[@name='X_CONVCENTRO']/option"):
        val = (opt.get("value") or "").strip()
        label = clean_ws(opt.text_content())
        if not val or val == "-1":
            continue
        item = {"id": val, "label": label}
        evals.append(item)
        if opt.get("selected") is not None:
            selected_eval = item

    grades: list[OfficialGrade] = []
    if "NO EXISTEN DATOS" not in full_text.upper():
        table = find_innermost_data_table(doc, ("materia",))
        if table is None:
            candidates = doc.xpath("//table[not(.//table) and .//th]")
            table = candidates[0] if candidates else None
        if table is not None:
            headers, rows = expand_html_table(table)
            h_low = [h.lower() for h in headers]
            subj_idx = next(
                (i for i, h in enumerate(h_low) if any(k in h for k in ("materia", "asignatura", "área", "area"))),
                0,
            )
            grade_idx = next(
                (i for i, h in enumerate(h_low) if "calificaci" in h or "nota" in h),
                min(1, len(headers) - 1),
            )
            for row in rows:
                if len(row) <= max(subj_idx, grade_idx):
                    continue
                subj, g_raw = row[subj_idx], row[grade_idx]
                if not subj and not g_raw:
                    continue
                extra = {
                    headers[i]: row[i]
                    for i in range(min(len(headers), len(row)))
                    if i not in (subj_idx, grade_idx) and row[i]
                }
                grades.append(
                    OfficialGrade(
                        subject=subj,
                        grade_raw=g_raw,
                        grade_num=parse_grade_num(g_raw),
                        extra=extra,
                    )
                )

    return {
        "academic_year": academic_year,
        "evaluations": evals,
        "selected_evaluation": selected_eval,
        "grades": grades,
    }


def parse_reg_exp_ele(html_text: str) -> tuple[list[HistoryEntry], int]:
    doc = parse_html_str(html_text)
    entries: list[HistoryEntry] = []
    table = find_innermost_data_table(doc, ("tipo de expediente", "materias"))
    if table is not None:
        _, rows = expand_html_table(table)
        for row in rows:
            if len(row) < 10:
                continue
            entries.append(
                HistoryEntry(
                    stage=row[0],
                    course=row[1],
                    academic_year=row[2],
                    school=row[4],
                    subject=row[6],
                    convocatoria=row[8],
                    grade_raw=row[9],
                )
            )

    page_nums = [1]
    for a in doc.xpath("//a[contains(@href, 'irAPagina(')]"):
        m = re.search(r"irAPagina\((\d+)\)", a.get("href", ""))
        if m:
            page_nums.append(int(m.group(1)))
    return entries, max(page_nums)


def parse_reg_obs(html_text: str) -> list[dict[str, str]]:
    doc = parse_html_str(html_text)
    if "NO EXISTEN DATOS" in clean_ws(doc.text_content()).upper():
        return []
    table = doc.xpath("//table[not(.//table) and .//th]")
    if not table:
        return []
    headers, rows = expand_html_table(table[0])
    out = []
    for row in rows:
        item = {headers[i]: row[i] for i in range(min(len(headers), len(row))) if row[i]}
        if item:
            out.append(item)
    return out


def parse_student_switcher(html_text: str) -> list[dict[str, str]]:
    doc = parse_html_str(html_text)
    students: list[dict[str, str]] = []
    for div in doc.xpath("//div[contains(@class, 'filaCambioAlumno')]"):
        oc = div.get("onclick") or ""
        m_alu = re.search(r"X_ALUMNO=(\d+)", oc)
        m_mat = re.search(r"X_MATRICULA=(\d+)", oc)
        if not (m_alu and m_mat):
            continue
        spans = [
            clean_ws(s.text_content())
            for s in div.xpath(".//div[contains(@class,'filaCambioAlumno-texto')]//span")
        ]
        students.append(
            {
                "name": spans[0] if len(spans) > 0 else f"Alumno {m_alu.group(1)}",
                "course": spans[1] if len(spans) > 1 else "",
                "school": spans[2] if len(spans) > 2 else "",
                "x_alumno": m_alu.group(1),
                "x_matricula_num": m_mat.group(1),
            }
        )
    return students


# ---------------------------------------------------------------------------
# Configuración local y carga segura de credenciales (1Password / Keychain / local)
# ---------------------------------------------------------------------------

def load_config() -> dict[str, Any]:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    return {}


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(CONFIG_FILE, 0o600)


def _read_macos_keychain(service: str, account: str = "roble-notas") -> Optional[str]:
    if sys.platform != "darwin":
        return None
    proc = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        return proc.stdout.strip()
    return None


def save_macos_keychain(service: str, secret: str, account: str = "roble-notas") -> None:
    if sys.platform != "darwin":
        raise RuntimeError("El Llavero de macOS solo está disponible en macOS.")
    proc = subprocess.run(
        ["security", "add-generic-password", "-U", "-s", service, "-a", account, "-w", secret],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Error guardando secreto en el Llavero de macOS: {proc.stderr.strip()}")


def _op_env(cfg: dict[str, Any]) -> dict[str, str]:
    env = os.environ.copy()
    sa_var = cfg.get("op_service_account_env")
    if sa_var and os.environ.get(sa_var):
        env["OP_SERVICE_ACCOUNT_TOKEN"] = os.environ[sa_var]
    else:
        env.pop("OP_SERVICE_ACCOUNT_TOKEN", None)
    return env


def _run_op(args: list[str], cfg: dict[str, Any], binary: bool = False) -> bytes | str:
    cmd = ["op"]
    account = os.environ.get("ROBLE_OP_ACCOUNT") or cfg.get("op_account")
    if account:
        cmd += ["--account", account]
    cmd += args
    proc = subprocess.run(cmd, env=_op_env(cfg), capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Error ejecutando 1Password CLI (`op {' '.join(args[:2])} ...`): {err}")
    return proc.stdout if binary else proc.stdout.decode("utf-8").strip()


def load_p12_credentials(
    cfg: dict[str, Any],
    p12_path_override: Optional[str] = None,
    p12_pass_override: Optional[str] = None,
) -> tuple[bytes, str]:
    """Carga (p12_bytes, password) en RAM desde fichero local, 1Password o Llavero de macOS."""
    p12_bytes: Optional[bytes] = None
    password: Optional[str] = p12_pass_override or os.environ.get("ROBLE_CERT_PASSWORD")

    local_p12 = p12_path_override or os.environ.get("ROBLE_P12_PATH") or cfg.get("p12_path")
    if local_p12:
        p = Path(local_p12).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"No existe el fichero .p12/.pfx: {p}")
        p12_bytes = p.read_bytes()

    cert_ref = os.environ.get("ROBLE_OP_CERT_REF") or cfg.get("op_cert_ref")
    pass_ref = os.environ.get("ROBLE_OP_PASS_REF") or cfg.get("op_pass_ref")

    if p12_bytes is None and cert_ref:
        raw = _run_op(["read", cert_ref], cfg, binary=True)
        assert isinstance(raw, bytes)
        try:
            stripped = raw.strip()
            if stripped and stripped.isascii() and len(stripped) > 100:
                p12_bytes = base64.b64decode(stripped, validate=True)
            else:
                p12_bytes = raw
        except Exception:
            p12_bytes = raw

    if password is None and pass_ref:
        pw = _run_op(["read", pass_ref], cfg, binary=False)
        assert isinstance(pw, str)
        password = pw

    vault = os.environ.get("ROBLE_OP_VAULT") or cfg.get("op_vault")
    item_name = os.environ.get("ROBLE_OP_ITEM") or cfg.get("op_item")
    if (p12_bytes is None or password is None) and item_name:
        get_args = ["item", "get", item_name, "--format", "json"]
        if vault:
            get_args += ["--vault", vault]
        item_json = json.loads(_run_op(get_args, cfg, binary=False))
        item_vault = item_json.get("vault", {}).get("name") or vault
        item_id = item_json.get("id")

        if p12_bytes is None:
            files = item_json.get("files") or []
            p12_file = next(
                (f for f in files if (f.get("name") or "").lower().endswith((".p12", ".pfx"))),
                files[0] if files else None,
            )
            if p12_file:
                raw = _run_op(["read", f"op://{item_vault}/{item_id}/{p12_file['id']}"], cfg, binary=True)
                assert isinstance(raw, bytes)
                p12_bytes = raw
            else:
                for f in item_json.get("fields") or []:
                    if (f.get("label") or "").lower() in ("p12_base64", "certificado_base64", "p12") and f.get("value"):
                        p12_bytes = base64.b64decode(f["value"].strip())
                        break

        if password is None:
            for f in item_json.get("fields") or []:
                lbl = (f.get("label") or "").lower()
                fid = (f.get("id") or "").lower()
                if f.get("purpose") == "PASSWORD" or fid == "password" or lbl in ("password", "contraseña", "clave", "pin"):
                    if f.get("value") is not None:
                        password = str(f["value"])
                        break

    # Contraseña en Llavero de macOS si se configuró
    if password is None and cfg.get("keychain_cert_service"):
        password = _read_macos_keychain(cfg["keychain_cert_service"])

    # Último recurso interactivo en terminal si hay TTY
    if password is None and p12_bytes is not None and sys.stdin.isatty():
        password = getpass.getpass("Contraseña del certificado .p12 (Enter si no tiene): ")

    if p12_bytes is None:
        raise RuntimeError(
            "No hay método de autenticación configurado.\n"
            "Configura certificado digital o usuario/contraseña:\n"
            "  roble-notas configure --p12 ~/ruta/certificado.p12\n"
            "  roble-notas configure --auth password --username <tu_usuario_roble>\n"
            "  roble-notas configure --op-vault Private --op-item 'Certificado FNMT'"
        )

    return p12_bytes, (password or "")


def load_password_credentials(
    cfg: dict[str, Any],
    user_override: Optional[str] = None,
    pass_override: Optional[str] = None,
) -> tuple[str, str]:
    """Carga (usuario, contraseña) desde flags, env, 1Password, Llavero de macOS o prompt."""
    username = user_override or os.environ.get("ROBLE_USER") or cfg.get("username")
    password = pass_override or os.environ.get("ROBLE_PASSWORD")

    if not username and cfg.get("op_user_ref"):
        username = str(_run_op(["read", cfg["op_user_ref"]], cfg, binary=False))
    if not password and cfg.get("op_pass_ref"):
        password = str(_run_op(["read", cfg["op_pass_ref"]], cfg, binary=False))

    vault = os.environ.get("ROBLE_OP_VAULT") or cfg.get("op_vault")
    item_name = os.environ.get("ROBLE_OP_ITEM") or cfg.get("op_item")
    if (not username or not password) and item_name:
        get_args = ["item", "get", item_name, "--format", "json"]
        if vault:
            get_args += ["--vault", vault]
        item_json = json.loads(_run_op(get_args, cfg, binary=False))
        for f in item_json.get("fields") or []:
            purpose = f.get("purpose")
            fid = (f.get("id") or "").lower()
            lbl = (f.get("label") or "").lower()
            val = f.get("value")
            if not val:
                continue
            if not username and (purpose == "USERNAME" or fid == "username" or lbl in ("username", "usuario")):
                username = str(val)
            if not password and (purpose == "PASSWORD" or fid == "password" or lbl in ("password", "contraseña", "clave")):
                password = str(val)

    if not password and cfg.get("keychain_pass_service"):
        password = _read_macos_keychain(cfg["keychain_pass_service"])

    if not username and sys.stdin.isatty():
        username = input("Usuario de Roble/Raíces: ").strip()
    if not password and sys.stdin.isatty():
        password = getpass.getpass("Contraseña de Roble/Raíces: ")

    if not username or not password:
        raise RuntimeError(
            "Falta usuario o contraseña de Roble/Raíces.\n"
            "Ejecuta `roble-notas configure --auth password --username <usuario>` o define ROBLE_USER y ROBLE_PASSWORD."
        )
    return username, password


def build_mtls_ssl_context(p12_bytes: bytes, password: str) -> tuple[ssl.SSLContext, Path]:
    """Descifra .p12 en memoria y crea SSLContext con ficheros temporales 0600 (borrar en finally)."""
    pw_bytes = password.encode("utf-8") if password else None
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="PKCS#12 bundle could not be parsed as DER")
        private_key, certificate, additional_certs = pkcs12.load_key_and_certificates(p12_bytes, pw_bytes)
    if private_key is None or certificate is None:
        raise ValueError("El fichero .p12 no contiene clave privada y certificado cliente válidos.")

    tmpdir = Path(tempfile.mkdtemp(prefix="roble_mtls_"))
    os.chmod(tmpdir, 0o700)
    cert_file = tmpdir / "client.pem"
    key_file = tmpdir / "client.key"

    try:
        pem_parts = [certificate.public_bytes(serialization.Encoding.PEM)]
        for ca in additional_certs or []:
            pem_parts.append(ca.public_bytes(serialization.Encoding.PEM))
        cert_file.write_bytes(b"".join(pem_parts))
        os.chmod(cert_file, 0o600)

        key_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        key_file.write_bytes(key_pem)
        os.chmod(key_file, 0o600)

        ctx = ssl.create_default_context()
        ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
        return ctx, tmpdir
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


# ---------------------------------------------------------------------------
# Cliente HTTP para Raíces / Roble
# ---------------------------------------------------------------------------

class RobleClient:
    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.nv = f"NV_{random.randint(1000, 9999)}"
        self.page_codes: dict[str, str] = dict(FALLBACK_PAGE_CODES)
        self.client = httpx.Client(
            follow_redirects=True,
            timeout=30.0,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "es-ES,es;q=0.9",
            },
        )

    def close(self) -> None:
        self.client.close()

    def _log(self, msg: str) -> None:
        if self.verbose:
            print(f"[roble] {msg}", file=sys.stderr)

    def _rand_str(self, n: int = 18) -> str:
        return "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=n))

    def _get_public_ip(self) -> str:
        try:
            r = self.client.get("https://www.cloudflare.com/cdn-cgi/trace", timeout=5.0)
            for line in r.text.splitlines():
                if line.startswith("ip="):
                    return line.split("=", 1)[1].strip()
        except Exception:
            pass
        return ""

    def login_with_certificate(self, p12_bytes: bytes, password: str) -> None:
        """Autenticación vía Certificado Digital (SAML + mTLS contra gestiona2.comunidad.madrid)."""
        self._log("1/6 Iniciando acceso unificado en Raíces...")
        r1 = self.client.get(f"{RAICES_BASE}/secretariavirtual/accesoRedirectClave/raices/")
        r1.raise_for_status()
        doc1 = lxml_html.fromstring(r1.content)
        forms = doc1.xpath("//form[@id='autoAccessForm']")
        if not forms:
            raise RuntimeError(f"No se encontró autoAccessForm en {r1.url}")
        form1 = forms[0]
        inputs1 = {
            inp.get("name"): (inp.get("value") or "")
            for inp in form1.xpath(".//input[@name]")
            if inp.get("type") != "submit"
        }
        inputs1["clientIp"] = self._get_public_ip()
        inputs1["userAgent"] = USER_AGENT
        inputs1["autoAccessForm:_idcl"] = "autoAccessForm:linkIDPCD"

        self._log("2/6 Solicitando SAMLRequest para Certificado Digital...")
        r2 = self.client.post(str(r1.url.join(form1.get("action"))), data=inputs1)
        r2.raise_for_status()
        doc2 = lxml_html.fromstring(r2.content)
        rforms = doc2.xpath("//form[@id='redirectForm']")
        if not rforms:
            raise RuntimeError(f"No se recibió redirectForm con SAMLRequest (url={r2.url})")
        form2 = rforms[0]
        sel_cert_url = form2.get("action") or "https://gestiona2.comunidad.madrid/auto_certificado/SelCertificado"
        inputs2 = {inp.get("name"): (inp.get("value") or "") for inp in form2.xpath(".//input[@name]")}

        self._log(f"3/6 Negociando certificado cliente mTLS contra {sel_cert_url}...")
        ssl_ctx, tmpdir = build_mtls_ssl_context(p12_bytes, password)
        try:
            with httpx.Client(
                verify=ssl_ctx,
                follow_redirects=True,
                timeout=30.0,
                headers={"User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9"},
            ) as mtls_client:
                r3 = mtls_client.post(sel_cert_url, data=inputs2)
                r3.raise_for_status()
                doc3 = lxml_html.fromstring(r3.content)
                form3_list = doc3.xpath("//form[@id='redirectForm']")
                if not form3_list:
                    raise RuntimeError(
                        f"El servidor de certificados no devolvió SAMLResponse (url={r3.url}). "
                        "Comprueba que el certificado no esté caducado."
                    )
                form3 = form3_list[0]
                inputs3 = {inp.get("name"): (inp.get("value") or "") for inp in form3.xpath(".//input[@name]")}
                resp_cert_url = form3.get("action") or ""
                if not resp_cert_url or "RespuestaCertificado" not in resp_cert_url:
                    m_act = re.search(
                        r'https://gestiona3\.madrid\.org/auto_login/RespuestaCertificado\.jsf\?idActividad=[^"\']+',
                        r3.text,
                    )
                    if not m_act:
                        raise RuntimeError("No se encontró la URL RespuestaCertificado.jsf en reqAuto.jsf")
                    resp_cert_url = m_act.group(0)
        finally:
            for fp in tmpdir.glob("*"):
                try:
                    fp.write_bytes(b"\x00" * fp.stat().st_size)
                except Exception:
                    pass
            shutil.rmtree(tmpdir, ignore_errors=True)

        self._log("4/6 Entregando SAMLResponse a Raíces y canjeando ticket...")
        r4 = self.client.post(resp_cert_url, data=inputs3)
        r4.raise_for_status()
        token_match = re.search(r"TOKEN=([A-Fa-f0-9]+)", str(r4.url)) or re.search(r"TOKEN=([A-Fa-f0-9]+)", r4.text)
        if not token_match:
            raise RuntimeError(f"No se obtuvo TOKEN tras RespuestaCertificado (url final: {r4.url})")
        token = token_match.group(1)

        self._log("5/6 Validando sesión en Raíces (ComprobarUsuarioExt -> Acceso)...")
        self.client.post(f"{RAICES_JSP}ComprobarSeguridad.jsp")
        r5 = self.client.post(
            f"{RAICES_JSP}ComprobarUsuarioExt.jsp",
            data={
                "N_V_": self.nv,
                "rndval": str(random.randint(100000000, 999999999)),
                "NAV_WEB_NOMBRE": "Netscape",
                "NAV_WEB_VERSION": "5",
                "RESOLUCION": "1024",
                "TOKEN": token,
                "C_INTERFAZ": "SENECA",
            },
        )
        r5.raise_for_status()
        r5_text = decode_raices(r5)
        if "<correcto>SI</correcto>" not in r5_text:
            raise RuntimeError(f"ComprobarUsuarioExt rechazó el acceso: {r5_text.strip()[:300]}")

        self._finish_login_into_profile()

    def login_with_password(
        self,
        username: str,
        password: str,
        otp_provider: Optional[Callable[[str], str]] = None,
    ) -> None:
        """Autenticación vía Usuario + Contraseña de Roble/Raíces (con soporte 2FA automático)."""
        self._log("1/4 Cargando portal Raíces...")
        r0 = self.client.get(f"{RAICES_JSP}ComprobarMantenimiento.jsp")
        r0.raise_for_status()
        mantenimiento_html = decode_raices(r0)
        requires_2fa_flag = bool(re.search(r"doubleFactor\s*=\s*true", mantenimiento_html))

        self.client.post(f"{RAICES_JSP}ComprobarSeguridad.jsp")

        self._log("2/4 Validando usuario y contraseña...")
        r1 = self.client.post(
            f"{RAICES_JSP}ComprobarUsuarioExt.jsp",
            data={
                "N_V_": self.nv,
                "rndval": str(random.randint(100000000, 999999999)),
                "NAV_WEB_NOMBRE": "Netscape",
                "NAV_WEB_VERSION": "5",
                "RESOLUCION": "1024",
                "CLAVECIFRADA": cifrar_raices(password),
                "USUARIO": username,
                "C_INTERFAZ": "SENECA",
            },
        )
        r1.raise_for_status()
        xml1 = decode_raices(r1)
        m_ok = re.search(r"<correcto>(.*?)</correcto>", xml1, re.S)
        m_msg = re.search(r"<mensaje>(.*?)</mensaje>", xml1, re.S)
        m_cad = re.search(r"<cadena>(.*?)</cadena>", xml1, re.S)
        if not m_ok or m_ok.group(1).strip() != "SI":
            err_msg = m_msg.group(1).strip() if m_msg else xml1.strip()[:250]
            raise RuntimeError(f"Acceso denegado por Raíces: {err_msg}")

        cadena = m_cad.group(1).strip() if m_cad else ""
        if requires_2fa_flag and cadena:
            self._log("3/4 Solicitando código de verificación 2FA...")
            r2 = self.client.post(
                f"{RAICES_BASE}/secretariavirtual/2FA/obtenerCodigo",
                data={"datos": cadena},
            )
            r2.raise_for_status()
            xml2 = decode_raices(r2)
            m2_ok = re.search(r"<correcto>(.*?)</correcto>", xml2, re.S)
            m2_id = re.search(r"<mensaje>(.*?)</mensaje>", xml2, re.S)
            m2_txt = re.search(r"<texto>(.*?)</texto>", xml2, re.S)
            if not m2_ok or m2_ok.group(1).strip() != "SI":
                raise RuntimeError(f"No se pudo enviar el código 2FA: {xml2.strip()[:250]}")
            id_mensaje = m2_id.group(1).strip() if m2_id else ""
            prompt_text = clean_ws(m2_txt.group(1)) if m2_txt else "Introduce el código de verificación 2FA recibido:"

            if otp_provider is not None:
                code = otp_provider(prompt_text).strip()
            elif sys.stdin.isatty():
                print(f"\n[2FA Raíces] {prompt_text}", file=sys.stderr)
                code = input("Código 2FA: ").strip()
            else:
                raise RuntimeError(
                    f"Raíces requiere código 2FA ({prompt_text}), pero no hay terminal interactivo. "
                    "Ejecuta en terminal o usa certificado digital (.p12) para acceso sin 2FA."
                )

            r3 = self.client.post(
                f"{RAICES_BASE}/secretariavirtual/2FA/confirmarCodigo",
                data={"codigo": code, "idMensaje": id_mensaje},
            )
            r3.raise_for_status()
            xml3 = decode_raices(r3)
            m3_ok = re.search(r"<correcto>(.*?)</correcto>", xml3, re.S)
            if not m3_ok or m3_ok.group(1).strip() != "SI":
                raise RuntimeError(f"Código 2FA incorrecto o caducado: {xml3.strip()[:250]}")

        self._finish_login_into_profile()

    def _finish_login_into_profile(self) -> None:
        r6 = self.client.post(f"{RAICES_JSP}Acceso.jsp?rndval={random.randint(10000000, 99999999)}")
        r6.raise_for_status()
        acceso_html = decode_raices(r6)
        doc6 = parse_html_str(acceso_html)

        forms = doc6.xpath("//form")
        if not forms:
            raise RuntimeError("No se encontró formulario de selección de perfil en Acceso.jsp")
        form6 = forms[0]
        form6_data = {inp.get("name"): (inp.get("value") or "") for inp in form6.xpath(".//input[@name]")}
        sel_perfil = doc6.xpath("//select[@name='CPERFILES']/option")
        if sel_perfil:
            form6_data["CPERFILES"] = sel_perfil[0].get("value") or form6_data.get("PERTUTLEGAL", "")
        elif form6_data.get("PERTUTLEGAL"):
            form6_data["CPERFILES"] = form6_data["PERTUTLEGAL"]

        m_alu = re.search(r"onclickAlumno\('([^']+)'\)", acceso_html)
        if m_alu:
            form6_data["X_MATRICULA_ACT"] = m_alu.group(1)

        self._log("Abriendo perfil de Tutor/a Legal y cargando códigos de páginas...")
        r7 = self.client.post(
            f"{RAICES_JSP}PuestosOrigenPerfil.jsp?ALEATORIO={self._rand_str()}",
            data=form6_data,
        )
        r7.raise_for_status()
        self._load_page_codes()

    def _load_page_codes(self) -> None:
        r = self.client.get(f"{RAICES_JSP}PaginaCodigos.jsp?ALEATORIO={self._rand_str()}")
        if r.status_code == 200:
            txt = decode_raices(r)
            for name, code in re.findall(r'var\s+c_([A-Za-z0-9_]+)\s*=\s*["\']([^"\']+)["\']', txt):
                self.page_codes[name] = code
        self.client.get(f"{RAICES_JSP}PagMenu.jsp")

    def list_students(self) -> list[dict[str, str]]:
        r = self.client.get(f"{RAICES_JSP}pasen/menuSeleccionAlumno.jsp?ALEATORIO={self._rand_str()}")
        r.raise_for_status()
        return parse_student_switcher(decode_raices(r))

    def switch_student(self, x_alumno: str, x_matricula_num: str) -> None:
        r = self.client.get(
            f"{RAICES_JSP}pasen/cambiaAlumnoYMatricula.jsp",
            params={
                "ALEATORIO": self._rand_str(),
                "X_ALUMNO": x_alumno,
                "X_MATRICULA": x_matricula_num,
            },
        )
        r.raise_for_status()
        self.client.get(f"{RAICES_JSP}CEC.jsp?ALEATORIO={self._rand_str()}")

    def _get_principal(self, page_name: str, extra_params: Optional[dict[str, str]] = None) -> str:
        code = self.page_codes.get(page_name) or FALLBACK_PAGE_CODES[page_name]
        params: dict[str, str] = {
            "rndval": str(random.randint(10000000, 999999999)),
            "COD_PAGINA": code,
            "N_V_": self.nv,
        }
        if extra_params:
            params.update(extra_params)
        else:
            params["DESDE_MENU_"] = "S"
            params["PRIMERA_VISITA_"] = "S"
        r = self.client.get(f"{RAICES_JSP}Principal.jsp", params=params)
        r.raise_for_status()
        return decode_raices(r)

    def fetch_student_report(
        self,
        student: dict[str, str],
        eval_filter: Optional[str] = None,
        include_history: bool = False,
        include_observations: bool = False,
    ) -> StudentReport:
        self._log(f"Consultando datos de {student['name']}...")
        self.switch_student(student["x_alumno"], student["x_matricula_num"])

        act_html = self._get_principal("RegActEva")
        act_data = parse_reg_act_eva(act_html)

        target_eval = act_data["selected_evaluation"]
        if eval_filter:
            matched = self._match_eval(act_data["evaluations"], eval_filter)
            if matched and matched["id"] != target_eval.get("id"):
                act_html = self._get_principal(
                    "RegActEva",
                    extra_params={
                        "X_GRUALUPROMAT": "-2",
                        "X_CONVCENTRO": matched["id"],
                        "CAMPO": "",
                        "ALU_UNI": "N",
                        "X_MATRICULA": act_data["x_matricula_hash"],
                        "C_ANNO": act_data["c_anno"],
                    },
                )
                act_data = parse_reg_act_eva(act_html)
                target_eval = act_data["selected_evaluation"] or matched

        not_html = self._get_principal("RegNotCurAct")
        not_data = parse_reg_not_cur_act(not_html)
        if target_eval and not_data["selected_evaluation"].get("id") != target_eval.get("id"):
            not_html = self._get_principal(
                "RegNotCurAct",
                extra_params={
                    "X_CONVCENTRO": target_eval["id"],
                    "X_MATRICULA": act_data["x_matricula_hash"],
                    "C_ANNO": act_data["c_anno"],
                },
            )
            not_data = parse_reg_not_cur_act(not_html)

        observations: list[dict[str, str]] = []
        if include_observations:
            observations = parse_reg_obs(self._get_principal("RegObsComAlu"))

        history: list[HistoryEntry] = []
        if include_history:
            exp_html = self._get_principal("RegExpEle")
            page1, max_page = parse_reg_exp_ele(exp_html)
            history.extend(page1)
            for pg in range(2, max_page + 1):
                pg_html = self._get_principal(
                    "RegExpEle",
                    extra_params={
                        "PAGINA_": str(pg),
                        "NUM_PAGINA_": str(pg),
                        "X_MATRICULA": act_data["x_matricula_hash"],
                    },
                )
                more, _ = parse_reg_exp_ele(pg_html)
                history.extend(more)

        return StudentReport(
            name=student["name"],
            course=student["course"],
            school=student["school"],
            x_alumno=student["x_alumno"],
            x_matricula_num=student["x_matricula_num"],
            x_matricula_hash=act_data["x_matricula_hash"],
            academic_year=not_data["academic_year"] or act_data["c_anno"],
            evaluations=act_data["evaluations"] or not_data["evaluations"],
            selected_evaluation=target_eval or not_data["selected_evaluation"],
            activities=act_data["activities"],
            official_grades=not_data["grades"],
            observations=observations,
            history=history,
        )

    @staticmethod
    def _match_eval(evals: list[dict[str, str]], query: str) -> Optional[dict[str, str]]:
        q = query.strip().lower()
        for ev in evals:
            if ev["id"] == q or q in ev["label"].lower():
                return ev
        return None


# ---------------------------------------------------------------------------
# Detección de novedades respecto al último snapshot
# ---------------------------------------------------------------------------

def apply_diff_and_save_snapshot(reports: list[StudentReport], save: bool = True) -> list[dict[str, Any]]:
    prev_map: dict[str, dict[str, str]] = {}
    if SNAPSHOT_FILE.exists():
        try:
            prev = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
            for st in prev.get("students", []):
                alu = st.get("x_alumno", "")
                for act in st.get("activities", []):
                    key = f"{alu}:{act.get('act_id')}"
                    prev_map[key] = {"grade_raw": act.get("grade_raw", ""), "title": act.get("title", "")}
        except Exception:
            pass

    changes: list[dict[str, Any]] = []
    has_previous = bool(prev_map)

    for rep in reports:
        for act in rep.activities:
            key = f"{rep.x_alumno}:{act.act_id}"
            if has_previous:
                if key not in prev_map:
                    act.is_new = True
                    changes.append(
                        {
                            "student": rep.name,
                            "type": "new",
                            "subject": act.subject,
                            "title": act.title,
                            "grade": act.grade_raw,
                            "created_date": act.created_date,
                        }
                    )
                elif prev_map[key]["grade_raw"] != act.grade_raw:
                    act.is_new = True
                    act.previous_grade = prev_map[key]["grade_raw"]
                    changes.append(
                        {
                            "student": rep.name,
                            "type": "updated",
                            "subject": act.subject,
                            "title": act.title,
                            "previous_grade": act.previous_grade,
                            "grade": act.grade_raw,
                        }
                    )

    if save:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "students": [asdict(r) for r in reports],
        }
        SNAPSHOT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return changes
