"""Datos de Revit: Excel (resultados guardados) + geometría Mathcad.
Sin dependencias externas; ejecutable dentro de Dynamo CPython3.
"""

import importlib.util
import math
from decimal import Decimal, ROUND_CEILING
import posixpath
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

GEOM = ("Hp", "bp", "bh", "bf1", "bf2", "t", "bk", "dk", "B", "bw")
ROLES = (
    ("pantalla_vertical_1", "Pantalla Trasdós - Longitudinal"),
    ("pantalla_vertical_2", "Pantalla Intradós - Longitudinal"),
    ("pantalla_horizontal_2", "Pantalla Trasdós - Transversal"),
    ("pantalla_horizontal_1", "Pantalla Intradós - Transversal"),
    ("dentellon_U", "Dentellón - Longitudinal"),
    ("dentellon_longitudinal_1", "Dentellón Trasdós - Transversal"),
    ("dentellon_longitudinal_2", "Dentellón Intradós - Transversal"),
    ("zapata_transversal_1", "Zapata Superior - Longitudinal"),
    ("zapata_transversal_2", "Zapata Inferior - Longitudinal"),
    ("zapata_longitudinal_1", "Zapata Superior - Transversal"),
    ("zapata_longitudinal_2", "Zapata Inferior - Transversal"),
)
DIAM = {'3/8"', '1/2"', '5/8"', '3/4"'}
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
TOL = 1e-6


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: falta valor numérico guardado en Excel")
    if not math.isfinite(value):
        raise ValueError(f"{label}: valor no finito")
    return float(value)


def sheets(path):
    """Lee celdas y caché de fórmulas OOXML; no recalcula fórmulas."""
    with ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            ss = ET.fromstring(z.read("xl/sharedStrings.xml"))
            strings = [
                "".join(t.text or "" for t in si.iter(f"{{{NS}}}t")) for si in ss
            ]
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels}
        book = ET.fromstring(z.read("xl/workbook.xml"))
        for sh in book.findall(f".//{{{NS}}}sheet"):
            name = sh.get("name")
            if name.casefold() in ("diámetros", "diametros"):
                continue
            if not re.fullmatch(r"M\d+(?:-[A-Z]+)?", name):
                raise ValueError(f"Hoja no reconocida: {name}")
            target = targets[sh.get(f"{{{REL}}}id")]
            path_xml = (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target))
            )
            xml = ET.fromstring(z.read(path_xml))
            vals = {}
            for c in xml.iter(f"{{{NS}}}c"):
                addr, typ = c.get("r"), c.get("t", "n")
                raw = c.findtext(f"{{{NS}}}v")
                if typ == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(f"{{{NS}}}t"))
                elif raw is None or raw == "":
                    value = None
                elif typ == "s":
                    value = strings[int(raw)]
                elif typ in ("str", "e"):
                    value = raw
                elif typ == "b":
                    value = raw == "1"
                else:
                    value = float(raw)
                vals[addr] = value
            yield name, vals


def mathcad_reader(root):
    # Reutiliza exactamente el lector del modelador SAP2000 sin importar el paquete.
    path = root / "src" / "muros" / "model" / "mathcad.py"
    spec = importlib.util.spec_from_file_location("_muros_mathcad_reader", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"No se pudo cargar {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Hoja


def round_baston_extent_cm(value):
    # Eliminar únicamente ruido numérico del resultado guardado de Excel.
    cm = Decimal(str(round(value, 9)))
    return (
        float((cm / Decimal(5)).to_integral_value(rounding=ROUND_CEILING) * Decimal(5))
        / 100
    )


def cargar(root):
    root = Path(root).resolve()
    xlsx = root / "templates" / "distribucion_acero.xlsx"
    folder = root / "output" / "mathcad"
    Hoja = mathcad_reader(root)
    out = {}
    for wall, cells in sheets(xlsx):
        mcdx = folder / (wall + ".mcdx")
        h = Hoja(mcdx.read_bytes())
        g = {k: h.valor(k, "m") for k in GEOM}
        L = g.pop("bw")
        if (
            min(g[k] for k in ("Hp", "bf1", "bf2", "t", "B")) <= 0
            or min(g[k] for k in ("bp", "bh", "bk", "dk")) < 0
            or L <= 0
        ):
            raise ValueError(f"{wall}: geometría inválida")
        if (
            g["bf2"] > g["bf1"] + TOL
            or (g["dk"] == 0) != (g["bk"] == 0)
            or g["bk"] > g["bf1"] + g["bp"] + TOL
        ):
            raise ValueError(f"{wall}: geometría incompatible")
        if not math.isclose(
            g["B"], g["bp"] + g["bf1"] + g["bh"], abs_tol=TOL, rel_tol=0
        ):
            raise ValueError(f"{wall}: B incoherente")

        # Excel es una comprobación de vigencia, nunca la fuente de la geometría.
        for col, key in zip(
            "ABCDEFGHIK", ("Hp", "bp", "bh", "bf1", "bf2", "t", "bk", "dk", "bw", "B")
        ):
            expected = L if key == "bw" else g[key]
            excel = number(cells.get(col + "45"), f"{wall}!{col}45")
            if not math.isclose(excel, expected, abs_tol=TOL, rel_tol=0):
                raise ValueError(
                    f"{wall}!{col}45: {key} Excel={excel}, Mathcad={expected}. Actualice el diseño de acero."
                )
        total = number(cells.get("J45"), f"{wall}!J45")
        if total <= 0:
            raise ValueError(f"{wall}: longitud total inválida")
        steel = {}

        rows = (33, 35, 36, 37, 38, 39, 40, 41, 43, 44, 45)

        for row, (role, label) in zip(rows, ROLES):
            if cells.get(f"R{row}") != label:
                raise ValueError(f"{wall}!R{row}: etiqueta inesperada")
            dia, spacing = cells.get(f"S{row}"), cells.get(f"T{row}")
            if role.startswith("dentellon_") and g["dk"] == 0:
                if dia not in (None, "") or spacing not in (None, "", 0):
                    raise ValueError(
                        f"{wall}: acero de dentellón presente sin dentellón"
                    )
                continue
            if dia not in DIAM:
                raise ValueError(f"{wall}!S{row}: diámetro no admitido {dia!r}")
            spacing = number(spacing, f"{wall}!T{row}")
            if spacing <= 0:
                raise ValueError(f"{wall}!T{row}: separación inválida")
            steel[role] = {
                "diameter": dia,
                "spacing_m": spacing,
                "source": f"{wall}!S{row}:T{row}",
                "label": label,
            }

        # Bastones: leer valores numéricos de diseño; el resumen identifica los conjuntos.
        bastones = []
        for row, element in ((36, "pantalla"), (38, "dentellon"), (40, "zapata")):
            for col, lengthcol, side in (
                ("C", "E", "longitudinal intradós/superior"),
                ("F", "H", "longitudinal trasdós/inferior"),
                ("I", "K", "transversal intradós/superior"),
                ("L", "N", "transversal trasdós/inferior"),
            ):
                value = cells.get(f"{col}{row}")
                if value not in (None, ""):
                    if element == "dentellon" and g["dk"] == 0:
                        raise ValueError(f"{wall}: bastón de dentellón sin host")
                    item = {
                        "element": element,
                        "side": side,
                        "distribution": value,
                        "extent_summary_cm": cells.get(f"{lengthcol}{row}"),
                        "source": f"{wall}!{col}{row}:{lengthcol}{row}",
                    }
                    # Sólo las dos configuraciones autorizadas; no inventar otras formas.
                    if (row, col) in ((36, "F"), (40, "C")):
                        rr = 12 if row == 36 else 28
                        dia = cells.get(f"D{rr}")
                        spacing = number(cells.get(f"G{rr}"), f"{wall}!G{rr}") / 100
                        extent_cm = number(cells.get(f"D{rr + 2}"), f"{wall}!D{rr + 2}")
                        extent = round_baston_extent_cm(extent_cm)
                        if (
                            dia not in DIAM
                            or spacing <= 0
                            or extent_cm <= 0
                            or extent <= 0
                        ):
                            raise ValueError(
                                f"{wall}: datos inválidos de bastón {element}"
                            )
                        if extent > g["Hp" if row == 36 else "bh"]:
                            raise ValueError(
                                f"{wall}: bastón excede elemento {element}"
                            )
                        item.update(
                            diameter=dia,
                            spacing_m=spacing,
                            extent_m=extent,
                            extent_excel_m=extent_cm / 100,
                            input_cells=f"{wall}!D{rr},G{rr},D{rr + 2}",
                            kind="screen" if row == 36 else "footing",
                        )
                    else:
                        raise ValueError(
                            f"{wall}: tipo de bastón aún no implementado: {item}"
                        )
                    bastones.append(item)
        flags = [
            f"{wall}!{a}: {v}"
            for a, v in cells.items()
            if isinstance(v, str)
            and (
                v.strip()
                in (
                    "!!",
                    "PENDIENTE",
                    "#REF!",
                    "#VALUE!",
                    "#DIV/0!",
                    "#N/A",
                    "#NUM!",
                    "#NAME?",
                    "#NULL!",
                )
            )
        ]
        out[wall] = {
            "geometry": g,
            "module_m": L,
            "total_length_m": total,
            "expected_volume_m3": L
            * (
                g["B"] * g["t"]
                + g["Hp"] * (g["bf1"] + g["bf2"]) / 2
                + g["bk"] * g["dk"]
            ),
            "rebar": steel,
            "bastones": bastones,
            "flags": flags,
        }
    actual = {p.stem for p in folder.glob("*.mcdx") if not p.name.startswith("~")}
    if not out or set(out) != actual:
        raise ValueError(
            f"Excel/Mathcad no coinciden: solo Excel={sorted(set(out) - actual)}, solo Mathcad={sorted(actual - set(out))}"
        )
    return out


def locate_project(document_path):
    p = Path(document_path).resolve()
    for root in p.parents:
        if (
            (root / "templates" / "distribucion_acero.xlsx").is_file()
            and (root / "output" / "mathcad").is_dir()
            and (root / "src" / "revit" / "datos.py").is_file()
        ):
            return root
    raise RuntimeError(
        "Abra templates/revit/plantilla.rvt o una copia dentro del proyecto muros."
    )
