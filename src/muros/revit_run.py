"""Abrir la plantilla de Revit mediante la asociación de archivos de Windows."""

import os
import ctypes
from pathlib import Path


def cli() -> int:
    # Buscar desde el directorio de trabajo y desde la ubicación del módulo.
    roots = (Path.cwd(), *Path.cwd().parents, *Path(__file__).resolve().parents)
    for root in roots:
        template = root / "templates" / "revit" / "plantilla.rvt"
        if (root / "pyproject.toml").is_file() and template.is_file():
            break
    else:
        print("ERROR: No se encontró templates/revit/plantilla.rvt.")
        return 1

    if os.name != "nt":
        print("ERROR: Este comando requiere Windows.")
        return 1

    try:
        os.startfile(str(template.resolve()))

        message = (
            "Abre  Manage/Dynamo desde Revit y carga el archivo:\n\n"
            "src/revit/generador.dyn\n\n"
            "Pulsa Run para generar todos los muros."
        )

        print(message, flush=True)

        ctypes.windll.user32.MessageBoxW(
            None,
            message,
            "Muros - Generador Revit",
            0x00000040 | 0x00010000 | 0x00040000,
        )

    except OSError as exc:
        print(f"ERROR: No se pudo abrir {template}: {exc}")
        return 1

    print(f"Apertura solicitada: {template.resolve()}")
    return 0
