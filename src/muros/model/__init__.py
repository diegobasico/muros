"""Genera modelos SAP2000 desde las hojas recalculadas por uv run mathcad."""
import argparse
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from .control import verificar
from .modelo import Modelo
from .tablas import serializar

ROOT = Path(__file__).resolve().parents[3]


def main():
    ap = argparse.ArgumentParser(description='Genera modelos SAP2000 desde hojas Mathcad Prime.')
    ap.add_argument('--plantillas',type=Path,default=ROOT/'output'/'mathcad')
    ap.add_argument('--referencias',type=Path,default=ROOT/'templates'/'sap2000')
    ap.add_argument('--salida',type=Path,default=ROOT/'output'/'s2k')
    args = ap.parse_args()
    if not args.plantillas.is_dir():
        ap.error(f'No existe la carpeta {args.plantillas}')
    fuentes = sorted(p for p in args.plantillas.iterdir() if p.is_file() and p.suffix.lower()=='.mcdx' and not p.name.startswith('~'))
    if not fuentes:
        ap.error('No se encontraron hojas .mcdx')
    args.salida.mkdir(parents=True,exist_ok=True)
    pendientes = []
    with ExitStack() as limpieza:
        for ruta in fuentes:
            try:
                m = Modelo(ruta,args.referencias)
                texto = serializar(m.tablas)
                n,a = verificar(texto,m)
                carpeta = args.salida / ruta.stem
                carpeta.mkdir(exist_ok=True)
                destino = carpeta / (ruta.stem + '.s2k')
                # Crear el archivo en su carpeta final para heredar sus permisos de Windows.
                temporal = carpeta / f'.{ruta.stem}-{uuid4().hex}.tmp'
                with temporal.open('x', encoding='utf-8', newline='\r\n') as f:
                    limpieza.callback(temporal.unlink, missing_ok=True)
                    f.write(texto)
                pendientes.append((temporal, destino))
                print(f'{ruta.stem}: {n} nudos, {a} shells. Referencia {m.ref.name}.')
            except (ValueError,KeyError,OSError) as exc:
                sys.exit(f'{ruta.name}: {exc}')
        for temporal, destino in pendientes:
            os.replace(temporal, destino)
    print(f'{len(fuentes)} modelos en {args.salida}')


def cli():
    main()
