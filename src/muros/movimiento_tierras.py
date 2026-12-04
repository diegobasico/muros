"""Exporta las listas nativas de corte y relleno de un DWG a dos CSV para Excel."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import shutil
import subprocess
import sys
import tempfile
import time

from .civil3d import ROOT, resolve_aec_base, compiler_errors, trusted_project_path, core_command, console_text

# Exact headers of Metrado_Corte / Metrado_Relleno (A:K).
HEADERS = ('Muro', 'Station', 'Cut Area (Sq.m.)', 'Cut Volume (Cu.m.)',
           'Reusable Volume (Cu.m.)', 'Fill Area (Sq.m.)', 'Fill Volume (Cu.m.)',
           'Cum. Cut Vol. (Cu.m.)', 'Cum. Reusable Vol. (Cu.m.)',
           'Cum. Fill Vol. (Cu.m.)', 'Cum. Net Vol. (Cu.m.)')
KINDS = ('corte', 'relleno')


# CrossSect attributes, in the exact order of the Excel report columns.
FIELDS = ('areaCut', 'volumeCut', 'volumeUsable', 'areaFill', 'volumeFill',
          'cumVolumeCut', 'cumVolumeUsable', 'cumVolumeFill', 'massHaul')


def native_number(node, field):
    raw = node.get(field)
    if raw is None or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?', raw):
        raise ValueError(f'{node.tag}: atributo numérico inválido {field}={raw!r}')
    value = Decimal(raw)
    if not value.is_finite():
        raise ValueError(f'{node.tag}: {field} no finito')
    return value


def station_label(s):
    # Round only the exported label, before splitting kilometers (handles carry).
    rounded = s.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    km = int(rounded // 1000)
    part = rounded - km*1000
    return f'{km}+{part:07.3f}'


def read_report(path, kind, stations, wall, alignment=None):
    # Autodesk XML is the source of truth. Do not execute embedded stylesheets.
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError(f'{path.name}: XML inválido: {exc}') from exc
    if root.tag != 'AeccEarthworkXML':
        raise ValueError(f'{path.name}: no es un AeccEarthworkXML.')
    for tag, unit in [('Distance', 'meter'), ('Station', 'meter'),
                      ('Area', 'square meter'), ('Volume', 'cubic meter')]:
        node = root.find(f'./Settings/{tag}')
        if node is None or node.get('unit') != unit:
            raise ValueError(f'{path.name}: unidad métrica requerida: {tag}={unit}.')
    alignments = root.findall('Alignment')
    if len(alignments) != 1 or (alignment is not None and alignments[0].get('name') != alignment):
        raise ValueError(f'{path.name}: alineamiento no coincide con el manifiesto.')
    groups = alignments[0].findall('CrossSects')
    if len(groups) != 1 or groups[0].get('name') != wall:
        raise ValueError(f'{path.name}: grupo no coincide con {wall}.')
    group = groups[0]
    mats = group.findall('./MaterialList/Material')
    expected = {'corte': 'Cut', 'relleno': 'Fill'}[kind]
    if len(mats) != 1 or mats[0].get('quantityType') != expected:
        raise ValueError(f'{path.name}: tipo de material no coincide con {expected}.')
    rows = []
    for section in group.findall('CrossSect'):
        s = native_number(section, 'sta')
        eq = native_number(section, 'staEq')
        if abs(s-eq) > Decimal('0.0000001') or s < 0:
            raise ValueError(f'{path.name}: ecuación de estación o progresiva negativa no admitida; revise {s}.')
        values = [native_number(section, f) for f in FIELDS]
        if any(v < 0 for v in values[:-1]):
            raise ValueError(f'{path.name}: área/volumen negativo en {s}')
        opposite = (3, 4, 7) if kind == 'corte' else (0, 1, 2, 5, 6)
        if any(values[i] != 0 for i in opposite):
            raise ValueError(f'{path.name}: valores del tipo contrario en {s}')
        # massHaul is the native net reusable balance, not total cut minus fill.
        if abs(values[8] - (values[6]-values[7])) > Decimal('0.000001'):
            raise ValueError(f'{path.name}: acumulado neto inconsistente en {s}')
        if rows:
            prev_s, prev = rows[-1]
            if s <= prev_s:
                raise ValueError(f'{path.name}: progresivas no crecientes')
            for inc, cum in ((1, 5), (2, 6), (4, 7)):
                if abs(values[cum] - prev[cum] - values[inc]) > Decimal('0.000001'):
                    raise ValueError(f'{path.name}: acumulados inconsistentes en {s}')
        elif any(values[i] != 0 for i in (1, 2, 4, 5, 6, 7, 8)):
            raise ValueError(f'{path.name}: el primer intervalo/acumulado no es cero')
        rows.append((s, values))
    if len(rows) != len(stations) or len(rows) < 2:
        raise ValueError(f'{path.name}: {len(rows)} filas; {len(stations)} Sample Lines esperadas.')
    for (s, _), native in zip(rows, stations):
        if abs(s - Decimal(str(native))) > Decimal('0.0000001'):
            raise ValueError(f'{path.name}: progresiva {s} no coincide con Sample Line {native}.')
    return rows


def group_identity(report):
    return (report.get('alignment'), report['muro'])


def validate_coverage(result):
    if not result.get('ok'):
        raise ValueError(result.get('error', 'Civil 3D no confirmó la exportación.'))
    reports = result['reports']
    if not reports:
        raise ValueError('No hay reportes para consolidar.')
    if 'expected_groups' in result:
        expected = [group_identity(g) for g in result['expected_groups']]
        if len(expected) != len(set(expected)):
            raise ValueError('Inventario de grupos duplicado.')
        actual = {group_identity(r) for r in reports}
        if set(expected) != actual:
            raise ValueError(f'Cobertura del inventario incorrecta: faltantes {set(expected)-actual}; adicionales {actual-set(expected)}.')


def group_labels(reports):
    """Keep old labels when unique; qualify repeated names by alignment."""
    identities = list(dict.fromkeys(group_identity(r) for r in reports))
    counts = {}
    for axis, name in identities:
        counts[name.casefold()] = counts.get(name.casefold(), 0) + 1
    labels = {}
    used = set()
    for axis, name in identities:
        label = f'{axis} / {name}' if counts[name.casefold()] > 1 else name
        if not name.strip() or not label.strip() or label.lstrip().startswith(('=', '+', '-', '@')):
            raise ValueError(f'Nombre de grupo no seguro para Excel: {label!r}')
        if label.casefold() in used:
            raise ValueError(f'Identificadores de grupos ambiguos: {label!r}; use --alignment.')
        used.add(label.casefold())
        labels[(axis, name)] = label
    return labels


def consolidate(out, result):
    """Validate all discovered reports before publishing either CSV."""
    validate_coverage(result)
    by_kind = {k: [] for k in KINDS}
    by_group = {}
    labels = group_labels(result['reports'])
    totals = {}
    warnings = list(result.get('warnings', []))
    for report in result['reports']:
        identity = group_identity(report)
        axis, wall = identity
        label, kind = labels[identity], report['tipo']
        if kind not in KINDS:
            raise ValueError(f'Tipo desconocido: {kind}')
        group = by_group.setdefault(identity, {})
        if kind in group:
            raise ValueError(f'{label}: reporte duplicado de {kind}.')
        path = (out/report['xml']).resolve()
        if not path.is_relative_to(out.resolve()):
            raise ValueError('Ruta de reporte fuera de output.')
        rows = read_report(path, kind, report['stations'], wall, axis)
        group[kind] = [s for s, _ in rows]
        station_labels = [station_label(s) for s, _ in rows]
        if len(set(station_labels)) != len(station_labels):
            raise ValueError(f'{label}: progresivas distintas coinciden al redondear a tres decimales.')
        by_kind[kind].extend([label, station_label(s), *[format(v, 'f') for v in values]]
                             for s, values in rows)
        total = rows[-1][1][5 if kind == 'corte' else 7]
        totals.setdefault(label, {})[kind] = str(total)
        if total == 0:
            warnings.append(f'{label}: volumen {kind} = 0; comprobar que sea esperado.')
        if report.get('curve_correction'):
            warnings.append(f'{label}: Curve Tolerance activa en {kind}; Excel AEA sobre eje puede diferir.')
    for identity, pair in by_group.items():
        if set(pair) != set(KINDS) or pair['corte'] != pair['relleno']:
            raise ValueError(f'{labels[identity]}: faltan reportes o las progresivas de corte y relleno difieren.')
    # Per-run output is unique. Keep diagnostics if write fails, never publish a partial pair.
    try:
        for kind, rows in by_kind.items():
            with (out/f'{kind}.csv.tmp').open('w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(HEADERS)
                writer.writerows(rows)
        for kind in KINDS:
            (out/f'{kind}.csv.tmp').replace(out/f'{kind}.csv')
    except OSError:
        for kind in KINDS:
            (out/f'{kind}.csv').unlink(missing_ok=True)
            (out/f'{kind}.csv.tmp').unlink(missing_ok=True)
        raise
    return {'muros': totals, 'filas': {k: len(v) for k, v in by_kind.items()},
            'advertencias': warnings, 'grupos_omitidos': result.get('ignored_groups', []),
            'corredores': result.get('corridors', []),
            'grupos': [{'muro': name, 'alignment': axis, 'etiqueta_csv': label}
                       for (axis, name), label in labels.items()]}


def publish(out, result):
    summary = consolidate(out, result)
    (out/'resumen.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding='utf-8')
    for wall, v in summary['muros'].items():
        print(f'{wall}: corte {Decimal(v["corte"]):.2f} m³; relleno bruto {Decimal(v["relleno"]):.2f} m³')
    for msg in summary['advertencias']:
        print('ADVERTENCIA: '+msg)
    if summary['grupos_omitidos']:
        print('Grupos omitidos: '+', '.join(summary['grupos_omitidos']))
    print(f'CSV: {out/"corte.csv"}\nCSV: {out/"relleno.csv"}')
    return summary


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def select_dwg():
    """Select a DWG with the native file dialog; None means cancellation."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as e:
        raise ValueError('Tkinter no está disponible; indique la ruta DWG como argumento.') from e
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        path = filedialog.askopenfilename(
            parent=root,
            title='Seleccionar dibujo de Civil 3D',
            initialdir=str(Path.cwd()),
            filetypes=[('Dibujo de AutoCAD', '*.dwg')],
        )
        return Path(path) if path else None
    except tk.TclError as e:
        raise ValueError('No se pudo abrir el selector de archivos; indique la ruta DWG como argumento.') from e
    finally:
        if root is not None:
            root.destroy()


def cli():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('dwg', nargs='?', type=Path, help='DWG guardado; si se omite, abre un selector de archivos.')
    ap.add_argument('--group', '--wall', dest='wall', help='Exportar solo este Sample Line Group (nombre exacto).')
    ap.add_argument('--alignment', help='Limitar a un alineamiento.')
    ap.add_argument('--from-reports', type=Path, help='Consolidar una ejecución XML existente sin iniciar Civil 3D.')
    ap.add_argument('--acad-dir', type=Path, default=Path(os.environ.get('ProgramFiles', r'C:\Program Files'))/'Autodesk'/'AutoCAD 2026')
    ap.add_argument('--framework', choices=('net10.0-windows', 'net8.0-windows'), default='net10.0-windows')
    ap.add_argument('--aec-base', type=Path)
    ap.add_argument('--profile', default='<<C3D_Metric>>')
    ap.add_argument('--language', default='en-US')
    ap.add_argument('--gui', action='store_true', help='Depurar en Civil 3D gráfico; usa copia temporal.')
    ap.add_argument('--timeout', type=int, default=600)
    args = ap.parse_args()
    out = None
    work = None
    try:
        if args.from_reports is not None:
            if args.dwg is not None or args.wall or args.alignment or args.gui:
                raise ValueError('--from-reports no se combina con DWG ni filtros de extracción.')
            out = args.from_reports.resolve()
            if any((out/f'{k}.csv').exists() for k in KINDS):
                raise ValueError('Ya existen CSV en esa carpeta; use una copia sin los CSV anteriores.')
            result = json.loads((out/'resultado.json').read_text(encoding='utf-8-sig'))
            publish(out, result)
            return 0
        selected = args.dwg if args.dwg is not None else select_dwg()
        if selected is None:
            print('Selección cancelada. No se realizó la exportación.')
            return 0
        source = selected.resolve()
        if not source.is_file() or source.suffix.lower() != '.dwg':
            raise ValueError(f'DWG no válido: {source}')
        if os.name != 'nt':
            raise ValueError('Se requiere Windows y Civil 3D 2026.')
        if args.timeout <= 0:
            raise ValueError('--timeout debe ser positivo.')
        acad = args.acad_dir.resolve()
        exe = acad/('acad.exe' if args.gui else 'accoreconsole.exe')
        if not exe.is_file() or not shutil.which('dotnet'):
            raise ValueError(f'No se encontró {exe} o el SDK dotnet.')
        aec = resolve_aec_base(acad, args.aec_base)
        out = ROOT/'output/movimiento-tierras'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        out.mkdir(parents=True)
        print(f'Resultados: {out}\nTRUSTEDPATHS requerido: {trusted_project_path()}', flush=True)
        # Isolate the source; never open the actual DWG in Autodesk from this command.
        source_hash = sha(source)
        work = Path(tempfile.mkdtemp(prefix='muros-metrado-'))/'trabajo.dwg'
        shutil.copy2(source, work)
        if sha(work) != source_hash or sha(source) != source_hash:
            raise ValueError('El dibujo cambió durante la copia; guarde y vuelva a ejecutar.')
        job = out/'metrado.json'
        job.write_text(json.dumps({'source_dwg': str(source), 'source_sha256': source_hash,
                                   'working_dwg': str(work),
                                   'alignment': args.alignment, 'wall': args.wall},
                                  indent=2, ensure_ascii=False), encoding='utf-8')
        plugin = out/'plugin'
        build = ['dotnet', 'build', str(ROOT/'src/civil3d/Muros.Civil3D.csproj'), '-c', 'Release', '-o', str(plugin),
                 f'-p:AcadDir={acad}', f'-p:AecBasePath={aec}', f'-p:TargetFramework={args.framework}',
                 f'-p:MurosHeadless={str(not args.gui).lower()}']
        build_log = out/'build.log'
        with build_log.open('w', encoding='utf-8') as f:
            code = subprocess.run(build, stdout=f, stderr=subprocess.STDOUT, check=False).returncode
        if code:
            raise ValueError(f'Compilación fallida ({code}):\n'+compiler_errors(build_log))
        dll = plugin/'Muros.Civil3D.dll'
        if not dll.is_file():
            raise ValueError('No se generó la DLL.')
        script = out/'exportar.scr'
        lines = ['(progn (princ "\\nTRUSTEDPATHS: ") (princ (getvar "TRUSTEDPATHS")) (princ "\\nSECURELOAD: ") (princ (getvar "SECURELOAD")) (princ))',
                 '_.NETLOAD', f'"{dll}"', 'MUROSMOVIMIENTOTIERRAS', str(job)]
        if not args.gui:
            lines.append('(if (/= (getvar "DBMOD") 0) (command "_.QUIT" "_N") (command "_.QUIT"))')
        script.write_text('\n'.join(lines)+'\n', encoding='utf-8')
        status = out/'resultado.json'
        if args.gui:
            cmd = [str(exe), str(work), '/product', 'C3D', '/p', args.profile, '/b', str(script)]
            (out/'launch.json').write_text(json.dumps(cmd, indent=2, ensure_ascii=False), encoding='utf-8')
            subprocess.Popen(cmd, cwd=str(out))
            deadline = time.monotonic()+args.timeout
            while not status.exists() and time.monotonic() < deadline:
                time.sleep(1)
        else:
            cmd = core_command(acad, work, script, args.profile, args.language)
            (out/'launch.json').write_text(json.dumps(cmd, indent=2, ensure_ascii=False), encoding='utf-8')
            log = out/'coreconsole.log'
            print(f'Core Console: {log}', flush=True)
            with log.open('wb') as f:
                p = subprocess.run(cmd, cwd=str(out), stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                   timeout=args.timeout, check=False, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if p.returncode:
                raise ValueError(f'Core Console terminó con código {p.returncode}.')
        if not status.is_file():
            raise ValueError('No se produjo resultado.json; compruebe NETLOAD y el registro.')
        if sha(source) != source_hash:
            raise ValueError('El DWG de origen cambió durante la ejecución. No se publicarán los CSV.')
        result = json.loads(status.read_text(encoding='utf-8-sig'))
        validate_coverage(result)
        publish(out, result)
        if not args.gui:
            shutil.rmtree(work.parent, ignore_errors=True)
        else:
            print(f'Copia temporal: {work}; elimínela tras cerrar Civil 3D sin guardar.')
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        if out:
            print(f'Diagnóstico: {out}', file=sys.stderr)
            log = out/'coreconsole.log'
            if log.exists():
                print('\n'.join(console_text(log).splitlines()[-30:]), file=sys.stderr)
        if work:
            print(f'Copia temporal conservada: {work}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(cli())
