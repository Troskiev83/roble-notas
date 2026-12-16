"""
cli.py — Interfaz de línea de comandos para roble-notas.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shlex
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .client import (
    CONFIG_FILE,
    DEFAULT_OUTPUT_DIR,
    SNAPSHOT_FILE,
    EvaluableActivity,
    HistoryEntry,
    OfficialGrade,
    RobleClient,
    StudentReport,
    apply_diff_and_save_snapshot,
    load_config,
    load_p12_credentials,
    load_password_credentials,
    save_config,
    save_macos_keychain,
)
from .pdf_report import HOUSES, generate_pdf_report, generate_web_bundle


def print_markdown_report(
    reports: list[StudentReport],
    changes: list[dict[str, Any]],
    pdf_path: Optional[Path],
    web_index: Optional[Path],
) -> None:
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    print(f"# Roble / Raíces — Informe de Notas ({now_str})\n")
    if changes:
        print(f"## Novedades desde la última consulta ({len(changes)})")
        for ch in changes:
            if ch["type"] == "new":
                print(
                    f"- **NUEVA** · {ch['student']} · {ch['subject']} — {ch['title']}: "
                    f"**{ch['grade']}** ({ch.get('created_date', '')})"
                )
            else:
                print(
                    f"- **ACTUALIZADA** · {ch['student']} · {ch['subject']} — {ch['title']}: "
                    f"{ch['previous_grade']} -> **{ch['grade']}**"
                )
        print()

    for rep in reports:
        ev_label = rep.selected_evaluation.get("label", "Evaluación actual")
        nums = [a.grade_num for a in rep.activities if a.grade_num is not None]
        avg_str = f"{sum(nums)/len(nums):.2f}".replace(".", ",") if nums else "—"
        print(f"## {rep.name} — {rep.course}")
        print(f"- **Centro:** {rep.school} | **Curso:** {rep.academic_year} | **Evaluación:** {ev_label}")
        print(f"- **Actividades evaluables:** {len(rep.activities)} | **Media actividades:** {avg_str}\n")

        if rep.official_grades:
            print("### Notas oficiales de evaluación")
            print("| Materia | Calificación |")
            print("| :--- | :---: |")
            for g in rep.official_grades:
                print(f"| {g.subject} | **{g.grade_raw}** |")
            print()
        else:
            print("_Notas oficiales de evaluación: todavía no publicadas._\n")

        if rep.activities:
            print("### Actividades evaluables")
            print("| Materia | Actividad | Categoría | Fecha | Nota |")
            print("| :--- | :--- | :--- | :---: | :---: |")
            for a in rep.activities:
                badge = " *(NUEVA)*" if a.is_new else ""
                fecha = a.start_date or a.created_date or "—"
                print(f"| {a.subject} | {a.title}{badge} | {a.category} | {fecha} | **{a.grade_raw}** |")
            print()
        else:
            print("_Sin actividades evaluables registradas en esta evaluación._\n")

        if rep.observations:
            print("### Observaciones")
            for obs in rep.observations:
                print("- " + " · ".join(f"**{k}:** {v}" for k, v in obs.items()))
            print()

        if rep.history:
            print(f"### Trayectoria escolar ({len(rep.history)} registros)")
            print("| Curso | Año | Materia | Convocatoria | Nota |")
            print("| :--- | :---: | :--- | :--- | :---: |")
            for h in rep.history:
                print(f"| {h.course} | {h.academic_year} | {h.subject} | {h.convocatoria} | {h.grade_raw} |")
            print()

    if pdf_path:
        print(f"\nPDF Hogwarts generado en: `{pdf_path}`")
    if web_index:
        print(f"Versión web local generada en: `{web_index}`")


def _open_path(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    elif sys.platform.startswith("linux"):
        subprocess.run(["xdg-open", str(path)], check=False)


def _run_publish_cmd(cmd_template: str, pdf_path: Path, bundle_dir: Path) -> str:
    formatted = cmd_template.replace("{pdf}", shlex.quote(str(pdf_path))).replace(
        "{bundle_dir}", shlex.quote(str(bundle_dir))
    )
    proc = subprocess.run(formatted, shell=True, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(f"Error ejecutando --publish-cmd: {(proc.stderr or proc.stdout).strip()}")
    return (proc.stdout or proc.stderr).strip()


def _render_outputs(
    reports: list[StudentReport],
    changes: list[dict[str, Any]],
    cfg: dict[str, Any],
    pdf_arg: Optional[str],
    no_pdf: bool,
    web_dir_arg: Optional[str],
    no_web: bool,
    publish_cmd: Optional[str],
    open_result: bool,
) -> tuple[Optional[Path], Optional[Path], Optional[str]]:
    pdf_path: Optional[Path] = None
    web_index: Optional[Path] = None
    publish_out: Optional[str] = None
    stamp = datetime.now().strftime("%Y-%m-%d")

    need_pdf = (not no_pdf) or (not no_web) or bool(publish_cmd)
    if need_pdf:
        if pdf_arg:
            pdf_path = Path(pdf_arg).expanduser()
        else:
            DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            pdf_path = DEFAULT_OUTPUT_DIR / f"roble_notas_{stamp}.pdf"
        generate_pdf_report(reports, changes, pdf_path, cfg=cfg)

    bundle_dir: Optional[Path] = None
    if (not no_web or publish_cmd) and pdf_path is not None:
        if web_dir_arg:
            bundle_dir = Path(web_dir_arg).expanduser()
        else:
            bundle_dir = DEFAULT_OUTPUT_DIR / f"web_{stamp}"
        generate_web_bundle(reports, changes, pdf_path, bundle_dir, cfg=cfg)
        web_index = bundle_dir / "index.html"

    eff_pub = publish_cmd or cfg.get("publish_cmd")
    if eff_pub and pdf_path is not None and bundle_dir is not None:
        publish_out = _run_publish_cmd(eff_pub, pdf_path, bundle_dir)

    if open_result and pdf_path is not None:
        _open_path(pdf_path)

    return pdf_path, web_index, publish_out


def cmd_configure(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.auth is not None:
        cfg["auth_method"] = args.auth
    if args.p12 is not None:
        cfg["p12_path"] = str(Path(args.p12).expanduser())
        cfg.setdefault("auth_method", "cert")
    if args.username is not None:
        cfg["username"] = args.username
        if args.auth is None:
            cfg["auth_method"] = "password"
    if args.op_account is not None:
        cfg["op_account"] = args.op_account
    if args.op_vault is not None:
        cfg["op_vault"] = args.op_vault
    if args.op_item is not None:
        cfg["op_item"] = args.op_item
    if args.op_cert_ref is not None:
        cfg["op_cert_ref"] = args.op_cert_ref
    if args.op_user_ref is not None:
        cfg["op_user_ref"] = args.op_user_ref
    if args.op_pass_ref is not None:
        cfg["op_pass_ref"] = args.op_pass_ref
    if args.family_name is not None:
        cfg["family_name"] = args.family_name
    if args.publish_cmd is not None:
        cfg["publish_cmd"] = args.publish_cmd

    if args.house:
        houses = dict(cfg.get("houses") or {})
        for entry in args.house:
            if "=" not in entry:
                raise ValueError(f"Formato inválido para --house '{entry}'. Usa Nombre=casa (ej. Sofia=gryffindor).")
            k, v = entry.split("=", 1)
            v_low = v.strip().lower()
            if v_low not in HOUSES:
                raise ValueError(f"Casa desconocida '{v}'. Opciones: {', '.join(HOUSES.keys())}")
            houses[k.strip()] = v_low
        cfg["houses"] = houses

    if args.save_keychain:
        if sys.platform != "darwin":
            raise RuntimeError("--save-keychain solo está disponible en macOS.")
        method = cfg.get("auth_method", "cert")
        if method == "password":
            secret = getpass.getpass("Contraseña de Roble/Raíces (se guardará en tu Llavero de macOS): ")
            save_macos_keychain("roble-notas-password", secret)
            cfg["keychain_pass_service"] = "roble-notas-password"
        else:
            secret = getpass.getpass("Contraseña del certificado .p12 (se guardará en tu Llavero de macOS): ")
            save_macos_keychain("roble-notas-cert-pass", secret)
            cfg["keychain_cert_service"] = "roble-notas-cert-pass"

    save_config(cfg)
    print(f"Configuración guardada en {CONFIG_FILE} (sin contraseñas en texto plano):")
    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    cfg = load_config()
    auth_method = args.auth or cfg.get("auth_method")
    if not auth_method:
        if args.username or cfg.get("username") or os.environ.get("ROBLE_USER"):
            auth_method = "password"
        else:
            auth_method = "cert"

    client = RobleClient(verbose=args.verbose)
    try:
        if auth_method == "password":
            username, password = load_password_credentials(cfg, args.username, args.password)
            otp_fn = (lambda _msg: args.otp) if args.otp else None
            client.login_with_password(username, password, otp_provider=otp_fn)
        else:
            p12_bytes, cert_pass = load_p12_credentials(cfg, args.p12, args.p12_pass)
            client.login_with_certificate(p12_bytes, cert_pass)

        students = client.list_students()
        if not students:
            raise RuntimeError("No se encontraron alumnos asociados al perfil Tutor/a Legal.")

        if args.hijo:
            q = args.hijo.strip().lower()
            students = [s for s in students if q in s["name"].lower()]
            if not students:
                raise RuntimeError(f"No coincide ningún alumno con el filtro '{args.hijo}'.")

        reports: list[StudentReport] = []
        for st in students:
            rep = client.fetch_student_report(
                st,
                eval_filter=args.eval,
                include_history=args.historico,
                include_observations=args.observaciones,
            )
            reports.append(rep)
    finally:
        client.close()

    changes = apply_diff_and_save_snapshot(reports, save=not args.no_save)
    pdf_path, web_index, publish_out = _render_outputs(
        reports,
        changes,
        cfg,
        pdf_arg=args.pdf,
        no_pdf=args.no_pdf,
        web_dir_arg=args.web_dir,
        no_web=args.no_web,
        publish_cmd=args.publish_cmd,
        open_result=args.open,
    )

    if args.json:
        out = {
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "pdf_path": str(pdf_path) if pdf_path else None,
            "web_index": str(web_index) if web_index else None,
            "publish_output": publish_out,
            "changes": changes,
            "students": [asdict(r) for r in reports],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print_markdown_report(reports, changes, pdf_path, web_index)
        if publish_out:
            print(f"\nPublicación externa:\n{publish_out}")

    return 0


def cmd_render(args: argparse.Namespace) -> int:
    if not SNAPSHOT_FILE.exists():
        raise RuntimeError(f"No existe snapshot previo en {SNAPSHOT_FILE}. Ejecuta primero `roble-notas`.")
    cfg = load_config()
    snap = json.loads(SNAPSHOT_FILE.read_text(encoding="utf-8"))
    reports = [
        StudentReport(
            name=s["name"],
            course=s["course"],
            school=s["school"],
            x_alumno=s["x_alumno"],
            x_matricula_num=s["x_matricula_num"],
            x_matricula_hash=s.get("x_matricula_hash", ""),
            academic_year=s.get("academic_year", ""),
            evaluations=s.get("evaluations", []),
            selected_evaluation=s.get("selected_evaluation", {}),
            activities=[EvaluableActivity(**a) for a in s.get("activities", [])],
            official_grades=[OfficialGrade(**g) for g in s.get("official_grades", [])],
            observations=s.get("observations", []),
            history=[HistoryEntry(**h) for h in s.get("history", [])],
        )
        for s in snap.get("students", [])
    ]
    pdf_path, web_index, publish_out = _render_outputs(
        reports,
        [],
        cfg,
        pdf_arg=args.pdf,
        no_pdf=False,
        web_dir_arg=args.web_dir,
        no_web=args.no_web,
        publish_cmd=args.publish_cmd,
        open_result=args.open,
    )
    print(f"PDF generado en: {pdf_path}")
    if web_index:
        print(f"Web generada en: {web_index}")
    if publish_out:
        print(publish_out)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    """Genera un pergamino de demostración 100% ficticio para probar la instalación."""
    evals = [
        {"id": "1", "label": "1ª Evaluación"},
        {"id": "2", "label": "2ª Evaluación"},
        {"id": "3", "label": "3ª Evaluación"},
    ]
    demo_reports = [
        StudentReport(
            name="García López, Sofía",
            course="3º de Educ. Prima. (LOMLOE)",
            school="CEIP EJEMPLO DE MADRID",
            x_alumno="demo-1",
            x_matricula_num="demo-m1",
            academic_year="2026-2027",
            evaluations=evals,
            selected_evaluation=evals[0],
            activities=[
                EvaluableActivity("d1", "Lengua Castellana y Literatura", "Docente Lengua", "Control", "No", "Control Unidad 1", "", "", "18/10/2026", "22/12/2026", "8,50", 8.50),
                EvaluableActivity("d2", "Matemáticas", "Docente Matemáticas", "Control", "No", "Control Unidad 1", "", "", "25/10/2026", "22/12/2026", "8,00", 8.00),
                EvaluableActivity("d3", "Lengua Castellana y Literatura", "Docente Lengua", "Control", "No", "Control Unidad 2", "", "", "19/11/2026", "22/12/2026", "9,00", 9.00),
                EvaluableActivity("d4", "Matemáticas", "Docente Matemáticas", "Control", "No", "Control Unidad 2", "", "", "02/12/2026", "22/12/2026", "10,00", 10.00),
            ],
        ),
        StudentReport(
            name="García López, Mateo",
            course="5º de Educ. Prima. (LOMLOE)",
            school="CEIP EJEMPLO DE MADRID",
            x_alumno="demo-2",
            x_matricula_num="demo-m2",
            academic_year="2026-2027",
            evaluations=evals,
            selected_evaluation=evals[0],
            activities=[
                EvaluableActivity("d5", "Ciencias de la Naturaleza", "Docente Ciencias", "Examen", "No", "Tema 1", "", "", "02/10/2026", "22/12/2026", "9,25", 9.25),
                EvaluableActivity("d6", "Matemáticas", "Docente Matemáticas", "Prueba", "No", "Unidad 1", "", "", "12/10/2026", "22/12/2026", "9,50", 9.50),
                EvaluableActivity("d7", "Lengua Extranjera (Inglés)", "Docente Inglés", "Exam", "No", "Unit 1", "", "", "21/10/2026", "22/12/2026", "8,75", 8.75),
                EvaluableActivity("d8", "Ciencias Sociales", "Docente Ciencias", "Examen", "No", "Geografía", "", "", "05/11/2026", "22/12/2026", "8,50", 8.50),
                EvaluableActivity("d9", "Lengua Castellana y Literatura", "Docente Lengua", "Prueba", "No", "Tema 2", "", "", "18/11/2026", "22/12/2026", "9,00", 9.00),
                EvaluableActivity("d10", "Lengua Extranjera (Inglés)", "Docente Inglés", "Exam", "No", "Unit 2", "", "", "01/12/2026", "22/12/2026", "10,00", 10.00),
                EvaluableActivity("d11", "Matemáticas", "Docente Matemáticas", "Prueba", "No", "Unidad 2", "", "", "10/12/2026", "22/12/2026", "9,75", 9.75),
            ],
        ),
    ]
    if args.four_houses:
        demo_reports.extend([
            StudentReport(
                name="García López, Elena",
                course="2º de Educ. Prima. (LOMLOE)",
                school="CEIP EJEMPLO DE MADRID",
                x_alumno="demo-3",
                x_matricula_num="demo-m3",
                academic_year="2026-2027",
                evaluations=evals,
                selected_evaluation=evals[0],
                activities=[
                    EvaluableActivity("d12", "Matemáticas", "Docente Primaria", "Control", "No", "Sumas y restas", "", "", "10/11/2026", "22/12/2026", "9,20", 9.20),
                    EvaluableActivity("d13", "Lengua Castellana y Literatura", "Docente Primaria", "Lectura", "No", "Comprensión", "", "", "04/12/2026", "22/12/2026", "8,80", 8.80),
                ],
            ),
            StudentReport(
                name="García López, Leo",
                course="6º de Educ. Prima. (LOMLOE)",
                school="CEIP EJEMPLO DE MADRID",
                x_alumno="demo-4",
                x_matricula_num="demo-m4",
                academic_year="2026-2027",
                evaluations=evals,
                selected_evaluation=evals[0],
                activities=[
                    EvaluableActivity("d14", "Ciencias de la Naturaleza", "Docente Ciencias", "Examen", "No", "Ecosistemas", "", "", "14/11/2026", "22/12/2026", "9,60", 9.60),
                    EvaluableActivity("d15", "Matemáticas", "Docente Matemáticas", "Examen", "No", "Fracciones", "", "", "05/12/2026", "22/12/2026", "9,10", 9.10),
                ],
            ),
        ])

    demo_cfg = {"houses": {"Sofía": "gryffindor", "Mateo": "ravenclaw", "Elena": "hufflepuff", "Leo": "slytherin"}}
    pdf_path = Path(args.pdf).expanduser() if args.pdf else (DEFAULT_OUTPUT_DIR / "roble_notas_demo.pdf")
    web_dir = Path(args.web_dir).expanduser() if args.web_dir else (DEFAULT_OUTPUT_DIR / "web_demo")
    generate_pdf_report(demo_reports, [], pdf_path, cfg=demo_cfg)
    generate_web_bundle(demo_reports, [], pdf_path, web_dir, cfg=demo_cfg)
    print(f"Demo PDF generado en: {pdf_path}")
    print(f"Demo Web generado en: {web_dir / 'index.html'}")
    if args.open:
        _open_path(pdf_path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="roble-notas",
        description="Consulta rápida de notas en Roble/Raíces (Comunidad de Madrid) con Pergamino Hogwarts PDF y Web.",
    )
    sub = p.add_subparsers(dest="subcmd")

    pc = sub.add_parser("configure", help="Configurar método de acceso, Casas de Hogwarts y preferencias")
    pc.add_argument("--auth", choices=["cert", "password"], help="Método de acceso: cert (certificado .p12) o password (usuario+contraseña)")
    pc.add_argument("--p12", help="Ruta local a tu certificado .p12/.pfx")
    pc.add_argument("--username", help="Usuario de Roble/Raíces (para --auth password)")
    pc.add_argument("--save-keychain", action="store_true", help="Guardar la contraseña de forma segura en el Llavero de macOS")
    pc.add_argument("--op-account", help="Cuenta de 1Password (opcional)")
    pc.add_argument("--op-vault", help="Bóveda privada de 1Password (ej. Private o Employee)")
    pc.add_argument("--op-item", help="Nombre del ítem en 1Password")
    pc.add_argument("--op-cert-ref", help="Referencia op:// al archivo .p12")
    pc.add_argument("--op-user-ref", help="Referencia op:// al usuario")
    pc.add_argument("--op-pass-ref", help="Referencia op:// a la contraseña")
    pc.add_argument("--house", action="append", help="Asignar casa a un hijo: Nombre=gryffindor|ravenclaw|hufflepuff|slytherin (repetible)")
    pc.add_argument("--family-name", help="Título familiar personalizado (ej. 'Familia García López')")
    pc.add_argument("--publish-cmd", help="Comando opcional de publicación externa usando {pdf} y {bundle_dir}")

    pd = sub.add_parser("demo", help="Generar boletín Hogwarts de ejemplo (datos ficticios) para probar la instalación")
    pd.add_argument("--pdf", help="Ruta del PDF de demo")
    pd.add_argument("--web-dir", help="Carpeta web de demo")
    pd.add_argument("--four-houses", action="store_true", help="Generar demo con las 4 casas")
    pd.add_argument("--open", action="store_true", help="Abrir el PDF generado")

    pr = sub.add_parser("render", help="Regenerar PDF y Web a partir del último snapshot guardado sin volver a conectar")
    pr.add_argument("--pdf", help="Ruta del PDF de salida")
    pr.add_argument("--web-dir", help="Carpeta web de salida")
    pr.add_argument("--no-web", action="store_true", help="No generar carpeta web")
    pr.add_argument("--publish-cmd", help="Comando opcional de publicación externa")
    pr.add_argument("--open", action="store_true", help="Abrir el PDF generado")

    pf = sub.add_parser("fetch", help="Consultar notas reales en Roble/Raíces (acción por defecto)")
    for target in (p, pf):
        target.add_argument("--auth", choices=["cert", "password"], help="Sobreescribir método de acceso")
        target.add_argument("--hijo", help="Filtrar por nombre de hijo")
        target.add_argument("--eval", help="Evaluación concreta (ej. '1', '2', '3', 'Ordinaria')")
        target.add_argument("--historico", action="store_true", help="Incluir trayectoria escolar de cursos anteriores")
        target.add_argument("--observaciones", action="store_true", help="Incluir observaciones del profesorado")
        target.add_argument("--pdf", help="Ruta del PDF de salida")
        target.add_argument("--no-pdf", action="store_true", help="No generar PDF")
        target.add_argument("--web-dir", help="Carpeta para la versión web responsive")
        target.add_argument("--no-web", action="store_true", help="No generar carpeta web")
        target.add_argument("--publish-cmd", help="Comando opcional de publicación externa usando {pdf} y {bundle_dir}")
        target.add_argument("--open", action="store_true", help="Abrir el PDF al terminar")
        target.add_argument("--json", action="store_true", help="Salida estructurada en JSON")
        target.add_argument("--no-save", action="store_true", help="No actualizar el snapshot local de novedades")
        target.add_argument("--p12", help="Ruta temporal a fichero .p12/.pfx")
        target.add_argument("--p12-pass", help="Contraseña del .p12 (mejor usar env/Keychain/1Password)")
        target.add_argument("--username", help="Usuario de Roble/Raíces")
        target.add_argument("--password", help="Contraseña de Roble/Raíces (mejor usar env/Keychain/1Password)")
        target.add_argument("--otp", help="Código 2FA (si se conoce de antemano)")
        target.add_argument("-v", "--verbose", action="store_true", help="Mostrar progreso paso a paso por stderr")

    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.subcmd == "configure":
            return cmd_configure(args)
        if args.subcmd == "demo":
            return cmd_demo(args)
        if args.subcmd == "render":
            return cmd_render(args)
        return cmd_fetch(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
