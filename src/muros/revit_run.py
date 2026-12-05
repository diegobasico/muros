"""Abrir el maestro Revit por defecto o seleccionar otro RVT compatible."""

import argparse
import ctypes
import hashlib
import json
import os
import tempfile
from pathlib import Path


def project_root() -> Path:
    cwd = Path.cwd()
    for root in (cwd, *cwd.parents, *Path(__file__).resolve().parents):
        if ((root / "pyproject.toml").is_file()
                and (root / "src/revit/generador.dyn").is_file()
                and (root / "src/revit/datos.py").is_file()
                and (root / "templates/distribucion_acero.xlsx").is_file()):
            return root.resolve()
    raise ValueError("No se encontró el proyecto muros con su grafo y datos de diseño.")


def select_template(initial_dir: Path) -> Path | None:
    import tkinter as tk
    from tkinter import filedialog

    window = None
    try:
        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            parent=window,
            title="Seleccionar plantilla Revit",
            initialdir=str(initial_dir),
            filetypes=[("Proyecto Revit", "*.rvt")],
        )
        return Path(selected) if selected else None
    except tk.TclError as exc:
        raise ValueError("No se pudo abrir el selector; indique la ruta RVT como argumento.") from exc
    finally:
        if window is not None:
            window.destroy()


def template_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def registration_path(path: Path) -> Path:
    # Debe coincidir con registration_path de generador.py (Dynamo CPython3).
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    key = hashlib.sha256(template_key(path).encode("utf-8")).hexdigest()
    return local / "muros/revit/templates" / (key + ".json")


def register_template(template: Path, root: Path) -> None:
    """Vincula el RVT elegido al proyecto, incluso si Revit ya estaba abierto."""
    dest = registration_path(template)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent,
                                         suffix=".tmp", delete=False) as f:
            tmp = Path(f.name)
            json.dump({"template": template_key(template), "project_root": str(root.resolve())}, f)
        os.replace(tmp, dest)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def launch(template: Path, root: Path) -> None:
    os.startfile(str(template))
    message = (
        f"Maestro: {template}\n\n"
        "Abre Manage/Dynamo desde Revit y carga el archivo:\n\n"
        f"{root / 'src/revit/generador.dyn'}\n\n"
        "Pulsa Run para generar todos los muros."
    )
    print(message, flush=True)
    ctypes.windll.user32.MessageBoxW(
        None, message, "Muros - Generador Revit",
        0x00000040 | 0x00010000 | 0x00040000,
    )


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rvt", nargs="?", type=Path, help="Ruta de un maestro RVT compatible.")
    parser.add_argument("--template", action="store_true", help="Abrir el selector de maestros RVT.")
    args = parser.parse_args(argv)
    if args.template and args.rvt is not None:
        parser.error("Use --template o una ruta RVT, no ambos.")
    if os.name != "nt":
        print("ERROR: Este comando requiere Windows.")
        return 1
    try:
        root = project_root()
        default = root / "templates/revit/plantilla.rvt"
        if args.template:
            template = select_template(default.parent)
            if template is None:
                print("Selección cancelada.")
                return 0
        else:
            template = args.rvt if args.rvt is not None else default
        template = template.expanduser().resolve()
        if template.suffix.lower() != ".rvt" or not template.is_file():
            raise ValueError(f"El maestro debe ser un archivo RVT existente: {template}")
        register_template(template, root)
        launch(template, root)
    except (OSError, ValueError, ImportError) as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"Apertura solicitada: {template}")
    return 0
