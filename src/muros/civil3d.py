"""Genera ensamblajes Civil 3D 2026 a partir del CSV de optimización y un DWG maestro."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / 'output/optimizer/resumen_DE.csv'
TEMPLATE = ROOT / 'templates/civil3d/plantilla.dwg'
GEOM = ('Hp', 'bp', 'bh', 'bf1', 'bf2', 't', 'bk', 'dk', 'B')
OFFSET, SOLADO, HOLGURA, SARDINEL, PUNTERA = 3.30, .10, .50, .15, .50
PLATAFORMA_IZQ = 3.30
TALUD_PROY_HV = 2.0  # Solo envolvente nominal; la pendiente nativa se conserva del DWG.
MASTER = 'muro'
STYLE = 'Muros'


def clean(v):
    return round(v, 9)


def area(pts):
    return abs(sum(x*v-u*z for (x,z),(u,v) in zip(pts, pts[1:]))) / 2


def build_wall(name, g):
    h,p,b,f,ft,t,k,d,B = (g[key] for key in GEOM)
    if not all(math.isfinite(v) for v in g.values()):
        raise ValueError(f'{name}: dimensiones no finitas')
    if min(h,b,f,ft,t) <= 0 or min(p,k,d) < 0 or (k == 0) != (d == 0) or k > f+p:
        raise ValueError(f'{name}: dimensiones incompatibles')
    if not math.isclose(B,b+f+p,abs_tol=1e-7) or ft < SARDINEL:
        raise ValueError(f'{name}: ancho de zapata o sardinel incompatible')
    x=OFFSET; z=-h; bottom=z-t; D=bottom-SOLADO
    left=x-b-HOLGURA; right=x+f+p+HOLGURA
    exc=[(left,D),(right,D)]
    if d:
        exc=[(left,D),(x-d,D),(x,D-d),(x+k,D-d),(x+k+d,D),(right,D)]
    # Eliminar vértices coincidentes, pero no permitir retroceso en la excavación.
    exc=[v for i,v in enumerate(exc) if i==0 or math.dist(v,exc[i-1])>1e-8]
    if any(v[0]<=u[0]+1e-8 for u,v in zip(exc,exc[1:])):
        raise ValueError(f'{name}: el dentellón excede el fondo general; revisar taludes')
    screen=[(x,z),(x,SARDINEL),(x+SARDINEL,SARDINEL),(x+SARDINEL,0),(x+ft,0),(x+f,z),(x,z)]
    base=[(x,z),(x-b,z),(x-b,bottom),(x,bottom)]
    if d:
        base += [(x,bottom-d),(x+k,bottom-d),(x+k,bottom)]
    base += [(x+f+p,bottom),(x+f+p,z),(x,z)]
    if not d:
        base=[(x,z),(x-b,z),(x-b,bottom),(x+f+p,bottom),(x+f+p,z),(x,z)]
    parts=[]
    def add(id, pts, code, shape='', parent=None, side=None):
        pts=[[clean(u),clean(v)] for u,v in pts]
        pts=[v for i,v in enumerate(pts) if i==0 or v!=pts[i-1]]
        if not 2<=len(pts)<=13 or (shape and pts[0]!=pts[-1]):
            raise ValueError(f'{name}/{id}: perímetro inválido')
        if parent:
            source=next(v for v in parts if v['id']==parent)
            if pts[0] not in source['points']:
                raise ValueError(f'{name}/{id}: punto de conexión ausente en {parent}')
        parts.append(dict(id=id,points=pts,code=code,shape=shape,parent=parent,side=side))
    add('exc_aux',[(0,0),exc[0]],'aux')
    add('exc_fondo',exc,'exc',parent='exc_aux')
    # Segundo punto es solo una envolvente para el layout; el talud real lo resuelve Civil 3D.
    add('exc_izq',[exc[0],(left-3,D+3)],'exc',parent='exc_aux',side='Left')
    add('exc_der',[exc[-1],(right+3,D+3)],'exc',parent='exc_fondo',side='Right')
    add('muro_aux',[(0,0),(x,z)],'aux')
    add('pantalla',screen,'muro','concreto','muro_aux')
    add('zapata',base,'muro','concreto','muro_aux')
    def rect(id,a,b,z):
        if b-a>1e-8:
            add(id,[(a,z),(b,z),(b,z-SOLADO),(a,z-SOLADO),(a,z)],'solado','solado','zapata')
    if d:
        rect('solado_talon',x-b,x,bottom)
        rect('solado_dentellon',x,x+k,bottom-d)
        rect('solado_puntera',x+k,x+f+p,bottom)
    else:
        rect('solado_talon',x-b,x+f+p,bottom)
    # Superficie superior: plataforma horizontal, transición dentro del concreto y puntera.
    # La cara exterior de la pantalla puede ser trapezoidal (trasdós vertical).
    if h <= PUNTERA:
        raise ValueError(f'{name}: altura de pantalla debe superar el relleno sobre puntera')
    wc=f+(ft-f)*PUNTERA/h
    a=(-PLATAFORMA_IZQ,0); btop=(x,0); c=(x+wc,z+PUNTERA); end=(x+f+p,z+PUNTERA)
    if end[0]-c[0] <= 1e-8:
        raise ValueError(f'{name}: ancho de relleno sobre puntera no positivo')
    add('proy_izq',[(0,0),a],'proy')
    add('proy_der',[(0,0),btop],'proy')
    add('relleno_ref',[btop,c],'relleno_ref',parent='proy_der')
    add('proy_puntera',[c,end],'proy',parent='relleno_ref')
    add('proy_talud_izq',[a,(a[0]-3*TALUD_PROY_HV,a[1]+3)],'proy',parent='proy_izq',side='Left')
    add('proy_talud_der',[end,(end[0]+3*TALUD_PROY_HV,end[1]+3)],'proy',parent='proy_puntera',side='Right')
    # Polígono exacto de pantalla por debajo de la referencia inclinada.
    # Es una corrección de control, válida solo si todo este sólido ocupa el relleno bruto.
    buried_screen=area([(x,z),(x+f,z),c,btop,(x,z)])
    A=sum(area(v['points']) for v in parts if v['shape']=='concreto')
    expected=h*(f+ft)/2+B*t+k*d+SARDINEL**2
    S=sum(area(v['points']) for v in parts if v['shape']=='solado')
    if not math.isclose(A,expected,abs_tol=1e-7) or not math.isclose(S,B*SOLADO,abs_tol=1e-7):
        raise ValueError(f'{name}: área incoherente')
    wall=dict(name=name,dimensions=g,parts=parts,area_concreto=clean(A),area_solado=clean(S),
              area_dentellon_exc=clean(d*(k+d)),prof_max=clean(-D+d),
              relleno_control=dict(ancho_puntera=clean(end[0]-c[0]),espesor_pantalla_c=clean(wc),
                  area_pantalla_bajo_ref=clean(buried_screen),area_solidos_bajo_ref=clean(B*t+k*d+buried_screen+S),
                  requiere_verificar_interseccion_con_relleno=True),
              fondo=[clean(left),clean(right),clean(D)])
    wall['annotations']=dimension_plan(wall)
    return wall


def dimension_plan(wall):
    """Referencias a vértices nativos; el complemento mide los puntos leídos del DWG.

    El valor esperado solo se usa para control, nunca como texto de cota.
    Las líneas de cota se distribuyen en niveles alrededor de la geometría.
    """
    h,p,b,f,ft,t,k,d,B=(wall['dimensions'][key] for key in GEOM)
    x=OFFSET; z=-h; bottom=z-t; left,right,D=wall['fondo']
    end=x+f+p; start=x-b
    parts={p['id']:p['points'] for p in wall['parts']}
    pts=[v for pp in parts.values() for v in pp]
    xmin=min(v[0] for v in pts); xmax=max(v[0] for v in pts)
    ymin=min(v[1] for v in pts); ymax=max(v[1] for v in pts)
    dims=[]
    def ref(part,point):
        point=[clean(v) for v in point]
        if point not in parts[part]:
            raise ValueError(f"{wall['name']}: vértice de acotación {point} no existe en {part}")
        return dict(part=part,point=point)
    def add(id,axis,a,b,line,expected):
        if expected<=1e-8: return
        a=ref(*a); b=ref(*b); i=0 if axis=='x' else 1
        if not math.isclose(abs(a['point'][i]-b['point'][i]),expected,abs_tol=1e-7):
            raise ValueError(f"{wall['name']}: cota {id} incoherente")
        mid=(a['point'][i]+b['point'][i])/2
        dims.append(dict(id=id,axis=axis,a=a,b=b,line=[clean(mid),clean(line)] if i==0 else [clean(line),clean(mid)],expected=clean(expected)))
    def Z(u,v): return ('zapata',(u,v))
    def P(u,v): return ('pantalla',(u,v))
    def E(u,v): return ('exc_fondo',(u,v))
    origin=('exc_aux',(0,0))
    # Cotas superiores y espesores de pantalla: no dependen de la altura del sardinel.
    add('desfase','x',origin,P(x,SARDINEL),ymax+1.05,x)
    add('bf2','x',P(x,SARDINEL),P(x+ft,0),ymax+.65,ft)
    add('sardinel_ancho','x',P(x,SARDINEL),P(x+SARDINEL,SARDINEL),ymax+.25,SARDINEL)
    add('sardinel_alto','y',P(x+SARDINEL,0),P(x+SARDINEL,SARDINEL),xmax+.40,SARDINEL)
    # Cadena inferior. La fila de dentellón es independiente.
    if d:
        add('bk','x',Z(x,bottom-d),Z(x+k,bottom-d),ymin-.35,k)
        add('dk','y',Z(x+k,bottom),Z(x+k,bottom-d),xmax+1.65,d)
    add('bh','x',Z(start,z),Z(x,z),ymin-.85,b)
    add('bf1','x',P(x,z),P(x+f,z),ymin-.85,f)
    add('bp','x',P(x+f,z),Z(end,z),ymin-.85,p)
    add('B','x',Z(start,bottom),Z(end,bottom),ymin-1.30,B)
    add('sobreancho_izq','x',E(left,D),Z(start,bottom),ymin-1.75,HOLGURA)
    add('sobreancho_der','x',Z(end,bottom),E(right,D),ymin-1.75,HOLGURA)
    add('ancho_exc','x',E(left,D),E(right,D),ymin-2.20,B+2*HOLGURA)
    # Alturas y profundidades respecto al nivel nominal (eje = 0).
    add('Hp','y',P(x+ft,0),P(x+f,z),xmin-.45,h)
    add('prof_general','y',origin,E(left,D),xmin-1.0,-D)
    if d: add('prof_max','y',origin,E(x,D-d),xmin-1.65,-D+d)
    add('t','y',Z(end,z),Z(end,bottom),xmax+.55,t)
    sol=('solado_talon',(start,bottom)); sol_b=('solado_talon',(start,D))
    add('solado','y',sol,sol_b,xmax+1.10,SOLADO)
    # Nuevas cotas de comprobación, sobre referencias nativas y sin duplicar el ancho derecho de plataforma.
    a=('proy_izq',(-PLATAFORMA_IZQ,0)); c=tuple(parts['relleno_ref'][-1]); end=tuple(parts['proy_puntera'][-1])
    add('plataforma_izq','x',a,origin,ymax+1.05,PLATAFORMA_IZQ)
    add('relleno_puntera','y',Z(x+f+p,z),('proy_puntera',end),xmax+2.20,PUNTERA)
    add('ancho_relleno_puntera','x',('relleno_ref',c),('proy_puntera',end),ymax+1.55,end[0]-c[0])
    return dims


def annotation_bounds(wall):
    pts=[p for part in wall['parts'] for p in part['points']]
    pts += [a['line'] for a in wall['annotations']]
    # Reserva adicional para flechas, texto exterior en cotas cortas y MTEXT.
    lo=min(p[0] for p in pts)-.45; hi=max(p[0] for p in pts)+.45
    bottom=min(p[1] for p in pts)-.45; top=max(p[1] for p in pts)+.45
    label=[clean((lo+hi)/2),clean(top+.65)]
    return [clean(lo),clean(bottom),clean(hi),clean(top+1.0)],label


def layout(walls, margin=3.0):
    if not walls or not math.isfinite(margin) or margin<=0:
        raise ValueError('Se requiere al menos un muro y un margen positivo.')
    cols=math.ceil(math.sqrt(len(walls)))
    rows=math.ceil(len(walls)/cols)
    bounds=[annotation_bounds(w) for w in walls]
    lo=min(b[0][0] for b in bounds); hi=max(b[0][2] for b in bounds)
    bottom=min(b[0][1] for b in bounds); top=max(b[0][3] for b in bounds)
    dx=hi-lo+2*margin; dy=top-bottom+2*margin
    for i,(w,(box,label)) in enumerate(zip(walls,bounds)):
        w['location']=[clean((i%cols)*dx),clean(-(i//cols)*dy),0]
        w['label']=label
        w['annotation_bounds']=box
    return dict(columns=cols,rows=rows,dx=clean(dx),dy=clean(dy),margin=margin)


def manifest(csv_path=CSV, only=None, margin=3.0):
    csv_path=Path(csv_path)
    raw=csv_path.read_bytes()
    reader=csv.DictReader(raw.decode('utf-8-sig').splitlines(),delimiter=';')
    required={'Muro',*GEOM}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError(f'CSV: faltan columnas {sorted(required-set(reader.fieldnames or []))}')
    names=set(); walls=[]
    for line,row in enumerate(reader,2):
        name=(row['Muro'] or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name) or name.casefold()==MASTER.casefold():
            raise ValueError(f'CSV línea {line}: nombre inválido o reservado {name!r}')
        if name.casefold() in names:
            raise ValueError(f'CSV línea {line}: nombre duplicado {name}')
        names.add(name.casefold())
        try:
            g={key:clean(float(row[key])) for key in GEOM}
            w=build_wall(name,g)
            if row.get('volumen') not in (None,'') and not math.isclose(float(row['volumen']),w['area_concreto']-SARDINEL**2,abs_tol=1e-7):
                raise ValueError('volumen estructural del optimizador no coincide con la geometría')
        except (ValueError,TypeError) as e:
            raise ValueError(f'CSV línea {line}/{name}: {e}') from e
        if only is None or name.casefold()==only.casefold(): walls.append(w)
    return dict(schema=4,units='m',master=MASTER,style=STYLE,source_sha256=hashlib.sha256(raw).hexdigest(),
                walls=walls,layout=layout(walls,margin),assumptions=dict(offset=OFFSET,solado=SOLADO,
                holgura=HOLGURA,sardinel=SARDINEL,relleno_puntera=PUNTERA,plataforma_izq=PLATAFORMA_IZQ,pendiente_transversal=0,talud_HV=1,talud_proy_HV=TALUD_PROY_HV,talud_proy_fuente="plantilla.dwg"))


def resolve_aec_base(acad, override=None):
    """Localiza la DLL AEC en la instalación, sin mezclar versiones de Autodesk."""
    if override is not None:
        path=Path(override).resolve()
        if not path.is_file() or path.name.casefold()!='aecbasemgd.dll':
            raise ValueError(f'AecBaseMgd.dll no válida: {path}')
        return path
    for directory in ('ACA', '', 'C3D'):
        path=acad/directory/'AecBaseMgd.dll'
        if path.is_file():
            return path
    matches=sorted(p for p in acad.rglob('AecBaseMgd.dll') if p.is_file())
    if len(matches)==1:
        return matches[0]
    if matches:
        raise ValueError('Varias AecBaseMgd.dll: indique --aec-base. '+ '; '.join(map(str,matches)))
    raise ValueError(f'AecBaseMgd.dll no encontrada en {acad}; indique --aec-base si está en otra ruta.')


def compiler_errors(log_path):
    """Extrae los errores distintos de MSBuild/C# conservando el registro completo."""
    lines=log_path.read_text(encoding='utf-8-sig',errors='replace').splitlines()
    errors=list(dict.fromkeys(line.strip() for line in lines
                 if re.search(r'\berror\s+[A-Z]+\d+\s*:',line,re.IGNORECASE)))
    return '\n'.join(errors or lines[-25:])


def prepare_work_copy(template, job, data):
    """Aísla el DWG maestro fuera de output; el único entregable es assemblies.dwg."""
    temp=Path(tempfile.mkdtemp(prefix='muros-civil3d-'))
    work=temp/'trabajo.dwg'
    try:
        shutil.copy2(template,work)
        data['working_dwg']=str(work.resolve())
        job.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    except OSError:
        shutil.rmtree(temp,ignore_errors=True)
        raise
    return work


def trusted_project_path(root=ROOT):
    """AutoCAD recursive TRUSTEDPATHS entry; never change security settings here."""
    return str(root.resolve()).rstrip('\\/') + r'\...'


def core_command(acad, work, script, profile, language):
    """Initialize the Civil vertical before loading the drawing/plugin."""
    exe=acad/'accoreconsole.exe'
    aec=next((p for p in (acad/'AecBase.dbx',acad/'ACA'/'AecBase.dbx',acad/'C3D'/'AecBase.dbx') if p.is_file()),None)
    core=acad/'AcCoreMgd.dll'
    if aec is None: raise ValueError(f'AecBase.dbx no encontrada en {acad}.')
    for p in (exe,core):
        if not p.is_file(): raise ValueError(f'No se encontró {p}')
    return [str(exe),'/i',str(work),'/loadmodule',str(aec),'/p',profile,
            '/product','C3D','/l',language,'/loadmodule',str(core),'/s',str(script)]


def script_text(dll, job, headless):
    lines=['(progn (princ \"\\nTRUSTEDPATHS: \") (princ (getvar \"TRUSTEDPATHS\")) (princ \"\\nSECURELOAD: \") (princ (getvar \"SECURELOAD\")) (princ))'] if headless else []
    lines.extend(['_.NETLOAD',f'"{dll}"','MUROSASSEMBLIES',str(job)])
    if headless:
        # SaveAs is performed by the validated C# command. Never QSAVE the work copy.
        # QUIT may prompt only if the current document remains modified.
        lines.append('(if (/= (getvar "DBMOD") 0) (command "_.QUIT" "_N") (command "_.QUIT"))')
    return '\n'.join(lines)+'\n'


def console_text(path):
    raw=path.read_bytes()
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')): return raw.decode('utf-16',errors='replace')
    if b'\x00' in raw[:200]: return raw.decode('utf-16-le',errors='replace')
    return raw.decode('utf-8-sig',errors='replace')


def check_result(out, data):
    status=out/'resultado.json'; dest=out/'assemblies.dwg'
    if not status.is_file(): raise ValueError('Civil 3D no produjo resultado.json.')
    result=json.loads(status.read_text(encoding='utf-8-sig'))
    if not result.get('ok'): raise ValueError(result.get('error','Civil 3D no confirmó el DWG.'))
    if not dest.is_file() or dest.stat().st_size==0:
        raise ValueError('Civil 3D confirmó la operación, pero no existe un DWG válido para publicar.')
    expected=[w['name'] for w in data['walls']]
    actual=[a.get('name') for a in result.get('assemblies',[])]
    if actual!=expected: raise ValueError(f'Ensamblajes confirmados {actual}; esperados {expected}.')
    return result


def run_headless(cmd, out, work, data, timeout):
    log_path=out/'coreconsole.log'
    print(f'Core Console sin interfaz; registro: {log_path}',flush=True)
    try:
        with log_path.open('wb') as log:
            result=subprocess.run(cmd,cwd=str(out),stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                timeout=timeout,check=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode: raise ValueError(f'Core Console terminó con código {result.returncode}.')
        confirmed=check_result(out,data)
    except (subprocess.TimeoutExpired,ValueError,OSError) as exc:
        tail='\n'.join(console_text(log_path).splitlines()[-35:]) if log_path.exists() else ''
        raise ValueError(f'{exc}\nRegistro: {log_path}\nSi NETLOAD fue rechazado, autorice el repositorio en TRUSTEDPATHS del perfil Civil 3D (consulte README).\n{tail}') from exc
    # Core Console has exited; it cannot hold the drawing open anymore.
    shutil.rmtree(work.parent,ignore_errors=True)
    if work.parent.exists(): print(f'No se pudo limpiar la carpeta temporal: {work.parent}')
    print(f'DWG: {out / "assemblies.dwg"}')
    return confirmed


def cli():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--csv',type=Path,default=CSV)
    ap.add_argument('--wall',help='Un único nombre del CSV; sin filtro procesa todos.')
    ap.add_argument('--dry-run',action='store_true',help='Valida CSV y genera JSON sin abrir Civil 3D.')
    ap.add_argument('--template',type=Path,default=TEMPLATE)
    ap.add_argument('--margin',type=float,default=3)
    ap.add_argument('--acad-dir',type=Path,default=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Autodesk'/'AutoCAD 2026')
    ap.add_argument('--framework',choices=('net10.0-windows','net8.0-windows'),default='net10.0-windows',
                    help='Runtime del producto Autodesk instalado; .NET 10 para Civil 3D 2026.2.2 o posterior.')
    ap.add_argument('--aec-base',type=Path,help='Ruta alternativa a AecBaseMgd.dll de la misma instalación.')
    ap.add_argument('--profile',default='<<C3D_Metric>>')
    ap.add_argument('--language',default='en-US',help='Idioma del producto para Core Console.')
    ap.add_argument('--gui',action='store_true',help='Usar Civil 3D gráfico en vez de Core Console.')
    ap.add_argument('--timeout',type=int,default=300)
    ap.add_argument('--manual',action='store_true',help='Compila y prepara el DWG de trabajo y SCR; no inicia Civil 3D.')
    args=ap.parse_args()
    try:
        data=manifest(args.csv, args.wall,args.margin)
        template=args.template.resolve()
        if not template.is_file() or template.suffix.lower()!='.dwg': raise ValueError(f'Plantilla DWG no válida: {template}')
        data['template_sha256']=hashlib.sha256(template.read_bytes()).hexdigest()
        out=ROOT/'output/civil3d'/datetime.now().strftime('%Y%m%d_%H%M%S_%f'); out.mkdir(parents=True)
        job=out/'assemblies.json'; job.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
        print(f'{len(data["walls"])} geometrías validadas; cuadrícula {data["layout"]["columns"]} x {data["layout"]["rows"]}: {job}',flush=True)
        if args.dry_run: return 0
        if os.name!='nt': raise ValueError('La generación DWG requiere Windows y Civil 3D 2026.')
        if args.timeout<=0: raise ValueError('--timeout debe ser positivo.')
        headless=not (args.gui or args.manual)
        acad=args.acad_dir.resolve(); exe=acad/('accoreconsole.exe' if headless else 'acad.exe')
        if not exe.is_file(): raise ValueError(f'No se encontró {exe}')
        if not shutil.which('dotnet'): raise ValueError('Instale el SDK .NET compatible con '+args.framework)
        dll_dir=out/'plugin'
        aec=resolve_aec_base(acad,args.aec_base)
        print(f'Framework: {args.framework}; AecBaseMgd: {aec}',flush=True)
        cmd=['dotnet','build',str(ROOT/'src/civil3d/Muros.Civil3D.csproj'),'-c','Release','-o',str(dll_dir),
             f'-p:AcadDir={acad}',f'-p:AecBasePath={aec}',f'-p:TargetFramework={args.framework}',
             f'-p:MurosHeadless={str(headless).lower()}']
        build_log=out/'build.log'
        with build_log.open('w',encoding='utf-8') as log:
            result=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=False)
        if result.returncode:
            raise ValueError(f'Compilación fallida ({result.returncode}). Registro: {build_log}\n'+compiler_errors(build_log))
        dll=dll_dir/'Muros.Civil3D.dll'
        if not dll.is_file(): raise ValueError('No se generó la DLL; revisar build.log.')
        print(f'TRUSTEDPATHS requerido (configuración única): {trusted_project_path()}',flush=True)
        data['engine']='coreconsole' if headless else 'gui'
        data['plugin_dll']=str(dll)
        data['trusted_project_path']=trusted_project_path()
        work=prepare_work_copy(template,job,data)
        script=out/'generar.scr'
        script.write_text(script_text(dll,job,headless),encoding='utf-8')
        print(f'Dibujo de trabajo: {work}\nScript: {script}',flush=True)
        if args.manual:
            print(f'Abra {work} en Civil 3D y ejecute SCRIPT con {script} (o NETLOAD y MUROSASSEMBLIES).'); return 0
        if headless:
            cmd=core_command(acad,work,script,args.profile,args.language)
            (out/'launch.json').write_text(json.dumps(cmd,indent=2,ensure_ascii=False),encoding='utf-8')
            run_headless(cmd,out,work,data,args.timeout)
            return 0
        subprocess.Popen([str(exe),str(work),'/product','C3D','/p',args.profile,'/b',str(script)],cwd=str(out))
        status=out/'resultado.json'; end=time.monotonic()+args.timeout
        while time.monotonic()<end:
            if status.exists():
                result=json.loads(status.read_text(encoding='utf-8-sig'))
                if result.get('ok') and (out/'assemblies.dwg').is_file():
                    print(f'DWG: {out / "assemblies.dwg"}')
                    if result.get('work_retained'):
                        print(f'Copia temporal aún abierta/bloqueada: {work}. Puede eliminarse después de cerrar ese dibujo.')
                    return 0
                raise ValueError(result.get('error','Civil 3D no confirmó el DWG.'))
            time.sleep(1)
        raise ValueError(f'Sin confirmación. Revisar avisos de seguridad NETLOAD, F2 y {out}. Civil 3D queda abierto.')
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as exc:
        print(f'ERROR: {exc}',file=sys.stderr); return 1


if __name__=='__main__': raise SystemExit(cli())
