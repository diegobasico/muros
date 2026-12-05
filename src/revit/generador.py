# -*- coding: utf-8 -*-
# Revisión 1.4.10: clasificación gráfica de bastones; conserva composición del maestro.
import clr
import json
import os
import math
import re
import datetime
import traceback
import tempfile
import shutil
import hashlib
import importlib.util
from pathlib import Path

clr.AddReference("RevitAPI")
clr.AddReference("RevitServices")
from Autodesk.Revit import DB
from Autodesk.Revit.DB.Structure import (
    Rebar,
    RebarBarType,
    RebarLayoutRule,
    MultiplanarOption,
    RebarStyle,
    BarTerminationsData,
)
from RevitServices.Persistence import DocumentManager
from System.Collections.Generic import List, ICollection
from System import Array, Object, Type, EventHandler

doc = DocumentManager.Instance.CurrentDBDocument
FT_M = 0.3048
STEP_M = 0.05

SOLADO_IDS = {"talon": 1714265, "puntera": 1714854, "dentellon": 1714493}
SOLADO_TYPE_ID = 1714268
SOLADO_T = 0.10

HOSTS = {"pantalla": 1669006, "zapata": 1669681, "dentellon": 1670996}
# Identificadores nativos extraidos del IFC final; verificar antes de utilizar.
SETS = {
    "pantalla_vertical_1": 1673693,
    "pantalla_vertical_2": 1673695,
    "pantalla_horizontal_1": 1708201,
    "pantalla_horizontal_2": 1681895,
    "zapata_transversal_1": 1684021,
    "zapata_transversal_2": 1687256,
    "dentellon_U": 1689246,
    "zapata_longitudinal_1": 1690399,
    "zapata_longitudinal_2": 1690420,
    "dentellon_longitudinal_1": 1690789,
    "dentellon_longitudinal_2": 1690835,
}


def eid(e):
    return int(e.Id.Value)


def name(e):
    if e is None:
        return None
    try:
        return str(e.get_Name())
    except Exception:
        pass
    try:
        return str(clr.GetClrType(DB.Element).GetProperty("Name").GetValue(e, None))
    except Exception:
        return str(e.Id)


def get(n):
    return doc.GetElement(DB.ElementId(int(n)))


def collect(cls):
    return list(
        DB.FilteredElementCollector(doc).OfClass(cls).WhereElementIsNotElementType()
    )


def val(e, key, method="AsDouble"):
    try:
        p = e.get_Parameter(getattr(DB.BuiltInParameter, key))
        if p is not None and p.HasValue:
            return getattr(p, method)()
    except Exception:
        pass
    return None


def scaled(v, f=FT_M):
    return None if v is None else round(float(v) * f, 8)


def xyz(p):
    return [scaled(p.X), scaled(p.Y), scaled(p.Z)]


def bbox(e):
    b = e.get_BoundingBox(None)
    if b is None:
        return None
    pts = [
        b.Transform.OfPoint(DB.XYZ(x, y, z))
        for x in (b.Min.X, b.Max.X)
        for y in (b.Min.Y, b.Max.Y)
        for z in (b.Min.Z, b.Max.Z)
    ]
    a = [xyz(p) for p in pts]
    return {
        "min_m": [min(x[i] for x in a) for i in range(3)],
        "max_m": [max(x[i] for x in a) for i in range(3)],
    }


def type_info(e):
    t = doc.GetElement(e.GetTypeId())
    return {"id": eid(t), "name": name(t)} if t is not None else None


def parameters(e):
    out = []
    for p in e.Parameters:
        try:
            k = str(p.StorageType)
            raw = None
            if p.HasValue:
                if k == "Double":
                    raw = p.AsDouble()
                elif k == "Integer":
                    raw = p.AsInteger()
                elif k == "String":
                    raw = p.AsString()
                elif k == "ElementId":
                    raw = int(p.AsElementId().Value)
            try:
                display = p.AsValueString()
            except Exception:
                display = None
            out.append(
                {
                    "name": str(p.Definition.Name),
                    "id": int(p.Id.Value),
                    "storage": k,
                    "raw_internal": raw,
                    "display": display,
                    "read_only": bool(p.IsReadOnly),
                }
            )
        except Exception as ex:
            out.append({"error": str(ex)})
    return sorted(out, key=lambda x: (x.get("name", ""), x.get("id", 0)))


def free_form_measure(e):
    bars = []
    for i in range(int(e.NumberOfBarPositions)):
        if not e.DoesBarExistAtPosition(i):
            continue
        curves = list(
            e.GetTransformedCenterlineCurves(
                False, False, False, MultiplanarOption.IncludeAllMultiplanarCurves, i
            )
        )
        require(bool(curves), "Free Form sin curvas en posición {}".format(i))
        points = [xyz(p) for c in curves for p in (c.GetEndPoint(0), c.GetEndPoint(1))]
        require(
            len(curves) == 1 and isinstance(curves[0], DB.Line),
            "Se esperaba barra recta Free Form",
        )
        a, b = points[0], points[1]
        require(
            abs(a[0] - b[0]) < 0.001 and abs(a[2] - b[2]) < 0.001,
            "Barra Free Form no horizontal/longitudinal",
        )
        bars.append(
            {
                "index": i,
                "center_m": [round((a[j] + b[j]) / 2, 8) for j in range(3)],
                "length_m": round(sum(c.Length for c in curves) * FT_M, 8),
            }
        )
    require(
        len(bars) == int(e.Quantity) and len(bars) > 1, "Cantidad Free Form inesperada"
    )
    bars.sort(key=lambda b: b["center_m"][2])
    gaps = [
        math.sqrt(sum((a - b) ** 2 for a, b in zip(p["center_m"], q["center_m"])))
        for p, q in zip(bars, bars[1:])
    ]
    return {
        "bars": bars,
        "max_actual_spacing_m": max(gaps),
        "distribution_length_m": sum(gaps),
        "total_curve_length_m": sum(b["length_m"] for b in bars),
    }


def snapshot(allow_missing_key=False):
    out = {"hosts": {}, "rebar": {}}
    for role, n in HOSTS.items():
        e = get(n)
        if allow_missing_key and role == "dentellon" and e is None:
            continue
        if e is None or not isinstance(e, (DB.Wall, DB.Floor)):
            raise RuntimeError("Host ausente o inesperado: {} ({})".format(role, n))
        rec = {
            "id": n,
            "type": type_info(e),
            "bbox": bbox(e),
            "volume_m3": scaled(val(e, "HOST_VOLUME_COMPUTED"), FT_M**3),
        }
        if isinstance(e, DB.Wall):
            rec["width_m"] = scaled(e.Width)
            rec["cross_section"] = str(e.CrossSection)
            c = e.Location.Curve
            rec["axis_m"] = [xyz(c.GetEndPoint(0)), xyz(c.GetEndPoint(1))]
        out["hosts"][role] = rec
    for role, n in SETS.items():
        e = get(n)
        if allow_missing_key and role.startswith("dentellon_") and e is None:
            continue
        if e is None or not isinstance(e, Rebar):
            raise RuntimeError("Rebar ausente o inesperado: {} ({})".format(role, n))
        expected_host = HOSTS[role.split("_")[0]]
        host = int(e.GetHostId().Value)
        if host != expected_host:
            raise RuntimeError("Host distinto del esperado: {}: {}".format(role, host))
        is_free = bool(e.IsRebarFreeForm())
        ff = free_form_measure(e) if is_free else None
        acc = None if is_free else e.GetShapeDrivenAccessor()
        rec = {
            "id": n,
            "host_id": host,
            "type": type_info(e),
            "bbox": bbox(e),
            "quantity": int(e.Quantity),
            "layout": str(e.LayoutRule),
            "max_spacing_m": scaled(e.MaxSpacing),
            "array_length_m": ff["distribution_length_m"]
            if is_free
            else scaled(acc.ArrayLength),
            "shape_id": None if is_free else int(e.GetShapeId().Value),
            "free_form": is_free,
            "bar_length_m": scaled(val(e, "REBAR_ELEM_LENGTH")),
            "total_length_m": scaled(val(e, "REBAR_ELEM_TOTAL_LENGTH")),
            "volume_m3": scaled(val(e, "REBAR_ELEM_VOLUME"), FT_M**3),
        }
        if is_free:
            rec["free_form_measure"] = ff
            rec["bar_length_m"] = ff["total_curve_length_m"] / len(ff["bars"])
            rec["total_length_m"] = ff["total_curve_length_m"]
        out["rebar"][role] = rec
    return out


TARGETS = {}
PROJECT_ROOT = None
RUN_FOLDER = None
SELECTED_MASTER = None


def template_key(path):
    return os.path.normcase(str(Path(path).resolve()))


def registration_path(path):
    # Mismo protocolo que muros.revit_run; no depende del entorno del proceso Revit.
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    key = hashlib.sha256(template_key(path).encode("utf-8")).hexdigest()
    return local / "muros/revit/templates" / (key + ".json")


def valid_project_root(root):
    return ((root / "pyproject.toml").is_file()
            and (root / "src/revit/datos.py").is_file()
            and (root / "templates/distribucion_acero.xlsx").is_file())


def resolve_project(path):
    registration = registration_path(path)
    if registration.is_file():
        selected = json.loads(registration.read_text(encoding="utf-8"))
        require(selected.get("template") == template_key(path),
                "Registro de plantilla no coincide; vuelva a ejecutar uv run revit")
        root = Path(selected["project_root"]).resolve()
        require(valid_project_root(root),
                "El proyecto registrado ya no existe; vuelva a ejecutar uv run revit")
        return root, template_key(path)
    # Conserva apertura directa de plantilla.rvt y maestros _TEST/_MASTER locales.
    for root in Path(path).resolve().parents:
        if valid_project_root(root):
            return root, None
    raise RuntimeError("Seleccione el RVT desde uv run revit --template o uv run revit <ruta>.")


def load_targets():
    global TARGETS, PROJECT_ROOT, SELECTED_MASTER
    require(doc is not None and bool(doc.PathName), "Abra una plantilla RVT local guardada")
    PROJECT_ROOT, SELECTED_MASTER = resolve_project(str(doc.PathName))
    path = PROJECT_ROOT / "src/revit/datos.py"
    spec = importlib.util.spec_from_file_location("_muros_revit_datos", path)
    require(spec is not None and spec.loader is not None, "No se pudo cargar datos.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    TARGETS = module.cargar(PROJECT_ROOT)


def master_name(path):
    stem = Path(path).stem.upper()
    # La selección explícita permite nombres arbitrarios sin renombrar ni copiar el maestro.
    return (SELECTED_MASTER is not None and template_key(path) == SELECTED_MASTER) or (
        PROJECT_ROOT is not None and (
            Path(path).resolve() == (PROJECT_ROOT / "templates/revit/plantilla.rvt").resolve()
            or (stem.endswith(("_TEST", "_MASTER"))
                and PROJECT_ROOT in Path(path).resolve().parents)
        )
    )


# Geometría de la plantilla IFC actual (M01), independiente de futuras optimizaciones.
MASTER_GEOM = dict(
    Hp=2.20,
    bp=0.40,
    bh=1.50,
    bf1=0.30,
    bf2=0.30,
    t=0.40,
    bk=0.30,
    dk=0.60,
    B=2.20,
    bw=5.00,
)

GRIDS = {"A": 1665109, "B": 1665226, "C": 1665295, "2": 1665389, "1": 1665484}

LEVELS = {"Zapata": 30, "Pantalla": 1668058, "Dentellón": 1668425}

VIEWS = {
    "1673343": "M01 - Isometría",
    "1691355": "M01 - Elevación - Acero Trasdós",
    "1691364": "M01 - Corte Transversal",
    "1691683": "M01 - Zapata - Acero Inferior",
    "1692486": "M01 - Zapata - Acero Superior",
    "1693690": "M01 - Elevación - Acero Intradós",
}

BAR_TYPES = {'3/8"': 1672396, '1/2"': 1672397, '5/8"': 1672398, '3/4"': 1672399}

TOL = 0.001


def require(cond, msg):
    if not cond:
        raise RuntimeError(msg)


def close(a, b, tol=TOL):
    return a is not None and abs(a - b) <= tol


def check(a, b, msg, tol=TOL):
    require(close(a, b, tol), "{}: obtenido {}; esperado {}".format(msg, a, b))


def ft(m):
    return float(m) / FT_M


def grid_coordinate(e, axis):
    pt = e.Curve.GetEndPoint(0)
    return pt.X * FT_M if axis == 0 else pt.Y * FT_M


def move_grid(key, axis, target):
    e = get(GRIDS[key])
    require(isinstance(e, DB.Grid) and not e.Pinned, "Grilla no editable: " + key)
    delta = ft(target - grid_coordinate(e, axis))
    if abs(delta) > 1e-8:
        v = DB.XYZ(delta, 0, 0) if axis == 0 else DB.XYZ(0, delta, 0)
        DB.ElementTransformUtils.MoveElement(doc, e.Id, v)
        doc.Regenerate()
    check(grid_coordinate(e, axis), target, "Grilla " + key)


def set_level(key, target):
    e = get(LEVELS[key])
    require(isinstance(e, DB.Level) and not e.Pinned, "Nivel no editable: " + key)
    if not close(e.Elevation * FT_M, target, 1e-8):
        e.Elevation = ft(target)
        doc.Regenerate()
    check(e.Elevation * FT_M, target, "Nivel " + key)


def tag_targets():
    return {
        str(eid(e)): sorted(int(x.Value) for x in e.GetTaggedLocalElementIds())
        for e in collect(DB.IndependentTag)
    }


def annotation_changes(expected, current):
    """Return only actual differences; annotations never block saving."""
    return {k: {"before": expected.get(k), "after": current.get(k)}
            for k in sorted(set(expected) | set(current))
            if expected.get(k) != current.get(k)}


def warnings():
    return set(
        (
            str(w.GetDescriptionText()),
            tuple(sorted(int(x.Value) for x in w.GetFailingElements())),
        )
        for w in doc.GetWarnings()
    )


def check_baseline(snap):
    # snapshot() ya exige los IDs y hosts de todos los conjuntos originales.
    g = MASTER_GEOM
    y = grid_coordinate(get(GRIDS["1"]), 1)
    L = g["bw"]
    check(grid_coordinate(get(GRIDS["2"]), 1) - y, L, "Longitud grillas maestro")
    planes = side_planes(get(HOSTS["pantalla"]))
    l, r = section_at(planes, y + L / 2, g["t"])
    lt, rt = section_at(planes, y + L / 2, g["t"] + g["Hp"])
    check(r - l, g["bf1"], "Maestro espesor base")
    check(rt - lt, g["bf2"], "Maestro espesor superior")
    check(l, lt, "Maestro trasdós vertical")
    exp = geometric_target(g, L, l, y, True)
    validate_geometry(snap, {k: v for k, v in exp.items() if k != "pantalla"})
    check(
        snap["hosts"]["pantalla"]["volume_m3"],
        exp["pantalla"]["volume"],
        "Maestro volumen pantalla",
        0.002,
    )
    check(
        snap["hosts"]["pantalla"]["bbox"]["max_m"][2],
        g["t"] + g["Hp"],
        "Maestro coronación",
    )
    check(
        grid_coordinate(get(GRIDS["A"]), 0),
        exp["zapata"]["min_m"][0],
        "Maestro grilla A",
    )
    check(
        grid_coordinate(get(GRIDS["C"]), 0),
        exp["zapata"]["max_m"][0],
        "Maestro grilla C",
    )
    for role, got in snap["rebar"].items():
        require(
            got["free_form"] == (role == "pantalla_horizontal_1"),
            "Distribución maestra incompatible: " + role,
        )
        require(
            got["layout"] == str(RebarLayoutRule.MaximumSpacing),
            "Layout maestro incompatible: " + role,
        )
        require(
            got["type"]["id"] in BAR_TYPES.values(),
            "Diámetro maestro no admitido: " + role,
        )
        require(
            got["quantity"] > 0
            and got["bar_length_m"] is not None
            and got["bar_length_m"] > 0
            and got["max_spacing_m"] is not None
            and got["max_spacing_m"] > 0,
            "Armadura maestra inválida: " + role,
        )
        if not got["free_form"]:
            require(
                got["shape_id"] is not None and got["shape_id"] > 0,
                "Forma maestra inválida: " + role,
            )
    for ident, original in VIEWS.items():
        v = get(int(ident))
        require(isinstance(v, DB.View) and not v.IsTemplate,
                "Vista maestra ausente: " + original)
    inventory = sheet_inventory()
    require(bool(inventory), "El maestro no tiene láminas reales")
    placements = [vid for sh in inventory.values() for vid in sh["viewports"].values()]
    for ident in VIEWS:
        require(placements.count(int(ident)) == 1,
                "Vista de modelo debe estar colocada exactamente una vez: " + VIEWS[ident])


def validate_geometry(snap, exp):
    for role, ref in exp.items():
        got = snap["hosts"][role]
        for k in ("min_m", "max_m"):
            for i, (x, y) in enumerate(zip(got["bbox"][k], ref[k])):
                check(x, y, "{} {} eje {}".format(role, k, i))
        check(got["volume_m3"], ref["volume"], role + " volumen", 0.002)


def set_rebar(target, report):
    # La firma de instancia de ChangeTypeId falla en Python.NET/CPython3.
    # Usar exclusivamente la firma estática con ICollection<ElementId>.
    log = report.setdefault("rebar_operations", [])

    def audit(entry, stage):
        entry.setdefault("constraints_trace", {})[stage] = constraint_snapshot(
            [entry["role"]]
        ).get(entry["role"])

    for role, spec in target["rebar"].items():
        e = get(SETS[role])
        tid = BAR_TYPES[spec["diameter"]]
        typ = get(tid)
        entry = {
            "role": role,
            "id": SETS[role],
            "operation": "diameter",
            "before_type_id": int(e.GetTypeId().Value),
            "target_type_id": tid,
            "status": "started",
        }
        log.append(entry)
        require(
            isinstance(typ, RebarBarType) and name(typ) == spec["diameter"],
            "Tipo de barra incompatible: " + role,
        )
        if entry["before_type_id"] != tid:
            # ChangeTypeId valida por sí mismo el tipo de destino. No invocar
            # IsValidType de instancia: CPython3 confunde sus sobrecargas.
            audit(entry, "before")
            ids = List[DB.ElementId]()
            ids.Add(e.Id)
            entry["api_step"] = "ChangeTypeId"
            entry["api_method"] = "static"
            try:
                replacements = DB.Element.ChangeTypeId(doc, ids, typ.Id)
            except TypeError as ex:
                # Resolver la firma exacta mediante reflexión solo si falla el binder.
                # No reintentar excepciones de validación nativas de Revit.
                if "No method matches given arguments" not in str(ex):
                    raise
                entry["api_method"] = "static_reflection"
                entry["binding_error"] = str(ex)
                signature = Array[Type](
                    [
                        clr.GetClrType(DB.Document),
                        clr.GetClrType(ICollection[DB.ElementId]),
                        clr.GetClrType(DB.ElementId),
                    ]
                )
                method = clr.GetClrType(DB.Element).GetMethod("ChangeTypeId", signature)
                require(
                    method is not None and method.IsStatic,
                    "Firma estática de ChangeTypeId no encontrada",
                )
                replacements = method.Invoke(None, Array[Object]([doc, ids, typ.Id]))
            audit(entry, "after_call")
            entry["api_step"] = "verify_identity"
            require(
                replacements is not None and replacements.Count == 0,
                "Cambio sustituyó el elemento: " + role,
            )
            doc.Regenerate()
            e = get(SETS[role])
            require(
                isinstance(e, Rebar) and int(e.GetTypeId().Value) == tid,
                "Diámetro o identidad no conservados: " + role,
            )
            audit(entry, "after_regenerate")
            entry["after_type_id"] = int(e.GetTypeId().Value)
            entry["status"] = "changed"
        else:
            entry["status"] = "unchanged"
    # Usar las longitudes regeneradas después de TODOS los cambios de diámetro.
    for role, spec in target["rebar"].items():
        e = get(SETS[role])
        entry = {
            "role": role,
            "id": SETS[role],
            "operation": "spacing",
            "before_spacing_m": e.MaxSpacing * FT_M,
            "target_spacing_m": spec["spacing_m"],
            "status": "started",
        }
        log.append(entry)
        require(
            e.LayoutRule == RebarLayoutRule.MaximumSpacing, "Layout inesperado: " + role
        )
        if not close(e.MaxSpacing * FT_M, spec["spacing_m"], 1e-8):
            audit(entry, "before")
            if e.IsRebarFreeForm():
                entry["api_step"] = "FreeForm.SetLayoutAsMaximumSpacing"
                e.GetFreeFormAccessor().SetLayoutAsMaximumSpacing(ft(spec["spacing_m"]))
            else:
                acc = e.GetShapeDrivenAccessor()
                # La regla ya es MaximumSpacing: no reconstruir la distribución.
                entry["api_step"] = "Rebar.MaxSpacing"
                entry["array_length_m"] = acc.ArrayLength * FT_M
                e.MaxSpacing = ft(spec["spacing_m"])
            audit(entry, "after_call")
            doc.Regenerate()
            e = get(SETS[role])
            audit(entry, "after_regenerate")
            check(e.MaxSpacing * FT_M, spec["spacing_m"], role + " separación", 1e-5)
            if not e.IsRebarFreeForm():
                check(
                    e.GetShapeDrivenAccessor().ArrayLength * FT_M,
                    entry["array_length_m"],
                    role + " extensión de distribución",
                    0.001,
                )
            entry["after_spacing_m"] = e.MaxSpacing * FT_M
            entry["status"] = "changed"
        else:
            entry["status"] = "unchanged"


def validate_steel(snap, target, exp, baseline):
    total = 0.0
    # Control básico de envolvente; no sustituye revisión de recubrimientos o interferencias.
    lo = [min(x["min_m"][i] for x in exp.values()) for i in range(3)]
    hi = [max(x["max_m"][i] for x in exp.values()) for i in range(3)]
    for role, spec in target["rebar"].items():
        got = snap["rebar"][role]
        require(
            got["type"]["id"] == BAR_TYPES[spec["diameter"]],
            "Diámetro incorrecto: " + role,
        )
        require(
            got["free_form"] == (role == "pantalla_horizontal_1"),
            "Tipo de distribución cambió: " + role,
        )
        if not got["free_form"]:
            require(
                got["shape_id"] == baseline["rebar"][role]["shape_id"],
                "Forma cambió: " + role,
            )
        check(got["max_spacing_m"], spec["spacing_m"], role + " separación", 1e-5)
        require(
            got["quantity"] > 0 and got["bar_length_m"] > 0, "Conjunto vacío: " + role
        )
        e = get(SETS[role])
        n = int(e.NumberOfBarPositions)
        actual = (
            got["free_form_measure"]["max_actual_spacing_m"]
            if got["free_form"]
            else got["array_length_m"] / max(1, n - 1)
        )
        require(
            n > 1 and actual <= spec["spacing_m"] + 1e-5,
            "Distribución excede separación: " + role,
        )
        if got["free_form"]:
            bars = got["free_form_measure"]["bars"]
            g = target["geometry"]
            require(
                bars[0]["center_m"][2] <= g["t"] + spec["spacing_m"]
                and bars[-1]["center_m"][2] >= g["t"] + g["Hp"] - spec["spacing_m"],
                "Free Form no cubre altura útil",
            )
        if role.startswith("pantalla_horizontal_"):
            top = target["geometry"]["t"] + target["geometry"]["Hp"]
            top_cover = top - got["bbox"]["max_m"][2]
            # La plantilla usa 75 mm de recubrimiento superior.
            # Tolerancia diagnóstica: 2 mm. No cambiar restricciones automáticamente.
            require(
                abs(top_cover - COVER) <= 0.002,
                "{}: recubrimiento superior {:.4f} m; esperado {:.4f} m. "
                "Revisar extensión de distribución y restricciones del maestro.".format(
                    role, top_cover, COVER
                ),
            )
        for i in range(3):
            require(
                got["bbox"]["min_m"][i] >= lo[i] - TOL
                and got["bbox"]["max_m"][i] <= hi[i] + TOL,
                "Armadura fuera de envolvente global: " + role,
            )
        dia = {'3/8"': 0.009525, '1/2"': 0.0127, '5/8"': 0.015875, '3/4"': 0.01905}[
            spec["diameter"]
        ]
        length = (
            got["free_form_measure"]["total_curve_length_m"]
            if got["free_form"]
            else got["quantity"] * got["bar_length_m"]
        )
        total += length * math.pi * dia**2 / 4 * 7850
    return round(total, 3)


def replace_wall_token(value, wall):
    # No cambiar códigos como M010 ni numeraciones de láminas sin código de muro.
    return re.sub(r"(?<![A-Za-z0-9])M01(?![A-Za-z0-9])", wall, str(value))


def renamed_sheet_inventory(inventory, wall):
    result = {}
    for sid, original in inventory.items():
        result[sid] = dict(original, number=replace_wall_token(original["number"], wall),
                           name=replace_wall_token(original["name"], wall))
    numbers = [item["number"].casefold() for item in result.values()]
    require(len(numbers) == len(set(numbers)), "Colisión de numeración de láminas")
    return result


def rename_documentation(wall, report):
    for role, ident in HOSTS.items():
        e = get(ident)
        if e is None and role == "dentellon":
            continue
        par = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        require(par is not None and not par.IsReadOnly, "Mark no editable: " + role)
        original = par.AsString()
        require(original and original.startswith("M01 - "), "Mark inesperado: " + role)
        if wall != "M01":
            require(par.Set(wall + original[3:]), "No se cambió Mark")
    report["view_names_expected"] = {
        ident: replace_wall_token(original, wall)
        for ident, original in report["view_names_before"].items()
    }
    for ident, expected in report["view_names_expected"].items():
        e = get(int(ident))
        if name(e) != expected:
            e.Name = expected
    expected = renamed_sheet_inventory(report["sheets_before"], wall)
    report["sheets_expected"] = expected
    for sid, item in expected.items():
        sh = get(int(sid))
        if sh.SheetNumber != item["number"]:
            sh.SheetNumber = item["number"]
        if name(sh) != item["name"]:
            sh.Name = item["name"]



# Vistas de documentación del maestro: no crear ni sustituir vistas o cotas.
VIEW_SCREEN = (1691355, 1693690)
VIEW_FOOTING = (1691683, 1692486)
VIEW_TRANSVERSE = 1691364
VIEW_FOOTING_TOP = 1692486
# Todos los márgenes de documentación se expresan en metros del modelo.
CROP_HORIZONTAL_MARGIN_M = 0.20
CROP_VERTICAL_MARGIN_M = 0.05
CROP_ELEVATION_BOTTOM_MARGIN_M = 0.02


def documentation_targets(exp):
    """Envolventes en coordenadas globales (m); márgenes en el plano de vista."""
    screen, slab = exp["pantalla"], exp["zapata"]
    # Las elevaciones incluyen el concreto y acero visibles hasta el fondo del dentellón.
    screen_lo = list(screen["min_m"])
    screen_lo[2] = min(screen_lo[2], slab["min_m"][2],
                       exp.get("dentellon", slab)["min_m"][2])
    out = {i: (screen_lo, screen["max_m"]) for i in VIEW_SCREEN}
    out.update({i: (slab["min_m"], slab["max_m"]) for i in VIEW_FOOTING})
    lo = list(slab["min_m"])
    hi = list(slab["max_m"])
    lo[2] = min(lo[2], exp.get("dentellon", slab)["min_m"][2],
                *(r["min_m"][2] for r in exp.get("solados", {}).values()))
    hi[2] = screen["max_m"][2]
    out[VIEW_TRANSVERSE] = (lo, hi)
    return out


def crop_bounds(view):
    b = view.CropBox
    require(b is not None, "Vista sin CropBox")
    return {
        "min_m": xyz(b.Min),
        "max_m": xyz(b.Max),
        "active": bool(view.CropBoxActive),
    }


def crop_expected(view, lo, hi):
    b = view.CropBox
    require(b is not None, "Vista sin CropBox")
    inv = b.Transform.Inverse
    pts = [
        inv.OfPoint(DB.XYZ(ft(x), ft(y), ft(z)))
        for x in (lo[0], hi[0])
        for y in (lo[1], hi[1])
        for z in (lo[2], hi[2])
    ]
    # X,Y locales son los ejes de la lámina. No variar profundidad ni far clip.
    # En las dos elevaciones el solado está oculto por filtro de tipo.
    bottom_margin = (CROP_ELEVATION_BOTTOM_MARGIN_M if eid(view) in VIEW_SCREEN
                     else CROP_VERTICAL_MARGIN_M)
    return (
        [
            min(p.X for p in pts) - ft(CROP_HORIZONTAL_MARGIN_M),
            min(p.Y for p in pts) - ft(bottom_margin),
            b.Min.Z,
        ],
        [
            max(p.X for p in pts) + ft(CROP_HORIZONTAL_MARGIN_M),
            max(p.Y for p in pts) + ft(CROP_VERTICAL_MARGIN_M),
            b.Max.Z,
        ],
    )


def set_documentation_crop(view, lo, hi, record):
    mgr = view.GetCropRegionShapeManager()
    require(
        not mgr.ShapeSet and mgr.NumberOfSplitRegions <= 1,
        "Crop no rectangular o dividido: conservar y revisar manualmente",
    )
    record["before"] = crop_bounds(view)
    record["target_world_m"] = {"min_m": list(lo), "max_m": list(hi)}
    a, b = crop_expected(view, lo, hi)
    record["expected"] = {
        "min_m": [scaled(v) for v in a],
        "max_m": [scaled(v) for v in b],
        "active": True,
    }
    box = view.CropBox
    box.Min = DB.XYZ(*a)
    box.Max = DB.XYZ(*b)
    view.CropBoxActive = True
    view.CropBox = box
    doc.Regenerate()
    record["after"] = crop_bounds(view)
    verify_documentation_record(view, record)


def section_box_bounds(view):
    box = view.GetSectionBox()
    require(box is not None, "Vista 3D sin SectionBox")
    pts = [
        box.Transform.OfPoint(DB.XYZ(x, y, z))
        for x in (box.Min.X, box.Max.X)
        for y in (box.Min.Y, box.Max.Y)
        for z in (box.Min.Z, box.Max.Z)
    ]
    coords = [xyz(p) for p in pts]
    return {
        "min_m": [min(c[i] for c in coords) for i in range(3)],
        "max_m": [max(c[i] for c in coords) for i in range(3)],
        "active": bool(view.IsSectionBoxActive),
        "crop_active": bool(view.CropBoxActive),
    }


def section_box_expected(view, lo, hi):
    # Caja alineada con los ejes globales del modelo, independiente de la
    # orientación de la caja anterior. No modificar la cámara.
    margins = (
        CROP_HORIZONTAL_MARGIN_M,
        CROP_HORIZONTAL_MARGIN_M,
        CROP_VERTICAL_MARGIN_M,
    )
    return (
        [ft(v - m) for v, m in zip(lo, margins)],
        [ft(v + m) for v, m in zip(hi, margins)],
    )


def isometric_target(exp):
    slab = exp["zapata"]
    screen = exp["pantalla"]
    key = exp.get("dentellon", slab)
    lo = [slab["min_m"][0], slab["min_m"][1], min(slab["min_m"][2], key["min_m"][2])]
    hi = [slab["max_m"][0], slab["max_m"][1], screen["max_m"][2]]
    lo[2] = min([lo[2]] + [r["min_m"][2] for r in exp.get("solados", {}).values()])
    return lo, hi


def set_isometric_section_box(view, exp, record):
    require(
        isinstance(view, DB.View3D) and not view.IsTemplate,
        "Vista isométrica no editable",
    )
    record["before"] = section_box_bounds(view)
    lo, hi = isometric_target(exp)
    record["target_world_m"] = {"min_m": list(lo), "max_m": list(hi)}
    a, b = section_box_expected(view, lo, hi)
    record["expected"] = {
        "min_m": [scaled(v) for v in a],
        "max_m": [scaled(v) for v in b],
        "active": True,
    }
    box = DB.BoundingBoxXYZ()
    box.Transform = DB.Transform.Identity
    box.Min = DB.XYZ(*a)
    box.Max = DB.XYZ(*b)
    view.IsSectionBoxActive = True
    view.SetSectionBox(box)
    # Un crop 2D heredado también puede cortar la geometría de una vista 3D.
    if view.CropBoxActive:
        view.CropBoxActive = False
    doc.Regenerate()
    record["after"] = section_box_bounds(view)
    verify_documentation_record(view, record)


def range_planes():
    return {
        "top": DB.PlanViewPlane.TopClipPlane,
        "cut": DB.PlanViewPlane.CutPlane,
        "bottom": DB.PlanViewPlane.BottomClipPlane,
        "depth": DB.PlanViewPlane.ViewDepthPlane,
    }


def range_snapshot(view):
    vr = view.GetViewRange()
    result = {}
    for key, plane in range_planes().items():
        ident = vr.GetLevelId(plane)
        level = doc.GetElement(ident)
        result[key] = {
            "level_id": int(ident.Value),
            "offset_m": scaled(vr.GetOffset(plane)),
            "elevation_m": scaled(level.ProjectElevation + vr.GetOffset(plane))
            if isinstance(level, DB.Level)
            else None,
        }
    return result


def set_footing_view_range(view, t, record):
    require(isinstance(view, DB.ViewPlan), "Vista superior de zapata no es ViewPlan")
    level = get(LEVELS["Zapata"])
    require(isinstance(level, DB.Level), "Nivel Zapata no encontrado")
    record["before"] = range_snapshot(view)
    vr = view.GetViewRange()
    offsets = {"top": t + 0.10, "cut": t - 0.05, "bottom": t - 0.10, "depth": t - 0.10}
    record["expected"] = {
        key: scaled(level.ProjectElevation + ft(v)) for key, v in offsets.items()
    }
    for key, plane in range_planes().items():
        vr.SetLevelId(plane, level.Id)
        vr.SetOffset(plane, ft(offsets[key]))
    view.SetViewRange(vr)
    doc.Regenerate()
    record["after"] = range_snapshot(view)
    verify_documentation_record(view, record)


# Distancias en la lámina (metros de papel, no metros del modelo).
SHEET_TOL_M = 0.001


def real_sheets():
    return sorted((s for s in collect(DB.ViewSheet) if not s.IsPlaceholder), key=eid)


def placed_viewports(sheet):
    # Key by viewport ID, not ViewId: legends may be repeated on several sheets.
    return {eid(v): v for v in (doc.GetElement(i) for i in sheet.GetAllViewports())
            if v is not None}


def sheet_inventory():
    result = {}
    schedules = collect(DB.ScheduleSheetInstance)
    for sh in real_sheets():
        titleblocks = list(DB.FilteredElementCollector(doc, sh.Id)
                          .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
                          .WhereElementIsNotElementType())
        result[str(eid(sh))] = {
            "number": str(sh.SheetNumber), "name": name(sh),
            "viewports": {str(i): int(v.ViewId.Value) for i, v in placed_viewports(sh).items()},
            "schedules": {str(eid(e)): {"schedule_id": int(e.ScheduleId.Value),
                                         "point_m": xyz(e.Point)}
                          for e in schedules if int(e.OwnerViewId.Value) == eid(sh)},
            "titleblocks": {str(eid(e)): {"type_id": int(e.GetTypeId().Value),
                                           "point_m": xyz(e.Location.Point)
                                           if isinstance(e.Location, DB.LocationPoint) else None}
                            for e in titleblocks},
        }
    return result


def outline_m(o):
    return {"min_m": xyz(o.MinimumPoint), "max_m": xyz(o.MaximumPoint)}


def viewport_snapshot(vp):
    result = {
        "viewport_id": eid(vp),
        "view_id": int(vp.ViewId.Value),
        "center_m": xyz(vp.GetBoxCenter()),
        "box": outline_m(vp.GetBoxOutline()),
        "rotation": str(vp.Rotation),
        "scale": int(get(int(vp.ViewId.Value)).Scale),
        "type_id": int(vp.GetTypeId().Value),
        "pinned": bool(vp.Pinned),
        "detail_number": val(vp, "VIEWPORT_DETAIL_NUMBER", "AsString"),
    }
    try:
        o = outline_m(vp.GetLabelOutline())
        if all(o["max_m"][i] >= o["min_m"][i] for i in (0, 1)) and any(
            o["max_m"][i] - o["min_m"][i] > 1e-6 for i in (0, 1)
        ):
            result["label"] = o
            result["label_offset_m"] = xyz(vp.LabelOffset)
            result["label_line_length_m"] = scaled(vp.LabelLineLength)
    except Exception as ex:
        result["label_read_error"] = str(ex)
    return result


def viewport_baseline():
    result = {}
    for sh in real_sheets():
        for i, vp in placed_viewports(sh).items():
            result[str(i)] = dict(viewport_snapshot(vp), sheet_id=eid(sh))
    return result


def viewport_label_targets(viewports):
    """Igualar la separación vertical del título a la planta superior de zapata.

    Coordenadas de papel, no de modelo. Conservar X, longitud de línea y
    centros del maestro. No modificar leyendas ni otras vistas auxiliares.
    """
    reference = next((r for r in viewports.values()
                      if r["view_id"] == VIEW_FOOTING_TOP and "label_offset_m" in r), None)
    if reference is None:
        reference = next((r for r in viewports.values()
                          if r["view_id"] in VIEW_FOOTING and "label_offset_m" in r), None)
    result = {}
    model_views = documentation_targets_ids() | {VIEW_ISOMETRIC}
    if reference is not None:
        for key, state in viewports.items():
            if state["view_id"] in model_views and "label_offset_m" in state:
                offset = list(state["label_offset_m"])
                offset[1] = reference["label_offset_m"][1]
                result[key] = offset
    return result


def verify_viewport(view, record):
    baseline = record["master"]
    vp = placed_viewports(get(baseline["sheet_id"])).get(baseline["viewport_id"])
    require(vp is not None and int(vp.ViewId.Value) == eid(view),
            "Viewport original ausente o movido a otra lámina")
    actual = viewport_snapshot(vp)
    for field in ("rotation", "scale", "type_id", "pinned", "detail_number"):
        require(actual[field] == baseline[field], "Cambió propiedad manual de viewport: " + field)
    for i in (0, 1):
        check(actual["center_m"][i], baseline["center_m"][i],
              "Centro de viewport en lámina", SHEET_TOL_M)
    # LabelOffset se mide desde la esquina inferior izquierda del viewport.
    # Conservar X y longitud; Y toma la referencia de zapata para vistas de modelo.
    for field in ("label_offset_m", "label_line_length_m"):
        require((field in actual) == (field in baseline), "Cambió visibilidad del título")
        if field in baseline:
            a, b = actual[field], (record.get("expected_label_offset_m", baseline[field])
                                    if field == "label_offset_m" else baseline[field])
            if isinstance(b, list):
                for x, y in zip(a, b):
                    check(x, y, field, SHEET_TOL_M)
            else:
                check(a, b, field, SHEET_TOL_M)
    if (eid(view) in documentation_targets_ids() and view.CropBoxActive
            and vp.Rotation == getattr(DB.ViewportRotation, "None")):
        crop = crop_bounds(view)
        model_paper = [(crop["max_m"][i] - crop["min_m"][i]) / float(view.Scale)
                       for i in (0, 1)]
        box_size = [actual["box"]["max_m"][i] - actual["box"]["min_m"][i]
                    for i in (0, 1)]
        actual["crop_paper_size_m"] = model_paper
        actual["box_size_m"] = box_size
        if any(box_size[i] + 0.002 < model_paper[i] for i in (0, 1)):
            actual["size_issue"] = "Viewport menor que el crop esperado a la escala de la vista"
    return actual


def documentation_targets_ids():
    return set(VIEW_SCREEN) | set(VIEW_FOOTING) | {VIEW_TRANSVERSE}


def set_documentation_viewport(view, record, baseline, label_target=None):
    vp = placed_viewports(get(baseline["sheet_id"])).get(baseline["viewport_id"])
    require(vp is not None and int(vp.ViewId.Value) == eid(view), "Viewport original ausente")
    record["before"] = viewport_snapshot(vp)
    record["master"] = baseline
    record["sheet_id"] = baseline["sheet_id"]
    record["viewport_id"] = baseline["viewport_id"]
    record["expected_center_m"] = baseline["center_m"]
    center = baseline["center_m"]
    current = record["before"]
    move = any(abs(current["center_m"][i] - center[i]) > SHEET_TOL_M / 2 for i in (0, 1))
    offset = label_target if label_target is not None else baseline.get("label_offset_m")
    if offset is not None:
        record["expected_label_offset_m"] = offset
    line = baseline.get("label_line_length_m")
    offset_change = offset is not None and current.get("label_offset_m") != offset
    line_change = line is not None and current.get("label_line_length_m") != line
    if move or offset_change or line_change:
        pinned = bool(vp.Pinned)
        if pinned:
            vp.Pinned = False
        try:
            if move:
                vp.SetBoxCenter(DB.XYZ(*(ft(x) for x in center)))
            if offset_change:
                vp.LabelOffset = DB.XYZ(*(ft(x) for x in offset))
            if line_change:
                vp.LabelLineLength = ft(line)
        finally:
            if pinned:
                vp.Pinned = True
        doc.Regenerate()
    record["after"] = verify_viewport(view, record)


def sheet_overlaps(states):
    # Detectar intersecciones reales de cajas y títulos en papel.
    regions = [
        (i, k, r[k]) for i, r in states.items() for k in ("box", "label") if k in r
    ]
    issues = []
    for j, (i, k, a) in enumerate(regions):
        for q, l, b in regions[j + 1 :]:
            if i == q:  # título propio puede superponerse intencionalmente
                continue
            overlap = [
                min(a["max_m"][d], b["max_m"][d]) - max(a["min_m"][d], b["min_m"][d])
                for d in (0, 1)
            ]
            if min(overlap) > SHEET_TOL_M:
                issues.append(
                    {
                        "a": i + ":" + k,
                        "b": q + ":" + l,
                        "overlap_mm": [round(v * 1000, 2) for v in overlap],
                    }
                )
    return issues


def verify_documentation_record(view, record):
    if record["kind"] == "viewport":
        return verify_viewport(view, record)
    if record["kind"] == "crop":
        actual = crop_bounds(view)
        expected = record["expected"]
        require(actual["active"], "Crop no activo")
        # Verificar nuevamente la proyección global con el transform actual.
        world = record["target_world_m"]
        a, b = crop_expected(view, world["min_m"], world["max_m"])
        projected = {"min_m": [scaled(v) for v in a], "max_m": [scaled(v) for v in b]}
        for key in ("min_m", "max_m"):
            for i in (0, 1):
                check(actual[key][i], projected[key][i], "Crop global " + key, 0.002)
        for key in ("min_m", "max_m"):
            for i in (0, 1):
                check(actual[key][i], expected[key][i], "Crop " + key, 0.002)
        return actual
    if record["kind"] == "section_box":
        actual = section_box_bounds(view)
        expected = record["expected"]
        require(actual["active"], "SectionBox no activo")
        require(not actual["crop_active"], "Crop 2D todavía activo en isometría")
        world = record["target_world_m"]
        a, b = section_box_expected(view, world["min_m"], world["max_m"])
        projected = {"min_m": [scaled(v) for v in a], "max_m": [scaled(v) for v in b]}
        for key in ("min_m", "max_m"):
            for i in range(3):
                check(
                    actual[key][i], projected[key][i], "SectionBox global " + key, 0.002
                )
        for key in ("min_m", "max_m"):
            for i in range(3):
                check(actual[key][i], expected[key][i], "SectionBox " + key, 0.002)
        return actual
    actual = range_snapshot(view)
    for key, expected in record["expected"].items():
        require(actual[key]["elevation_m"] is not None, "Plano de vista sin nivel real")
        check(actual[key]["elevation_m"], expected, "View range " + key, 0.002)
    return actual


def update_documentation(exp, g, report):
    """Ajustes opcionales, aislados por SubTransaction. No bloquean el acero."""
    records = report["view_adjustments"] = []
    issues = report["view_adjustment_issues"] = []
    jobs = [
        (
            VIEW_ISOMETRIC,
            "section_box",
            lambda v, r: set_isometric_section_box(v, exp, r),
        ),
        (VIEW_FOOTING_TOP, "range", lambda v, r: set_footing_view_range(v, g["t"], r)),
    ]
    for i, (lo, hi) in documentation_targets(exp).items():
        jobs.append(
            (i, "crop", lambda v, r, lo=lo, hi=hi: set_documentation_crop(v, lo, hi, r))
        )
    # Restaurar posiciones después de regenerar recortes/rango/SectionBox.
    # Incluir isometría, leyendas y cualquier viewport adicional del maestro.
    label_targets = report["viewport_label_targets"] = viewport_label_targets(report["viewports_before"])
    for key, baseline in report["viewports_before"].items():
        jobs.append((baseline["view_id"], "viewport",
                     lambda v, r, b=baseline, target=label_targets.get(key):
                         set_documentation_viewport(v, r, b, target)))

    for i, kind, action in jobs:
        v = get(i)
        record = {"view_id": i, "name": name(v), "kind": kind}
        records.append(record)
        sub = DB.SubTransaction(doc)
        try:
            require(
                sub.Start() == DB.TransactionStatus.Started,
                "No se inició ajuste de vista",
            )
            require(isinstance(v, DB.View), "Vista no disponible")
            action(v, record)
            require(
                sub.Commit() == DB.TransactionStatus.Committed,
                "No se confirmó ajuste de vista",
            )
            record["status"] = "updated"
        except Exception as ex:
            if sub.GetStatus() == DB.TransactionStatus.Started:
                require(
                    sub.RollBack() == DB.TransactionStatus.RolledBack,
                    "No se revirtió ajuste de vista",
                )
            record["status"] = "review"
            record["error"] = str(ex)
            issues.append({"view_id": i, "kind": kind, "error": str(ex)})


# La composición de papel es exclusiva del maestro; nunca crear ni dividir láminas.
VIEW_ISOMETRIC = 1673343


def envelope(state):
    regions = [state[k] for k in ("box", "label") if k in state]
    return tuple(min(r["min_m"][i] for r in regions) for i in (0, 1)) + tuple(
        max(r["max_m"][i] for r in regions) for i in (0, 1))


def outside(rect, bounds, tol=SHEET_TOL_M):
    return (rect[0] < bounds[0] - tol or rect[1] < bounds[1] - tol
            or rect[2] > bounds[2] + tol or rect[3] > bounds[3] + tol)


def verify_sheet_layout(report):
    actual = sheet_inventory()
    expected = report["sheets_expected"]
    # No aceptar pérdidas, duplicados, cambios de cajetín, schedules o de hoja.
    require(actual == expected, "Cambió inventario de láminas, viewports, cajetines o tablas")
    for ident, expected_name in report["view_names_expected"].items():
        require(name(get(int(ident))) == expected_name, "Cambió nombre de vista: " + ident)
    before = report["viewports_before"]
    after = viewport_baseline()
    require(set(before) == set(after), "Cambió inventario de viewports")
    layout = report["sheet_layout"] = {
        "mode": "template", "sheet_ids": sorted(map(int, actual)),
        "sheet_count": len(actual), "sheets": {}, "overflow": [],
        "scales_before": {i: x["scale"] for i, x in before.items()},
        "scales_after": {i: x["scale"] for i, x in after.items()},
        "numbering_without_wall_token": [x["number"] for x in report["sheets_before"].values()
                                          if replace_wall_token(x["number"], "M99") == x["number"]],
    }
    overlaps = []
    for sid, info in actual.items():
        sh = get(int(sid))
        st = {i: after[i] for i in info["viewports"]}
        outline = sh.Outline
        frame = (scaled(outline.Min.U), scaled(outline.Min.V),
                 scaled(outline.Max.U), scaled(outline.Max.V))
        frame_valid = frame[2] > frame[0] and frame[3] > frame[1]
        if not frame_valid:
            report["view_adjustment_issues"].append({"kind": "sheet_outline", "sheet_id": int(sid), "error": "Outline no medible"})
        layout["sheets"][sid] = dict(info, viewports=st, sheet_outline_m=frame)
        overlaps.extend(dict(issue, sheet_id=int(sid)) for issue in sheet_overlaps(st))
        for i, r in st.items():
            if frame_valid and outside(envelope(r), frame):
                layout["overflow"].append({"sheet_id": int(sid), "viewport_id": int(i),
                                            "view_id": r["view_id"]})
            try:
                rec = {"master": before[i]}
                if i in report.get("viewport_label_targets", {}):
                    rec["expected_label_offset_m"] = report["viewport_label_targets"][i]
                verify_viewport(get(r["view_id"]), rec)
            except Exception as ex:
                report["view_adjustment_issues"].append({"kind": "viewport_manual_layout",
                                                          "viewport_id": int(i), "error": str(ex)})
    if layout["overflow"]:
        report["view_adjustment_issues"].append({"kind": "sheet_overflow", "views": layout["overflow"]})
    report["viewports_after"] = after
    report["viewport_overlaps"] = overlaps
    layout["status"] = ("review_fit" if overlaps or layout["overflow"] or
                        report["view_adjustment_issues"] else "preserved")
    return sorted(set(r["view_id"] for r in after.values()))


def review_documentation(report):
    for record in report.get("view_adjustments", []):
        if record["status"] != "updated":
            continue
        try:
            record["postcommit"] = verify_documentation_record(
                get(record["view_id"]), record
            )
            if record["postcommit"].get("size_issue"):
                report["view_adjustment_issues"].append(
                    {
                        "view_id": record["view_id"],
                        "kind": record["kind"],
                        "error": record["postcommit"]["size_issue"],
                    }
                )
        except Exception as ex:
            record["status"] = "review_postcommit"
            record["error"] = str(ex)
            report["view_adjustment_issues"].append(
                {"view_id": record["view_id"], "kind": record["kind"], "error": str(ex)}
            )

    try:
        report["placed_views_after"] = verify_sheet_layout(report)
    except Exception as ex:
        report["view_adjustment_issues"].append({"kind": "sheet", "error": str(ex)})


def output_folder():
    root = PROJECT_ROOT
    if root is None and doc is not None and doc.PathName:
        root = next(
            (
                p
                for p in Path(str(doc.PathName)).resolve().parents
                if (p / "src" / "revit" / "datos.py").is_file()
            ),
            None,
        )
    require(
        root is not None, "No se pudo localizar la raíz del proyecto para guardar JSON"
    )
    folder = root / "output" / "revit"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def new_run_folder(mode):
    global RUN_FOLDER
    prefix = {
        "apply": "Muros_Generados_",
        "test": "Muros_Pruebas_",
        "error": "Muros_Error_",
    }[mode]
    folder = output_folder() / (
        prefix + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    )
    folder.mkdir()
    RUN_FOLDER = str(folder)
    return RUN_FOLDER


def write_report(report, wall, folder=None):
    folder = folder or RUN_FOLDER or new_run_folder("error")
    safe_wall = "".join(c if c.isalnum() or c in "-_" else "_" for c in wall) or "ERROR"
    path = os.path.join(
        folder,
        "Muros_Revision_"
        + safe_wall
        + "_"
        + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        + ".json",
    )
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    return path


def write_summary(result, folder):
    result["summary"] = os.path.join(
        folder, "resumen_" + os.path.basename(folder) + ".json"
    )
    with open(result["summary"], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
    return result


# Validaciones geométricas y de acero; guardado en apply sobre copias independientes.
DIA = {'3/8"': 0.009525, '1/2"': 0.0127, '5/8"': 0.015875, '3/4"': 0.01905}
COVER = 0.075


def param_set(e, k, v):
    p = e.get_Parameter(getattr(DB.BuiltInParameter, k))
    require(p is not None and not p.IsReadOnly, "Parámetro no editable: " + k)
    require(p.Set(v), "Set falló: " + k)


def side_planes(w):
    out = []
    for side in (DB.ShellLayerType.Exterior, DB.ShellLayerType.Interior):
        refs = DB.HostObjectUtils.GetSideFaces(w, side)
        for ref in refs:
            f = w.GetGeometryObjectFromReference(ref)
            if isinstance(f, DB.PlanarFace) and abs(f.FaceNormal.X) > 0.8:
                out.append(
                    {
                        "side": str(side),
                        "origin": xyz(f.Origin),
                        "normal": [
                            float(f.FaceNormal.X),
                            float(f.FaceNormal.Y),
                            float(f.FaceNormal.Z),
                        ],
                    }
                )
    require(len(out) >= 2, "No se obtuvieron caras laterales planas")
    return out


def section_at(planes, y, z):
    xs = []
    for p in planes:
        o = p["origin"]
        n = p["normal"]
        xs.append(o[0] - (n[1] * (y - o[1]) + n[2] * (z - o[2])) / n[0])
    return min(xs), max(xs)


def resize_type(host, width, report, role):
    """Cambia solo la capa única del tipo de concreto de la copia."""
    typ = doc.GetElement(host.GetTypeId())
    cs = typ.GetCompoundStructure()
    require(cs is not None, "Tipo sin estructura compuesta: " + role)
    old = float(cs.GetWidth()) * FT_M
    if close(old, width, 1e-8):
        return
    layers = list(cs.GetLayers())
    require(len(layers) == 1, "Tipo multicapa: revisar cómo modificar espesor " + role)
    # No alterar otros hosts de un tipo compartido.
    other = [
        eid(e)
        for e in collect(DB.Wall) + collect(DB.Floor)
        if eid(e) != eid(host) and e.GetTypeId() == typ.Id
    ]
    require(not other, "Tipo compartido con otros hosts: " + str(other))
    cs.SetLayerWidth(0, ft(width))
    typ.SetCompoundStructure(cs)
    doc.Regenerate()
    check(
        typ.GetCompoundStructure().GetWidth() * FT_M, width, role + " espesor de tipo"
    )
    report.setdefault("type_width_changes", []).append(
        {"role": role, "before_m": old, "after_m": width, "type_id": eid(typ)}
    )


def resize_footing(g, report):
    """Mantener z=0 en la cara inferior; t crece hacia arriba en coordenadas locales."""
    slab = get(HOSTS["zapata"])
    resize_type(slab, g["t"], report, "zapata")
    b = bbox(slab)
    delta = -b["min_m"][2]
    if abs(delta) > 1e-7:
        p = slab.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM)
        require(p is not None and not p.IsReadOnly, "Desfase de zapata no editable")
        require(p.Set(p.AsDouble() + ft(delta)), "No se pudo corregir cota de zapata")
        doc.Regenerate()
    b = bbox(slab)
    check(b["min_m"][2], 0.0, "Zapata fondo")
    check(b["max_m"][2], g["t"], "Zapata coronación")


def resize_screen(g, report, back, y, L):
    """Ajustar espesor nominal y pendiente sin recrear host ni acero."""
    w = get(HOSTS["pantalla"])
    changed = not close(w.Width * FT_M, g["bf2"], 1e-8)
    tapered = not close(g["bf1"], g["bf2"], 1e-8)
    if changed or tapered:
        report["stage"] = "screen_width"
        resize_type(w, g["bf2"], report, "pantalla")
        if tapered or w.CrossSection == DB.WallCrossSection.Tapered:
            if tapered and w.CrossSection != DB.WallCrossSection.Tapered:
                w.CrossSection = DB.WallCrossSection.Tapered
                doc.Regenerate()
            planes = taper(g, report)
        else:
            planes = side_planes(w)
        left, _ = section_at(planes, y + L / 2, g["t"])
        if not close(left, back, 1e-7):
            DB.ElementTransformUtils.MoveElement(
                doc, w.Id, DB.XYZ(ft(back - left), 0, 0)
            )
            doc.Regenerate()
        planes = side_planes(w)
    else:
        planes = side_planes(w)
    l, r = section_at(planes, y + L / 2, g["t"])
    lt, rt = section_at(planes, y + L / 2, g["t"] + g["Hp"])
    check(l, back, "Trasdós fijo")
    check(l, lt, "Trasdós vertical")
    check(r - l, g["bf1"], "Espesor base")
    check(rt - lt, g["bf2"], "Espesor superior")
    return planes


def resize_key(g, report, back):
    w = get(HOSTS["dentellon"])
    resize_type(w, g["bk"], report, "dentellon")
    delta = back - bbox(w)["min_m"][0]
    if abs(delta) > 1e-7:
        DB.ElementTransformUtils.MoveElement(doc, w.Id, DB.XYZ(ft(delta), 0, 0))
        doc.Regenerate()
    check(bbox(w)["min_m"][0], back, "Dentellón alineado con trasdós")


def taper(g, report):
    w = get(HOSTS["pantalla"])
    typ = doc.GetElement(w.GetTypeId())
    p = typ.get_Parameter(DB.BuiltInParameter.WALL_TYPE_WIDTH_MEASURED_AT)
    require(p is not None, "Width Measured At ausente")
    report["taper_setup"] = {
        "width_measured_at_before": p.AsInteger(),
        "orientation": [
            float(w.Orientation.X),
            float(w.Orientation.Y),
            float(w.Orientation.Z),
        ],
        "type_parameters": parameters(typ),
        "instance_parameters": parameters(w),
    }
    # El ancho nominal del tipo ya fue ajustado a bf2. Medir en coronación.
    check(w.Width * FT_M, g["bf2"], "Ancho nominal de tipo")
    if p.AsInteger() != 0:
        param_set(typ, "WALL_TYPE_WIDTH_MEASURED_AT", 0)
    doc.Regenerate()
    alpha = math.atan2(g["bf1"] - g["bf2"], g["Hp"])
    # Trasdós = X negativo (lado del talón). Inclinar únicamente cara X positiva.
    ext = float(w.Orientation.X) > 0
    report["taper_setup"].update(
        {
            "angle_deg": math.degrees(alpha),
            "inclined_side": "Exterior" if ext else "Interior",
        }
    )
    param_set(w, "WALL_TAPERED_EXTERIOR_INWARD_ANGLE", alpha if ext else 0.0)
    param_set(w, "WALL_TAPERED_INTERIOR_INWARD_ANGLE", 0.0 if ext else alpha)
    doc.Regenerate()
    return side_planes(w)


def geometric_target(g, L, l, y, has_key):
    r = l + g["bf1"]
    result = {
        "pantalla": {
            "min_m": [l, y, 0],
            "max_m": [r, y + L, g["t"] + g["Hp"]],
            "volume": L * g["Hp"] * (g["bf1"] + g["bf2"]) / 2,
        },
        "zapata": {
            "min_m": [l - g["bh"], y, 0],
            "max_m": [r + g["bp"], y + L, g["t"]],
            "volume": L * g["B"] * g["t"],
        },
    }
    if has_key:
        result["dentellon"] = {
            "min_m": [l, y, -g["dk"]],
            "max_m": [l + g["bk"], y + L, 0],
            "volume": L * g["bk"] * g["dk"],
        }
    return result


def solado_target(exp):
    """Rectángulos de apoyo reales: ancho de dentellón, no espesor de pantalla."""
    slab = exp["zapata"]
    x0, y0, z0 = slab["min_m"]
    x1, y1, _ = slab["max_m"]

    def rect(a, b, top, level):
        require(b > a and y1 > y0, "Contorno de solado degenerado")
        return {"min_m": [a, y0, top - SOLADO_T],
                "max_m": [b, y1, top],
                "volume": (b-a)*(y1-y0)*SOLADO_T,
                "level": level}

    key = exp.get("dentellon")
    if key is None:
        return {"continuo": rect(x0, x1, z0, "Zapata")}
    a, _, bottom = key["min_m"]
    b = key["max_m"][0]
    require(x0 < a < b < x1, "Dentellón fuera de la zapata")
    return {"talon": rect(x0, a, z0, "Zapata"),
            "puntera": rect(b, x1, z0, "Zapata"),
            "dentellon": rect(a, b, bottom, "Dentellón")}


def solado_record(floor):
    require(isinstance(floor, DB.Floor), "Solado ausente o categoría incorrecta")
    require(int(floor.GetTypeId().Value) == SOLADO_TYPE_ID, "Tipo de solado incorrecto")
    structural = val(floor, "FLOOR_PARAM_IS_STRUCTURAL", "AsInteger")
    require(structural in (0, 1), "No se pudo leer Structural del solado")
    level = doc.GetElement(floor.LevelId)
    require(isinstance(level, DB.Level), "Solado sin nivel de referencia válido: " + str(eid(floor)))
    return {"id": eid(floor), "type": type_info(floor), "bbox": bbox(floor),
            "structural": bool(structural),
            "level_id": int(floor.LevelId.Value),
            "level_elevation_m": scaled(level.ProjectElevation),
            "offset_m": scaled(val(floor, "FLOOR_HEIGHTABOVELEVEL_PARAM")),
            "volume_m3": scaled(val(floor, "HOST_VOLUME_COMPUTED"), FT_M**3),
            "mark": val(floor, "ALL_MODEL_MARK", "AsString"),
            "comments": val(floor, "ALL_MODEL_INSTANCE_COMMENTS", "AsString")}


def solado_snapshot(ids):
    return {role: solado_record(get(n)) for role, n in ids.items()}


def validate_solados(ids, expected):
    require(set(ids) == set(expected), "Roles de solado incorrectos")
    actual = solado_snapshot(ids)
    found = {eid(e) for e in collect(DB.Floor)
             if int(e.GetTypeId().Value) == SOLADO_TYPE_ID}
    require(found == set(ids.values()), "Solados adicionales o ausentes: " + str(found))
    for role, ref in expected.items():
        got = actual[role]
        if "structural" in ref:
            require(got["structural"] == ref["structural"],
                    "Structural del solado no conservado: " + role)
        # La referencia puede ser cualquier nivel válido; la cara superior
        # se comprueba en coordenadas de proyecto, no por nombre del nivel.
        if "level_id" in ref:
            require(got["level_id"] == ref["level_id"], "Nivel de solado no conservado: " + role)
            check(got["offset_m"], ref["offset_m"], "Offset solado " + role)
        require(got["offset_m"] is not None and got["level_elevation_m"] is not None,
                "Nivel/offset no legible: " + role)
        check(got["level_elevation_m"] + got["offset_m"], ref["max_m"][2],
              "Cota superior por nivel y offset: " + role)
        for k in ("min_m", "max_m"):
            for i, (a, b) in enumerate(zip(got["bbox"][k], ref[k])):
                check(a, b, "Solado {} {} eje {}".format(role, k, i))
        check(got["volume_m3"], ref["volume"], "Volumen solado " + role, 0.0005)
    total = sum(a["volume_m3"] for a in actual.values())
    check(total, sum(a["volume"] for a in expected.values()), "Volumen total solado", 0.001)
    return {"elements": actual, "total_volume_m3": total}


def solado_baseline():
    typ = get(SOLADO_TYPE_ID)
    require(isinstance(typ, DB.FloorType), "Maestro sin tipo Solado - 10 cm; usar plantilla actualizada")
    cs = typ.GetCompoundStructure()
    require(cs is not None and len(list(cs.GetLayers())) == 1, "Solado debe tener una capa")
    check(cs.GetWidth()*FT_M, SOLADO_T, "Espesor solado")
    slab = bbox(get(HOSTS["zapata"]))
    key = bbox(get(HOSTS["dentellon"]))
    return validate_solados(SOLADO_IDS, solado_target({"zapata": slab, "dentellon": key}))


def solado_reference(ref, old):
    """Conservar nivel real y calcular offset absoluto después de mover niveles."""
    require(old["level_elevation_m"] is not None, "Elevación de nivel de solado no legible")
    ref["level_id"] = old["level_id"]
    ref["level_elevation_m"] = old["level_elevation_m"]
    ref["offset_m"] = ref["max_m"][2] - old["level_elevation_m"]
    ref["structural"] = old["structural"]
    return ref


def solado_same(got, ref):
    return (got["level_id"] == ref["level_id"]
            and close(got["offset_m"], ref["offset_m"], 1e-6)
            and all(close(a, b, 1e-6) for k in ("min_m", "max_m")
                    for a, b in zip(got["bbox"][k], ref[k]))
            and close(got["volume_m3"], ref["volume"], 1e-6))


def solado_dependency_info(floor):
    sketch = doc.GetElement(floor.SketchId)
    require(isinstance(sketch, DB.Sketch), "Solado sin croquis: " + str(eid(floor)))
    owned = {eid(floor), eid(sketch)} | {int(i.Value) for i in sketch.GetAllElements()}
    plane = sketch.SketchPlane
    if plane is not None:
        owned.add(eid(plane))
    logical = set(owned)
    for n in sorted(owned):
        e = get(n)
        if e is not None:
            logical.update(int(i.Value) for i in e.GetDependentElements(None))
    return owned, logical


def dependency_record(e):
    cat = e.Category
    rec = {"id": eid(e), "class": str(e.GetType().Name),
           "category": None if cat is None else str(cat.Name),
           "category_id": None if cat is None else int(cat.Id.Value),
           "view_specific": bool(e.ViewSpecific), "references": []}
    if isinstance(e, DB.Dimension):
        try:
            rec["references"] = sorted({int(r.ElementId.Value) for r in e.References})
        except Exception as ex:
            rec["reference_error"] = str(ex)
    return rec


def protected_model_ids():
    """Keep physical hosts, reinforcement, datums and sheet composition intact."""
    ids = (set(HOSTS.values()) | set(SETS.values()) | set(GRIDS.values()) |
           set(LEVELS.values()) | set(SOLADO_IDS.values()) | {int(i) for i in VIEWS})
    for sid, info in sheet_inventory().items():
        ids.add(int(sid))
        for key in ("viewports", "schedules", "titleblocks"):
            ids.update(int(i) for i in info[key])
    return ids


def remove_solado(floor, report):
    """Delete once; allow Revit to remove sketch/annotation dependencies.
    A loss of a physical host, rebar or sheet still rolls back the transaction.
    """
    ident = eid(floor)
    protected = protected_model_ids() - {ident}
    gone = {int(i.Value) for i in doc.Delete(DB.ElementId(ident))}
    report.setdefault("solado_deleted_ids", []).extend(sorted(gone))
    require(ident in gone and not (gone & protected),
            "Borrado de solado afectó elementos principales: " + str(sorted(gone & protected)))


def release_solado_alignments(report):
    """Release only hidden constraints that reference the solado or its sketch."""
    owned = set()
    logical = set()
    for ident in SOLADO_IDS.values():
        a, b = solado_dependency_info(get(ident))
        owned.update(a); logical.update(b)
    elements = list(DB.FilteredElementCollector(doc).OfCategory(
        DB.BuiltInCategory.OST_Constraints).WhereElementIsNotElementType())
    candidates = []
    for e in elements:
        r = dependency_record(e)
        if r["id"] not in owned and (set(r["references"]) & owned or r["id"] in logical):
            candidates.append(r)
    # 1715271 is specifically confirmed by the native error report. Do not
    # delete it merely by ID if it cannot be linked to a solado at runtime.
    report["solado_alignments_released"] = []
    for r in candidates:
        n = r["id"]
        if get(n) is None:
            continue
        protected = protected_model_ids()
        gone = {int(i.Value) for i in doc.Delete(DB.ElementId(n))}
        require(n in gone and not (gone & protected),
                "Liberar restricción de solado afectó elementos principales: " + str(sorted(gone & protected)))
        report["solado_alignments_released"].append(r)
        report.setdefault("solado_deleted_ids", []).extend(sorted(gone))


def prepare_solados(exp, before, report):
    expected = solado_target(exp)
    if "continuo" in expected:
        require(before["talon"]["structural"] == before["puntera"]["structural"],
                "Solado continuo: Structural de talón y puntera debe coincidir")
    for role, ref in expected.items():
        solado_reference(ref, before[role if role != "continuo" else "talon"])
    keep = {r: n for r,n in SOLADO_IDS.items() if r in expected and solado_same(before[r], expected[r])}
    report["solado_operations"] = [{"role": r, "action": "keep", "id": n} for r,n in keep.items()]
    if len(keep) != len(SOLADO_IDS):
        release_solado_alignments(report)
    for role, n in SOLADO_IDS.items():
        if role not in keep:
            remove_solado(get(n), report)
            report["solado_operations"].append({"role": role, "action": "delete_before_geometry", "id": n})
    doc.Regenerate()
    return keep


def create_solado(ref, old, role):
    x0, y0, _ = ref["min_m"]
    x1, y1, _ = ref["max_m"]
    pts = [DB.XYZ(ft(x), ft(y), 0) for x,y in ((x0,y0),(x1,y0),(x1,y1),(x0,y1))]
    loop = DB.CurveLoop()
    for i in range(4):
        loop.Append(DB.Line.CreateBound(pts[i], pts[(i+1)%4]))
    loops = List[DB.CurveLoop]()
    loops.Add(loop)
    level = get(ref["level_id"])
    e = DB.Floor.Create(doc, loops, DB.ElementId(SOLADO_TYPE_ID), level.Id,
                        bool(old["structural"]), None, 0.0)
    require(e is not None, "No se creó solado " + role)
    param_set(e, "FLOOR_HEIGHTABOVELEVEL_PARAM", ft(ref["offset_m"]))
    # Sobrecarga explícita: conservar Structural del maestro, sin pendiente.
    for key, field in (("ALL_MODEL_MARK", "mark"), ("ALL_MODEL_INSTANCE_COMMENTS", "comments")):
        value = old[field]
        if role == "continuo" and field == "mark":
            value = "Solado-Continuo"
        if value:
            param_set(e, key, value)
    return e


def update_solados(exp, report, before, keep):
    expected = solado_target(exp)
    for role, ref in expected.items():
        old = dict(before[role if role != "continuo" else "talon"])
        old["level_elevation_m"] = scaled(get(old["level_id"]).ProjectElevation)
        solado_reference(ref, old)
    report["solado_expected"] = expected
    ids = dict(keep)
    for role, ref in expected.items():
        if role in ids:
            require(solado_same(solado_record(get(ids[role])), ref),
                    "Solado conservado cambió durante redimensionamiento: " + role)
        else:
            old = before[role if role != "continuo" else "talon"]
            e = create_solado(ref, old, role)
            ids[role] = eid(e)
            report["solado_operations"].append({"role": role, "action": "create", "id": eid(e)})
    doc.Regenerate()
    report["solado_ids"] = ids
    report["solado_precommit"] = validate_solados(ids, expected)
    return ids


def solado_schedule_review(ids):
    """Auditar tabla de concreto sin alterar filtros ni composición del maestro."""
    result = []
    for schedule in collect(DB.ViewSchedule):
        if schedule.IsTemplate or not name(schedule).lower().startswith("metrado - concreto"):
            continue
        try:
            visible = {eid(e) for e in DB.FilteredElementCollector(doc, schedule.Id).WhereElementIsNotElementType()}
            mixed = sorted(visible & set(ids.values()))
            if mixed:
                result.append({"schedule": name(schedule), "solado_ids": mixed,
                               "review": "Excluir solado de concreto armado en tabla si corresponde"})
        except Exception as ex:
            result.append({"schedule": name(schedule), "error": str(ex)})
    return result


def deletion_probe(report, initial_tags):
    keyid = HOSTS["dentellon"]
    keysets = {n for r, n in SETS.items() if r.startswith("dentellon_")}
    # Remove only the key; Revit determines dependent deletions. No explicit unlock.
    gone = sorted(int(i.Value) for i in doc.Delete(DB.ElementId(keyid)))
    doc.Regenerate()
    report["deleted_ids"] = gone
    require(
        get(keyid) is None and all(get(n) is None for n in keysets),
        "Dentellón/armadura no eliminados",
    )
    protected = (
        set(HOSTS.values())
        | set(SOLADO_IDS.values())
        | set(SETS.values())
        | set(GRIDS.values())
        | set(LEVELS.values())
        | {int(i) for i in VIEWS}
        | {eid(s) for s in real_sheets()}
        | {i for sh in real_sheets() for i in placed_viewports(sh)}
    )
    protected -= keysets | {keyid}
    require(
        not (set(gone) & protected),
        "Eliminación afectó elementos protegidos: " + str(set(gone) & protected),
    )
    expected = {k: v for k, v in initial_tags.items() if not set(v) & keysets}
    report["removed_tag_ids"] = sorted(
        int(k) for k in initial_tags if k not in expected
    )
    # Revit may remove or retarget annotations when a host disappears.
    # Keep the expected inventory for the final review, not as a gate.
    return expected


def centerlines(g, planes, report):
    result = {}
    report["centerlines"] = result
    for role, n in SETS.items():
        e = get(n)
        if e is None:
            continue
        rec = {"sample_bars": []}
        result[role] = rec
        try:
            dia = DIA[name(doc.GetElement(e.GetTypeId()))]
            N = int(e.NumberOfBarPositions)
            min_cover = None
            assigned_min = None
            assigned_max = None
            for i in range(N):
                if not e.DoesBarExistAtPosition(i):
                    continue
                cs = e.GetTransformedCenterlineCurves(
                    False,
                    False,
                    False,
                    MultiplanarOption.IncludeAllMultiplanarCurves,
                    i,
                )
                pts = [xyz(p) for c in cs for p in c.Tessellate()]
                require(bool(pts), "Centro de barra vacío")
                if i in (0, N // 2, N - 1):
                    rec["sample_bars"].append({"index": i, "points_m": pts})
                # Only side cover of screen above slab; excludes footing anchorage.
                if role.startswith("pantalla_"):
                    for x, y, z in pts:
                        if (
                            z >= g["t"] - TOL
                            if role == "pantalla_horizontal_1"
                            else z > g["t"] + dia
                        ) and z < g["t"] + g["Hp"] + TOL:
                            a, b = section_at(planes, y, z)
                            c = min(x - a, b - x) - dia / 2
                            min_cover = c if min_cover is None else min(min_cover, c)
                            # Signo X: trasdós negativo; intradós positivo.
                            sign = (
                                -1
                                if role
                                in ("pantalla_vertical_1", "pantalla_horizontal_2")
                                else 1
                            )
                            face = min(planes, key=lambda p: abs(p["normal"][0] - sign))
                            o = face["origin"]
                            n = face["normal"]
                            normal_cover = (
                                -sum((v - u) * nn for v, u, nn in zip((x, y, z), o, n))
                                - dia / 2
                            )
                            assigned_min = (
                                normal_cover
                                if assigned_min is None
                                else min(assigned_min, normal_cover)
                            )
                            assigned_max = (
                                normal_cover
                                if assigned_max is None
                                else max(assigned_max, normal_cover)
                            )
            rec["min_screen_side_cover_horizontal_m"] = min_cover
            if assigned_min is not None:
                rec["assigned_face_normal_cover_range_m"] = [assigned_min, assigned_max]
                rec["assigned_face_cover_variation_m"] = assigned_max - assigned_min
                # Umbral de diagnóstico, no un criterio normativo de recubrimiento máximo.
                if (
                    role.startswith("pantalla_horizontal_")
                    and assigned_max - assigned_min > 0.005
                ):
                    rec["review"] = (
                        "Distribución horizontal no sigue uniformemente su cara; revisar restricciones y contacto con acero vertical."
                    )
            if role == "pantalla_horizontal_1" and assigned_min is None:
                rec["review"] = "No se obtuvo recubrimiento de Free Form"
            if min_cover is not None and min_cover < COVER - 0.002:
                rec["review"] = (
                    "Posible recubrimiento insuficiente; verificar normal a la cara."
                )
        except Exception as ex:
            rec["error"] = str(ex)


def constraint_signature(c):
    if c is None:
        return None
    kind_raw = str(c.GetConstraintType())
    kind = {
        "0": "FixedDistanceToHostFace",
        "1": "ToCover",
        "2": "ToOtherRebar",
        "3": "ToSurface",
    }.get(kind_raw, kind_raw)
    require(c.IsValid(), "Restricción inválida: " + kind)
    targets = []
    if kind == "ToSurface":
        # No hay ID de elemento para esta clase de restricción. No certificar identidad.
        return {
            "kind": kind,
            "targets": [],
            "unverified": "Superficie genérica sin referencia de elemento",
        }
    for i in range(int(c.NumberOfTargets)):
        target = c.GetTargetElement(i)
        require(target is not None, "Restricción sin elemento de destino")
        item = {"element_id": eid(target)}
        if kind in ("ToCover", "FixedDistanceToHostFace"):
            item["face_type"] = str(c.GetRebarConstraintTargetHostFaceType(i))
            ref = c.GetTargetHostFaceReference(i)
            require(ref is not None, "Restricción sin referencia de cara")
            item["reference"] = str(ref.ConvertToStableRepresentation(doc))
        targets.append(item)
    sig = {
        "kind": kind,
        "targets": sorted(targets, key=lambda v: json.dumps(v, sort_keys=True)),
    }
    if kind == "ToOtherRebar":
        # El destino se compara por elemento y tipo de handle; los offsets pueden
        # variar legítimamente cuando cambia el diámetro de las barras.
        sig["target_handle"] = str(c.GetTargetRebarConstraintType())
        if c.HasAnEdgeNumber():
            sig["target_edge"] = int(c.GetTargetRebarEdgeNumber())
        if c.TargetIsBarBend():
            sig["target_bend"] = int(c.GetTargetRebarBendNumber())
        if c.TargetIsHookBend():
            sig["target_hook_end"] = int(c.GetTargetRebarHookBarEnd())
    if kind not in ("ToCover", "FixedDistanceToHostFace", "ToOtherRebar"):
        sig["unverified"] = "Tipo de restricción no cubierto por auditoría"
    return sig


def constraint_snapshot(roles=None):
    """Solo lectura. Nunca reasigna ni elimina restricciones de barras."""
    result = {}
    for role, ident in SETS.items():
        if roles is not None and role not in roles:
            continue
        e = get(ident)
        if e is None:
            continue
        record = {"handles": {}}
        result[role] = record
        manager = None
        try:
            manager = e.GetRebarConstraintsManager()
            for h in manager.GetAllHandles():
                typ_raw = str(h.GetHandleType())
                typ = {
                    "0": "RebarPlane",
                    "1": "StartOfBar",
                    "2": "EndOfBar",
                    "3": "Edge",
                    "4": "OutOfPlaneExtent",
                    "5": "CustomHandle",
                    "-1": "Undefined",
                }.get(typ_raw, typ_raw)
                key = typ + ":" + str(h.GetHandleName())
                if typ == "Edge":
                    key += ":" + str(h.GetEdgeNumber())
                elif typ == "CustomHandle":
                    key += ":" + str(h.GetCustomHandleTag())
                require(key not in record["handles"], "Handle ambiguo: " + key)
                preferred = manager.GetPreferredConstraintOnHandle(h)
                current = (
                    None
                    if e.IsRebarFreeForm()
                    else manager.GetCurrentConstraintOnHandle(h)
                )
                if e.IsRebarFreeForm():
                    record["current_source"] = "preferred_only"
                record["handles"][key] = {
                    "preferred": constraint_signature(preferred),
                    "current": constraint_signature(current),
                }
        except Exception as ex:
            record["error"] = str(ex)
        finally:
            if manager is not None:
                manager.Dispose()
    return result


def compare_constraints(before, after, no_key, activations=None):
    """Compare preferred references and previously observed current constraints.
    A newly observable automatic constraint is reported, not a loss.
    Unknown or unreadable constraints still block apply.
    """
    issues = {}
    if activations is None:
        activations = {}
    for role, initial in before.items():
        if no_key and role.startswith("dentellon_"):
            continue
        final = after.get(role)
        reasons = []
        if final is None:
            reasons.append("Conjunto ausente")
        else:
            for stage, record in (("antes", initial), ("después", final)):
                if record.get("error"):
                    reasons.append(stage + ": " + record["error"])
                for handle, pair in record["handles"].items():
                    for kind, sig in pair.items():
                        if sig and sig.get("unverified"):
                            reasons.append(
                                stage
                                + " "
                                + handle
                                + " "
                                + kind
                                + ": "
                                + sig["unverified"]
                            )
            b, a = initial["handles"], final["handles"]
            for k in sorted(set(b) | set(a)):
                if k not in b or k not in a:
                    reasons.append("Cambió inventario de handles: " + k)
                    continue
                old, new = b[k], a[k]
                if old["preferred"] != new["preferred"]:
                    reasons.append("Cambió restricción preferida: " + k)
                if old["current"] is None and new["current"] is not None:
                    activations.setdefault(role, []).append(k)
                    if (
                        new["preferred"] is not None
                        and new["preferred"] != new["current"]
                    ):
                        reasons.append(
                            "Restricción actual nueva difiere de preferida: " + k
                        )
                elif old["current"] != new["current"]:
                    reasons.append("Cambió o desapareció restricción actual: " + k)
        if reasons:
            issues[role] = reasons
    return issues


def bars_geometry(e):
    """Ejes reales de todas las barras, en m (incluye dobleces)."""
    result = []
    for i in range(int(e.NumberOfBarPositions)):
        if not e.DoesBarExistAtPosition(i):
            continue
        curves = list(
            e.GetTransformedCenterlineCurves(
                False, False, False, MultiplanarOption.IncludeAllMultiplanarCurves, i
            )
        )
        require(bool(curves), "Barra sin curvas: " + str(eid(e)))
        pts = [xyz(p) for c in curves for p in c.Tessellate()]
        result.append(
            {
                "index": i,
                "points_m": pts,
                "length_m": sum(c.Length for c in curves) * FT_M,
                "y_m": sum(p[1] for p in pts) / len(pts),
            }
        )
    return result


def baston_plan(spec, g, exp, main_bars, lower_z):
    """Definición geométrica en m, sin dependencias de Revit."""
    r = DIA[spec["diameter"]] / 2
    dia = 2 * r
    l = exp["pantalla"]["min_m"][0]
    slab = exp["zapata"]
    t = g["t"]
    lo, hi = slab["min_m"], slab["max_m"]
    ys = sorted(b["y_m"] for b in main_bars)
    require(len(ys) >= 3, "No se puede intercalar bastón")
    gaps = [b - a for a, b in zip(ys, ys[1:])]
    require(max(gaps) - min(gaps) < 0.001, "Armadura base no uniforme")
    mids = [(a + b) / 2 for a, b in zip(ys, ys[1:])]
    require(
        max(b - a for a, b in zip(mids, mids[1:])) <= spec["spacing_m"] + 1e-5,
        "Intercalado no satisface separación Excel",
    )
    require(
        mids[0] >= lo[1] + COVER + r - TOL and mids[-1] <= hi[1] - COVER - r + TOL,
        "Bastón fuera de recubrimiento longitudinal",
    )
    require(
        mids[0] - lo[1] <= spec["spacing_m"] + COVER + TOL
        and hi[1] - mids[-1] <= spec["spacing_m"] + COVER + TOL,
        "Bastón no cubre extremos de módulo",
    )
    y = mids[0]
    if spec["kind"] == "screen":
        x = l + COVER + r
        top = t + spec["extent_m"]
        # L en trasdós, doblada hacia talón. Tramo horizontal de 12db
        # más radio de eje referencial 3.5db, según el IFC de referencia.
        bottom = max(COVER + r, lower_z + r + 0.002)
        end = x - 15.5 * dia
        require(
            top <= t + g["Hp"] - COVER - r + TOL and end >= lo[0] + COVER + r - TOL,
            "Bastón de pantalla no cabe en concreto",
        )
        require(
            bottom < t - 3.5 * dia,
            "Espesor de zapata insuficiente para doblez de pantalla",
        )
        points = [(x, y, top), (x, y, bottom), (end, y, bottom)]
    else:
        z = t - COVER - r
        toe = hi[0] - COVER - r
        end = l - spec["extent_m"]
        bottom = COVER + r
        require(
            end >= lo[0] + COVER + r - TOL and toe > l + g["bf1"],
            "Bastón de zapata no cabe",
        )
        require(
            z - bottom > 3.5 * dia,
            "Espesor de zapata insuficiente para doblez de zapata",
        )
        points = [(end, y, z), (toe, y, z), (toe, y, bottom)]
    return {
        "points_m": points,
        "y_positions_m": mids,
        "kind": spec["kind"],
        "extent_m": spec["extent_m"],
        "extent_excel_m": spec.get("extent_excel_m", spec["extent_m"]),
        "diameter": spec["diameter"],
        "spacing_m": spec["spacing_m"],
    }


def segment_distance(a, b, c, d):
    """Distancia mínima entre dos segmentos 3D, en m."""
    sub = lambda x, y: tuple(i - j for i, j in zip(x, y))
    dot = lambda x, y: sum(i * j for i, j in zip(x, y))

    def point_seg(p, q, r):
        v = sub(r, q)
        den = dot(v, v)
        h = max(0.0, min(1.0, dot(sub(p, q), v) / den)) if den > 1e-20 else 0.0
        w = sub(p, tuple(qi + h * vi for qi, vi in zip(q, v)))
        return dot(w, w)

    best = min(
        point_seg(a, c, d), point_seg(b, c, d), point_seg(c, a, b), point_seg(d, a, b)
    )
    u, v, w = sub(b, a), sub(d, c), sub(a, c)
    uu, vv, uv = dot(u, u), dot(v, v), dot(u, v)
    uw, vw = dot(u, w), dot(v, w)
    den = uu * vv - uv * uv
    if den > 1e-20:
        s = (uv * vw - vv * uw) / den
        t = (uu * vw - uv * uw) / den
        if 0 <= s <= 1 and 0 <= t <= 1:
            x = tuple(wi + s * ui - t * vi for wi, ui, vi in zip(w, u, v))
            best = min(best, dot(x, x))
    return math.sqrt(max(0, best))


def baston_interferences(records):
    """Cribado geométrico mediante ejes teselados; no sustituye revisión 3D."""
    if not records:
        return []

    def segments(bars):
        return [
            (
                a,
                b,
                tuple(min(x, y) for x, y in zip(a, b)),
                tuple(max(x, y) for x, y in zip(a, b)),
            )
            for bar in bars
            for a, b in zip(bar["points_m"], bar["points_m"][1:])
            if a != b
        ]

    sets = []
    for role, n in list(SETS.items()) + [
        (rec["plan"]["kind"] + "_baston", rec["id"]) for rec in records
    ]:
        e = get(n)
        if e is not None:
            sets.append(
                (
                    role,
                    n,
                    DIA[name(doc.GetElement(e.GetTypeId()))] / 2,
                    segments(bars_geometry(e)),
                )
            )
    out = []
    seen = set()
    new_ids = {r["id"] for r in records}
    for role, n, r, segs in sets:
        if n not in new_ids:
            continue
        for other, m, rr, ss in sets:
            key = tuple(sorted((n, m)))
            if n == m or key in seen:
                continue
            seen.add(key)
            limit = r + rr - 0.002
            minimum = limit
            example = None
            for a, b, lo, hi in segs:
                for c, d, ll, hh in ss:
                    if any(
                        lo[i] - minimum > hh[i] or ll[i] - minimum > hi[i]
                        for i in range(3)
                    ):
                        continue
                    distance = segment_distance(a, b, c, d)
                    if distance < minimum:
                        minimum = distance
                        example = [a, c]
                        if minimum < 1e-7:
                            break
                if minimum < 1e-7:
                    break
            if example is not None:
                out.append(
                    {
                        "baston": role,
                        "other": other,
                        "ids": [n, m],
                        "overlap_estimate_m": r + rr - minimum,
                        "sample_segment_starts_m": example,
                    }
                )
    return out


def baston_graphic_parameter(e, parameter_name):
    """Exigir un parámetro de instancia de texto inequívoco en el conjunto."""
    matches = list(e.GetParameters(parameter_name))
    require(
        len(matches) == 1,
        "Bastón: se requiere un único parámetro '{}' en armadura ID {} (encontrados: {}). "
        "Revisar parámetros de instancia de Structural Rebar en el maestro.".format(
            parameter_name, eid(e), len(matches)
        ),
    )
    p = matches[0]
    require(
        p.StorageType == DB.StorageType.String,
        "Bastón: parámetro '{}' no es de texto en ID {}".format(parameter_name, eid(e)),
    )
    return p


def inherit_baston_graphics(e, source, element):
    """Copiar exclusivamente la clasificación gráfica de la armadura principal."""
    expected_values = {"Elemento": element, "Sentido de Refuerzo": "Longitudinal"}
    values = {}
    for parameter_name, expected in expected_values.items():
        source_parameter = baston_graphic_parameter(source, parameter_name)
        value = source_parameter.AsString()
        require(
            value is not None and str(value).strip(),
            "Bastón: parámetro '{}' vacío en armadura de referencia ID {}".format(
                parameter_name, eid(source)
            ),
        )
        require(
            value == expected,
            "Bastón: clasificación de referencia ID {}: '{}' esperado {!r}, obtenido {!r}".format(
                eid(source), parameter_name, expected, value
            ),
        )
        p = baston_graphic_parameter(e, parameter_name)
        if p.AsString() != value:
            require(not p.IsReadOnly, "Bastón: parámetro '{}' de solo lectura".format(parameter_name))
            require(p.Set(value), "Bastón: no se pudo asignar '{}'".format(parameter_name))
        values[parameter_name] = str(value)
    verify_baston_graphics(e, values)
    return {"reference_id": eid(source), "parameters": values}


def verify_baston_graphics(e, values):
    for parameter_name, expected in values.items():
        actual = baston_graphic_parameter(e, parameter_name).AsString()
        require(
            actual == expected,
            "Bastón ID {}: '{}' esperado {!r}, obtenido {!r}".format(
                eid(e), parameter_name, expected, actual
            ),
        )


def create_bastones(target, exp, report):
    report["bastones_created"] = []
    report["bastones_planned"] = []
    report["bastones_not_in_final_model"] = bool(target["bastones"])
    # Los conjuntos nuevos son independientes; no modificar SETS ni sus restricciones.
    g = target["geometry"]
    for spec in target["bastones"]:
        role = (
            "pantalla_vertical_1"
            if spec["kind"] == "screen"
            else "zapata_transversal_1"
        )
        # Usar la cota de la capa inferior real para no atravesar su armadura.
        lower = []
        for lowrole in ("zapata_transversal_2", "zapata_longitudinal_2"):
            e = get(SETS[lowrole])
            dia = DIA[name(doc.GetElement(e.GetTypeId()))]
            for b in bars_geometry(e)[:1]:
                # Punto más bajo del eje del conjunto: tramo inferior.
                lower.append(min(p[2] for p in b["points_m"]) + dia / 2)
        plan = baston_plan(spec, g, exp, bars_geometry(get(SETS[role])), max(lower))
        report["bastones_planned"].append(plan)
        curves = List[DB.Curve]()
        for a, b in zip(plan["points_m"], plan["points_m"][1:]):
            curves.Add(
                DB.Line.CreateBound(
                    DB.XYZ(*[ft(v) for v in a]), DB.XYZ(*[ft(v) for v in b])
                )
            )
        typ = get(BAR_TYPES[spec["diameter"]])
        host = get(HOSTS[spec["element"]])
        # L nativa (dos segmentos), sin hook adicional automático. Revit aplica radio del tipo.
        term = BarTerminationsData(doc)
        try:
            e = Rebar.CreateFromCurves(
                doc,
                RebarStyle.Standard,
                typ,
                host,
                DB.XYZ.BasisY,
                curves,
                term,
                True,
                True,
            )
        finally:
            if hasattr(term, "Dispose"):
                term.Dispose()
        require(
            e is not None and isinstance(e, Rebar),
            "No se pudo crear bastón " + spec["kind"],
        )
        doc.Regenerate()
        ys = plan["y_positions_m"]
        acc = e.GetShapeDrivenAccessor()
        acc.SetLayoutAsFixedNumber(len(ys), ft(ys[-1] - ys[0]), True, True, True)
        doc.Regenerate()
        graphics = inherit_baston_graphics(
            e, get(SETS[role]), "Pantalla" if spec["kind"] == "screen" else "Zapata"
        )
        report["bastones_created"].append(
            {
                "id": eid(e),
                "source": spec["input_cells"],
                "plan": plan,
                "host_id": eid(host),
                "graphics": graphics,
            }
        )
    validate_bastones(report, target, exp, "precommit")
    report["bastones_not_in_final_model"] = False
    report["manual_bastones_pending"] = []
    if target["bastones"]:
        report["bastones_anchor_review"] = (
            "Ganchos referenciales: comprobar desarrollo, recubrimientos e interferencias y etiquetar en planos."
        )


def validate_bastones(report, target, exp, stage):
    records = report.get("bastones_created", [])
    require(
        len(records) == len(target["bastones"]),
        "Cantidad de conjuntos de bastones incorrecta",
    )
    mass = 0.0
    for rec in records:
        p = rec["plan"]
        e = get(rec["id"])
        g = target["geometry"]
        dia = DIA[p["diameter"]]
        r = dia / 2
        require(
            isinstance(e, Rebar) and int(e.GetHostId().Value) == rec["host_id"],
            "Host de bastón cambió",
        )
        require(
            int(e.GetTypeId().Value) == BAR_TYPES[p["diameter"]],
            "Diámetro de bastón cambió",
        )
        verify_baston_graphics(e, rec["graphics"]["parameters"])
        bars = sorted(bars_geometry(e), key=lambda b: b["y_m"])
        # Registrar geometría nativa ANTES de validar: si Revit adapta la forma,
        # la excepción no debe ocultar los ejes que originaron el fallo.
        rec[stage + "_geometry"] = {
            "quantity": len(bars),
            "bars": bars,
            "bbox": bbox(e),
        }
        ys = p["y_positions_m"]
        require(len(bars) == len(ys), "Cantidad de bastones incorrecta")
        for b, y in zip(bars, ys):
            check(b["y_m"], y, "Posición longitudinal bastón", 0.002)
            pts = b["points_m"]
            lo = exp["zapata"]["min_m"]
            hi = exp["zapata"]["max_m"]
            l = exp["pantalla"]["min_m"][0]
            # En el extremo libre del tramo vertical inferior, la sección de
            # corte es horizontal: el radio no se proyecta sobre Z. Revit
            # puede situar ese extremo exactamente en la cara de recubrimiento.
            # No extender esta excepción al doblez ni a tramos horizontales.
            footing_tip = None
            if p["kind"] == "footing":
                toe_x = p["points_m"][-1][0]
                for i, step in ((0, 1), (len(pts) - 1, -1)):
                    x0, y0, z0 = pts[i]
                    if abs(x0 - toe_x) > 0.002:
                        continue
                    j = i + step
                    while 0 <= j < len(pts) and pts[j] == pts[i]:
                        j += step
                    if not 0 <= j < len(pts):
                        continue
                    x1, y1, z1 = pts[j]
                    if abs(x1 - x0) < 1e-6 and abs(y1 - y0) < 1e-6 and z1 > z0 + 1e-6:
                        footing_tip = i
                        break
                require(
                    footing_tip is not None,
                    "No se identificó extremo vertical inferior del bastón de zapata",
                )
            for i, (x, yy, z) in enumerate(pts):
                bounds = [
                    (lo[0] + COVER + r - 0.002, hi[0] - COVER - r + 0.002),
                    (lo[1] + COVER + r - 0.002, hi[1] - COVER - r + 0.002),
                    (COVER - 0.002 if i == footing_tip else COVER + r - 0.002, None),
                ]
                for axis, actual, (low, high) in zip("XYZ", (x, yy, z), bounds):
                    if actual < low or (high is not None and actual > high):
                        rec["validation_failure"] = {
                            "stage": stage,
                            "kind": p["kind"],
                            "bar_index": b["index"],
                            "point_m": [x, yy, z],
                            "axis": axis,
                            "observed_m": actual,
                            "allowed_min_m": low,
                            "allowed_max_m": high,
                        }
                        raise RuntimeError(
                            "Bastón {} ID {} barra {}: eje {}={:.6f} m fuera de límites {} (punto {})".format(
                                p["kind"],
                                rec["id"],
                                b["index"],
                                axis,
                                actual,
                                (low, high),
                                [x, yy, z],
                            )
                        )
                if z > g["t"] + TOL:
                    # Trasdós vertical; el intradós puede ser inclinado.
                    width = g["bf1"] + (g["bf2"] - g["bf1"]) * (z - g["t"]) / g["Hp"]
                    require(
                        l + COVER + r - 0.002 <= x <= l + width - COVER - r + 0.002
                        and z <= g["t"] + g["Hp"] - COVER - r + 0.002,
                        "Bastón fuera de recubrimiento de pantalla",
                    )
                else:
                    # Pantalla atraviesa junta; sólo zapata horizontal debe respetar cara superior.
                    if p["kind"] == "footing":
                        require(
                            z <= g["t"] - COVER - r + 0.002,
                            "Bastón superior fuera de recubrimiento",
                        )
            # Comparar extremos reales, no la longitud total redondeada de Revit.
            refs = (
                (p["points_m"][0], p["points_m"][-1])
                if footing_tip is None
                else (p["points_m"][0],)
            )
            for ref in refs:
                require(
                    any(
                        abs(a[0] - ref[0]) <= 0.002 and abs(a[2] - ref[2]) <= 0.002
                        for a in (pts[0], pts[-1])
                    ),
                    "Extremo de bastón no coincide con diseño",
                )
            if footing_tip is not None:
                # Anclaje opuesto referencial: aceptar el ajuste nativo de hasta
                # un radio hacia el fondo, sin reducir el recubrimiento de corte.
                tip = pts[footing_tip]
                require(
                    COVER - 0.002 <= tip[2] <= p["points_m"][-1][2] + 0.002,
                    "Extremo de gancho inferior fuera de rango referencial",
                )
                rec.setdefault(stage + "_footing_tip_z_m", []).append(tip[2])
        length = sum(b["length_m"] for b in bars)
        kg = length * math.pi * dia**2 / 4 * 7850
        mass += kg
        rec[stage] = {
            "quantity": len(bars),
            "max_actual_spacing_m": max(
                b["y_m"] - a["y_m"] for a, b in zip(bars, bars[1:])
            ),
            "total_centerline_m": length,
            "estimated_kg": kg,
            "sample_bars": [bars[0], bars[-1]],
        }
    report["estimated_bastones_kg"] = round(mass, 3)
    report["estimated_steel_kg_with_bastones"] = round(
        report["estimated_steel_kg_without_bastones"] + mass, 3
    )


def footing_cover_review(snap, target):
    result = {}
    base = snap["hosts"]["zapata"]["bbox"]["min_m"][2]
    upper = snap["hosts"]["zapata"]["bbox"]["max_m"][2]
    bars = snap["rebar"]
    transverse = DIA[target["rebar"]["zapata_transversal_2"]["diameter"]]
    checks = [
        (
            "zapata_transversal_2",
            bars["zapata_transversal_2"]["bbox"]["min_m"][2] - base,
            COVER,
        ),
        (
            "zapata_longitudinal_2",
            bars["zapata_longitudinal_2"]["bbox"]["min_m"][2] - base,
            COVER + transverse,
        ),
        (
            "zapata_transversal_1",
            upper - bars["zapata_transversal_1"]["bbox"]["max_m"][2],
            COVER,
        ),
    ]
    for role, got, expected in checks:
        if abs(got - expected) > 0.002:
            result[role] = {
                "observed_m": got,
                "expected_m": expected,
                "message": "Revisar posición de capa y peralte efectivo; no modificar restricciones automáticamente.",
            }
    return result


def diagnose_constraints(report):
    """Separar pérdida de observabilidad de cambio real; no autoriza apply."""
    out = {}
    for role, reasons in report.get("constraint_issues", {}).items():
        initial = report["constraints_before"].get(role, {})
        final = report["constraints_after"].get(role, {})
        b, a = initial.get("handles", {}), final.get("handles", {})
        missing = [
            k
            for k in b
            if k in a and b[k]["current"] is not None and a[k]["current"] is None
        ]
        pref_same = set(b) == set(a) and all(
            b[k]["preferred"] == a[k]["preferred"] for k in b
        )
        trace = []
        for op in report.get("rebar_operations", []):
            if op["role"] != role:
                continue
            for stage, rec in op.get("constraints_trace", {}).items():
                h = (rec or {}).get("handles", {})
                trace.append(
                    {
                        "operation": op["operation"],
                        "stage": stage,
                        "current_count": sum(
                            v["current"] is not None for v in h.values()
                        ),
                        "preferred_count": sum(
                            v["preferred"] is not None for v in h.values()
                        ),
                        "error": (rec or {}).get("error"),
                    }
                )
        out[role] = {
            "missing_current": missing,
            "preferred_unchanged": pref_same,
            "all_current_unavailable": bool(missing)
            and all(v["current"] is None for v in a.values()),
            "operation_trace": trace,
            "blocking": True,
            "interpretation": "API no devuelve restricciones actuales; no equivale a pérdida confirmada"
            if missing and pref_same
            else "Referencia modificada o no verificable",
        }
    return out


def failure_callback(target_doc, report, args):
    fa = args.GetFailuresAccessor()
    if not fa.GetDocument().Equals(target_doc):
        return
    records = []
    for failure in fa.GetFailureMessages():
        records.append({"severity": str(failure.GetSeverity()),
                        "description": str(failure.GetDescriptionText()),
                        "ids": sorted(int(i.Value) for i in failure.GetFailingElementIds())})
    if records:
        report.setdefault("transaction_failures", []).extend(records)
    if any(r["severity"] != "Warning" for r in records):
        options = fa.GetFailureHandlingOptions()
        options.SetClearAfterRollback(True)
        fa.SetFailureHandlingOptions(options)
        args.SetProcessingResult(DB.FailureProcessingResult.ProceedWithRollBack)


def generate(wall, mode):
    require(
        doc is not None and not doc.IsFamilyDocument and not doc.IsModifiable,
        "Abra una copia local sin transacciones activas",
    )
    require(str(doc.Application.VersionNumber) == "2026", "Revit 2026 requerido")
    require(wall in TARGETS and mode in ("test", "apply"), "Modo no válido")
    target = TARGETS[wall]
    g = target["geometry"]
    L = target["module_m"]
    path = str(doc.PathName)
    stem = (
        os.path.splitext(os.path.basename(path))[0]
        .upper()
        .split(" (")[0]
        .split("(")[0]
        .strip()
    )
    require(
        stem.endswith("_GEN")
        if mode == "apply"
        else (master_name(path) or stem.endswith("_GEN")),
        "Apply interno requiere copia _GEN; test requiere un maestro válido",
    )
    start = snapshot()
    check_baseline(start)
    initial_solados = solado_baseline()
    tags = tag_targets()
    initial_warnings = warnings()
    initial_grid_b = grid_coordinate(get(GRIDS["B"]), 0)
    initial_y = grid_coordinate(get(GRIDS["1"]), 1)
    initial_back = section_at(
        side_planes(get(HOSTS["pantalla"])),
        initial_y + MASTER_GEOM["bw"] / 2,
        MASTER_GEOM["t"],
    )[0]
    initial_sheet_inventory = sheet_inventory()
    initial_viewports = viewport_baseline()
    initial_views = sorted(set(r["view_id"] for r in initial_viewports.values()))
    initial_view_names = {i: name(get(int(i))) for i in VIEWS}
    initial_sheet_ids = {eid(e) for e in collect(DB.ViewSheet)}
    initial_dims = {eid(e) for e in collect(DB.Dimension)}
    initial_rebars = {eid(e) for e in collect(Rebar)}
    require(
        initial_rebars == set(SETS.values()),
        "Maestro contiene armaduras adicionales; usar plantilla sin bastones",
    )
    initial_constraints = constraint_snapshot()
    start_width_mode = val(
        doc.GetElement(get(HOSTS["pantalla"]).GetTypeId()),
        "WALL_TYPE_WIDTH_MEASURED_AT",
        "AsInteger",
    )
    report = {
        "revision": "1.4.10",
        "wall": wall,
        "mode": mode,
        "target": target,
        "before": start,
        "source_document": path,
        "diagnostic_only": mode != "apply",
        "design_flags": target["flags"],
        "bastones_not_in_final_model": bool(target["bastones"]),
        "manual_bastones_pending": target["bastones"],
    }
    report["solado_before"] = initial_solados
    report["sheets_before"] = initial_sheet_inventory
    report["view_names_before"] = initial_view_names
    report["viewports_before"] = initial_viewports
    report["section_box_before"] = section_box_bounds(get(VIEW_ISOMETRIC))
    report["crop_before"] = {str(i): crop_bounds(get(i)) for i in documentation_targets_ids()}
    report["view_range_before"] = range_snapshot(get(VIEW_FOOTING_TOP))


    report["constraints_before"] = initial_constraints
    report["initial_dimension_ids"] = sorted(initial_dims)
    ff_tags = [
        e for e in collect(DB.IndependentTag) if 1708201 in tags.get(str(eid(e)), [])
    ]
    report["free_form_tags"] = [
        {"id": eid(e), "view_id": int(e.OwnerViewId.Value)} for e in ff_tags
    ]
    report["manual_tag_views_pending"] = sorted(
        {1691364, 1693690} - {int(e.OwnerViewId.Value) for e in ff_tags}
    )
    group = DB.TransactionGroup(doc, "Muros - " + wall)
    tx = None
    applied = False
    handler = None
    app = doc.Application
    try:
        require(group.Start() == DB.TransactionStatus.Started, "Grupo no iniciado")
        tx = DB.Transaction(doc, "Actualizar geometría y acero")
        require(tx.Start() == DB.TransactionStatus.Started, "Transacción no iniciada")
        options = tx.GetFailureHandlingOptions()
        options.SetClearAfterRollback(True)
        tx.SetFailureHandlingOptions(options)
        target_doc = doc
        callback = EventHandler[DB.Events.FailuresProcessingEventArgs](
            lambda sender, args: failure_callback(target_doc, report, args))
        app.FailuresProcessing += callback
        handler = callback
        expected_tags = tags
        no_key = g["dk"] == 0
        report["stage"] = "solado_prepare"
        planned = geometric_target(g, L, initial_back, initial_y, not no_key)
        solado_keep = prepare_solados(planned, initial_solados["elements"], report)
        if no_key:
            report["stage"] = "delete_key"
            expected_tags = deletion_probe(report, tags)
            report["after_delete"] = snapshot(True)
        report["stage"] = "footing_thickness"
        resize_footing(g, report)
        report["stage"] = "height"
        set_level("Pantalla", g["t"] + g["Hp"])
        report["after_height"] = snapshot(no_key)
        if mode in ("test", "apply"):
            report["stage"] = "taper"
            w = get(HOSTS["pantalla"])
            y = grid_coordinate(get(GRIDS["1"]), 1)
            planes = resize_screen(g, report, initial_back, y, L)
            w = get(HOSTS["pantalla"])
            l, r = section_at(planes, y + L / 2, g["t"])
            lt, rt = section_at(planes, y + L / 2, g["t"] + g["Hp"])
            report["section"] = {
                "base_x_m": [l, r],
                "top_x_m": [lt, rt],
                "planes": planes,
                "observed_base_width_m": r - l,
                "observed_top_width_m": rt - lt,
            }
            report["after_taper"] = snapshot(no_key)
            check(r - l, g["bf1"], "Espesor base visible")
            check(rt - lt, g["bf2"], "Espesor superior")
            check(l, lt, "Trasdós vertical")
            check(l, initial_back, "Trasdós fijo respecto al maestro")
            # Use measured left face as reference, rather than assuming centerline is unchanged.
            exp = geometric_target(g, L, l, y, not no_key)
            report["expected_geometry"] = exp
            report["stage"] = "grids_and_key"
            move_grid("A", 0, exp["zapata"]["min_m"][0])
            move_grid("C", 0, exp["zapata"]["max_m"][0])
            move_grid("2", 1, y + L)
            if not no_key:
                set_level("Dentellón", -g["dk"])
                resize_key(g, report, l)
            snap = snapshot(no_key)
            report["after_geometry"] = snap
            # Wall bbox can contain hidden joined portion: validate net volume and actual faces, not gross x bbox.
            check(
                snap["hosts"]["pantalla"]["volume_m3"],
                exp["pantalla"]["volume"],
                "Pantalla volumen",
                0.002,
            )
            validate_geometry(snap, {k: v for k, v in exp.items() if k != "pantalla"})
            report["constraints_after_geometry"] = constraint_snapshot()
            report["stage"] = "rebar"
            set_rebar(target, report)
            snap = snapshot(no_key)
            report["after_rebar"] = snap
            report["constraints_after_rebar"] = constraint_snapshot()
            report["estimated_steel_kg_without_bastones"] = validate_steel(
                snap, target, exp, start
            )
            report["stage"] = "centerlines"
            centerlines(g, side_planes(w), report)
            report["footing_cover_issues_precommit"] = footing_cover_review(
                snap, target
            )
            report["stage"] = "bastones"
            create_bastones(target, exp, report)
            report["stage"] = "solado"
            solado_ids = update_solados(exp, report, initial_solados["elements"], solado_keep)
            report["stage"] = "documentation"
            rename_documentation(wall, report)
            doc.Regenerate()
            update_documentation(dict(exp, solados=report["solado_expected"]), g, report)
            report["constraints_precommit"] = constraint_snapshot()
        report["stage"] = "commit"
        require(
            tx.Commit() == DB.TransactionStatus.Committed,
            "No se confirmó transacción de ensayo",
        )
        report["after"] = snapshot(no_key)
        report["lost_dimension_ids"] = sorted(
            initial_dims - {eid(e) for e in collect(DB.Dimension)}
        )
        # Solo pérdidas dependientes de la eliminación del dentellón; nunca se borran cotas explícitamente.
        allowed_lost = set(report.get("deleted_ids", [])) | set(report.get("solado_deleted_ids", []))
        report["unexpected_lost_dimension_ids"] = sorted(
            set(report["lost_dimension_ids"]) - allowed_lost
        )
        # Dimensions can be restored manually. Record losses without blocking.
        if mode in ("test", "apply"):
            post = report["after"]
            report["solado_after"] = validate_solados(solado_ids, report["solado_expected"])
            report["solado_schedule_issues"] = solado_schedule_review(solado_ids)
            check(
                post["hosts"]["pantalla"]["volume_m3"],
                exp["pantalla"]["volume"],
                "Pantalla volumen post-commit",
                0.002,
            )
            validate_geometry(post, {k: v for k, v in exp.items() if k != "pantalla"})
            report["estimated_steel_kg_without_bastones"] = validate_steel(
                post, target, exp, start
            )
            pp = side_planes(get(HOSTS["pantalla"]))
            pb = section_at(pp, y + L / 2, g["t"])
            pt = section_at(pp, y + L / 2, g["t"] + g["Hp"])
            for a, b in zip(pb, (l, r)):
                check(a, b, "Cara base post-commit")
            for a, b in zip(pt, (lt, rt)):
                check(a, b, "Cara superior post-commit")
            check(
                grid_coordinate(get(GRIDS["B"]), 0),
                initial_grid_b,
                "Grilla B fija post-commit",
            )
            require(sheet_inventory() == report["sheets_expected"],
                    "Inventario de láminas incorrecto después de commit")

            report["centerlines_precommit"] = report.pop("centerlines", {})
            centerlines(g, pp, report)
            validate_bastones(report, target, exp, "postcommit")
            review_documentation(report)
            report["footing_cover_issues"] = footing_cover_review(post, target)
            report["bastones_interferences"] = baston_interferences(
                report["bastones_created"]
            )
            if report["bastones_interferences"]:
                report["bastones_interference_review"] = (
                    "Interferencias estimadas no bloquean RVT para revisión. Corregir o verificar manualmente antes de emitir planos constructivos."
                )
        report["constraints_after"] = constraint_snapshot()
        report["constraint_activations"] = {}
        report["constraint_issues"] = compare_constraints(
            initial_constraints,
            report["constraints_after"],
            no_key,
            report["constraint_activations"],
        )
        report["constraint_diagnostics"] = diagnose_constraints(report)
        report["new_warnings"] = [
            {"description": a, "ids": list(b)}
            for a, b in sorted(warnings() - initial_warnings)
        ]
        current_tags = tag_targets()
        report["tags_preserved"] = current_tags == expected_tags
        report["views_preserved"] = (
            report.get("placed_views_after", []) == initial_views
            and sheet_inventory() == report["sheets_expected"]
            and {eid(e) for e in collect(DB.ViewSheet)} == initial_sheet_ids
        )

        report["tag_changes"] = annotation_changes(expected_tags, current_tags)
        require(report["views_preserved"], "Se perdieron vistas o láminas protegidas")
        centerline_issues = {
            k: v.get("error") or v.get("review")
            for k, v in report.get("centerlines", {}).items()
            if v.get("review") or v.get("error")
        }
        report["centerline_issues"] = centerline_issues
        report["review_reasons"] = [
            k
            for k in (
                "new_warnings",
                "lost_dimension_ids",
                "tag_changes",
                "design_flags",
                "manual_bastones_pending",
                "bastones_anchor_review",
                "manual_tag_views_pending",
                "centerline_issues",
                "constraint_issues",
                "footing_cover_issues",
                "bastones_interferences",
                "view_adjustment_issues",
                "viewport_overlaps",
                "solado_schedule_issues",
                "solado_dimensions_to_review",
            )
            if report.get(k)
        ]
        report["status"] = ("REVIEW_" if report["review_reasons"] else "OK_") + (
            "APPLY" if mode == "apply" else "TEST"
        )
        if mode == "apply":
            require(
                not centerline_issues
                and not report["new_warnings"]
                and not report["constraint_issues"]
                and not report.get("footing_cover_issues"),
                "Validación técnica requiere revisión; no se conserva el modelo: "
                + str(report["review_reasons"]),
            )
            report["stage"] = "assimilate"
            require(
                group.Assimilate() == DB.TransactionStatus.Committed,
                "No se consolidó el grupo",
            )
            applied = True
        report["stage"] = "finalization"
    except Exception:
        report["status"] = "ERROR"
        report["traceback"] = traceback.format_exc()
        if tx is not None and tx.GetStatus() == DB.TransactionStatus.Started:
            tx.RollBack()
    finally:
        if handler is not None:
            app.FailuresProcessing -= handler
        if group.GetStatus() == DB.TransactionStatus.Started:
            group.RollBack()
        report["changes_applied"] = applied
        if applied:
            report["state_restored"] = False
        else:
            try:
                report["state_restored"] = (
                    snapshot() == start
                    and solado_baseline() == initial_solados
                    and constraint_snapshot() == initial_constraints
                    and tag_targets() == tags
                    and sheet_inventory() == initial_sheet_inventory
                    and {i: name(get(int(i))) for i in VIEWS} == initial_view_names
                    and initial_dims == {eid(e) for e in collect(DB.Dimension)}
                    and initial_rebars == {eid(e) for e in collect(Rebar)}
                    and start_width_mode
                    == val(
                        doc.GetElement(get(HOSTS["pantalla"]).GetTypeId()),
                        "WALL_TYPE_WIDTH_MEASURED_AT",
                        "AsInteger",
                    )
                )
            except Exception:
                report["state_restored"] = False
            if report.get("viewports_before"):
                try:
                    report["viewports_restored"] = (
                        viewport_baseline() == initial_viewports
                    )
                    if "section_box_before" in report:
                        report["section_box_restored"] = (
                            section_box_bounds(get(VIEW_ISOMETRIC))
                            == report["section_box_before"]
                        )
                        report["state_restored"] = (
                            report["state_restored"] and report["section_box_restored"]
                        )
                    report["state_restored"] = (
                        report["state_restored"]
                        and report["viewports_restored"]
                        and {str(i): crop_bounds(get(i)) for i in documentation_targets_ids()} == report["crop_before"]
                        and range_snapshot(get(VIEW_FOOTING_TOP)) == report["view_range_before"]
                        and {eid(e) for e in collect(DB.ViewSheet)} == initial_sheet_ids
                    )
                except Exception as ex:
                    report["viewport_restore_check_error"] = str(ex)
                    report["state_restored"] = False
            report["state_restored"] = (
                report["state_restored"]
                and {eid(e) for e in collect(DB.ViewSheet)} == initial_sheet_ids
            )
            if not report["state_restored"]:
                report["status"] = "ERROR_RESTORE"
    report["saved_by_script"] = False
    return report


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def apply_models(walls, folder):
    global doc
    master = doc
    source = str(master.PathName)
    require(
        os.path.isfile(source) and source.lower().endswith(".rvt"),
        "Maestro local RVT requerido",
    )
    require(
        not master.IsWorkshared and not master.IsLinked and not master.IsFamilyDocument,
        "Solo RVT local no compartido",
    )
    require(
        not master.IsModifiable and not master.IsModified,
        "Guarde y reabra el maestro antes de generar",
    )
    stem = (
        os.path.splitext(os.path.basename(source))[0]
        .upper()
        .split(" (")[0]
        .split("(")[0]
        .strip()
    )
    require(
        master_name(source),
        "Abra un maestro válido mediante uv run revit",
    )
    start = snapshot()
    check_baseline(start)
    initial_solados = solado_baseline()
    initial_tags = tag_targets()
    master_sheets = sheet_inventory()
    master_viewports = viewport_baseline()
    initial_hash = digest(source)
    staging = os.path.join(folder, "_staging")
    os.mkdir(staging)
    result = {
        "revision": "1.4.10",
        "source": source,
        "folder": folder,
        "results": [],
        "master_hash_before": initial_hash,
    }
    for wall in walls:
        wall_folder = os.path.join(folder, wall)
        os.makedirs(wall_folder, exist_ok=False)
        copy_path = os.path.join(staging, wall + "_GEN.rvt")
        final_path = os.path.join(wall_folder, wall + ".rvt")
        opened = None
        saved = False
        closed = False
        rec = {
            "wall": wall,
            "status": "ERROR",
            "stage": "copy",
            "saved_by_script": False,
        }
        try:
            shutil.copyfile(source, copy_path)
            rec["stage"] = "open"
            opened = master.Application.OpenDocumentFile(copy_path)
            require(opened is not None and opened.IsValidObject, "No se abrió la copia")
            require(
                str(opened.PathName).lower() == copy_path.lower(),
                "Documento abierto no corresponde a la copia",
            )
            doc = opened
            rec["stage"] = "generate"
            rec = generate(wall, "apply")
            if rec["status"] in ("OK_APPLY", "REVIEW_APPLY") and rec["changes_applied"]:
                rec["stage"] = "save"
                require(not os.path.exists(final_path), "Destino ya existe")
                options = DB.SaveAsOptions()
                options.OverwriteExistingFile = False
                options.MaximumBackups = 1
                try:
                    doc.SaveAs(final_path, options)
                finally:
                    options.Dispose()
                saved = os.path.isfile(final_path)
                require(saved, "No se encontró RVT guardado")
                rec["saved_by_script"] = True
                rec["output_rvt"] = final_path
                rec["stage"] = "saved"
        except Exception:
            rec["status"] = "ERROR"
            rec["batch_traceback"] = traceback.format_exc()
        finally:
            doc = master
            if opened is not None:
                try:
                    closed = bool(opened.Close(False))
                except Exception:
                    rec["close_traceback"] = traceback.format_exc()
            else:
                closed = True
            rec["copy_closed"] = closed
            if not closed:
                rec["status"] = "ERROR_CLOSE"
            if closed and os.path.exists(copy_path):
                try:
                    os.remove(copy_path)
                except OSError:
                    pass
            # If SaveAs raised after producing a file, quarantine rather than reporting success.
            if os.path.exists(final_path) and not rec.get("saved_by_script"):
                rec["unverified_output"] = final_path
                if closed:
                    quarantine = os.path.join(staging, wall + "_UNVERIFIED.rvt")
                    try:
                        os.rename(final_path, quarantine)
                        rec["unverified_output"] = quarantine
                    except OSError:
                        pass
            if rec.get("saved_by_script") and closed:
                rec["stage"] = "finalization"
            report_path = write_report(rec, wall, wall_folder)
            result["results"].append(
                {
                    "wall": wall,
                    "status": rec["status"],
                    "stage": rec["stage"],
                    "saved": rec.get("saved_by_script", False),
                    "closed": closed,
                    "report": report_path,
                    "rvt": rec.get("output_rvt"),
                    "review_reasons": rec.get("review_reasons", []),
                }
            )
        if not closed:
            break
    try:
        result["master_hash_after"] = digest(source)
        result["master_unchanged"] = (
            result["master_hash_after"] == initial_hash
            and snapshot() == start
            and solado_baseline() == initial_solados
            and tag_targets() == initial_tags
            and sheet_inventory() == master_sheets
            and viewport_baseline() == master_viewports
        )
    except Exception:
        result["master_unchanged"] = False
        result["master_check_error"] = traceback.format_exc()
    complete = (
        result["master_unchanged"]
        and len(result["results"]) == len(walls)
        and all(
            x["saved"] and x["closed"] and x["status"] in ("OK_APPLY", "REVIEW_APPLY")
            for x in result["results"]
        )
    )
    result["status"] = (
        (
            "REVIEW_BATCH"
            if any(x["status"] == "REVIEW_APPLY" for x in result["results"])
            else "OK_BATCH"
        )
        if complete
        else "INCOMPLETE_BATCH"
    )
    result["complete"] = complete
    result["generated_count"] = sum(
        1 for x in result["results"] if x["saved"] and x["closed"]
    )
    try:
        os.rmdir(staging)
    except OSError:
        pass
    return result


def parse_command(command):
    parts = [x.strip() for x in str(command).split("|")]
    require(
        len(parts) == 2 and all(parts),
        "Formato requerido: MURO|test, MURO|apply, BATCH|test o BATCH|apply",
    )
    wall, mode = parts[0].upper(), parts[1].lower()
    require(mode in ("test", "apply"), "Modo no válido: use test o apply")
    require(wall == "BATCH" or wall in TARGETS, "Muro no encontrado en Excel: " + wall)
    return wall, mode


def test_models(walls, folder):
    results = []
    for w in walls:
        wall_folder = os.path.join(folder, w)
        os.makedirs(wall_folder, exist_ok=False)
        # generate comprueba la restauración del maestro; detener si no está garantizada.
        try:
            report = generate(w, "test")
        except Exception:
            report = {
                "revision": "1.4.10",
                "wall": w,
                "mode": "test",
                "status": "ERROR",
                "stage": "preflight",
                "state_restored": False,
                "traceback": traceback.format_exc(),
            }
        results.append(
            {
                "wall": w,
                "status": report["status"],
                "state_restored": report["state_restored"],
                "report": write_report(report, w, wall_folder),
                "review_reasons": report.get("review_reasons", []),
            }
        )
        if not report["state_restored"]:
            break
    complete = len(results) == len(walls) and all(
        r["state_restored"] and r["status"] in ("OK_TEST", "REVIEW_TEST")
        for r in results
    )
    status = (
        (
            "REVIEW_BATCH_TEST"
            if any(r["status"] == "REVIEW_TEST" for r in results)
            else "OK_BATCH_TEST"
        )
        if complete
        else "INCOMPLETE_BATCH"
    )
    return {
        "revision": "1.4.10",
        "mode": "test",
        "folder": folder,
        "status": status,
        "complete": complete,
        "results": results,
    }


def main():
    global RUN_FOLDER
    RUN_FOLDER = None
    expected_master = globals().get("LAUNCH_EXPECTED_MASTER")
    if expected_master:
        require(doc is not None and bool(doc.PathName) and
                Path(str(doc.PathName)).resolve() == Path(expected_master).resolve(),
                "Active el maestro indicado por uv run revit: " + expected_master)
    load_targets()
    wall, mode = parse_command(IN[0])
    require(
        master_name(str(doc.PathName)),
        "Abra un maestro válido mediante uv run revit",
    )
    folder = new_run_folder(mode)
    walls = list(TARGETS) if wall == "BATCH" else [wall]
    # Nunca aplicar sobre el maestro activo, incluso si se selecciona un único muro.
    result = (
        apply_models(walls, folder) if mode == "apply" else test_models(walls, folder)
    )
    result["selection"] = wall
    result["mode"] = mode
    if wall != "BATCH":
        first = result["results"][0]
        result["status"] = (
            first["status"] if mode == "test" or result["complete"] else "ERROR"
        )
    return write_summary(result, folder)


try:
    OUT = main()
except Exception:
    OUT = {
        "revision": "1.4.10",
        "status": "ERROR",
        "stage": "preflight",
        "traceback": traceback.format_exc(),
    }
    try:
        OUT["report"] = write_report(
            OUT.copy(), str(IN[0]).split("|")[0].strip().upper()
        )
    except Exception:
        pass

# Resultado correlacionado con el grafo temporal creado por el lanzador uv.
# No se usa en el grafo habitual. Escritura atómica para --wait.
if globals().get("LAUNCH_RESULT_PATH"):
    try:
        result_path = Path(LAUNCH_RESULT_PATH)
        tmp_path = result_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(OUT, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(str(tmp_path), str(result_path))
    except Exception:
        OUT["launch_result_error"] = traceback.format_exc()
