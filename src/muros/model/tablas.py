"""Tablas de texto de SAP2000 v26. Unidades del modelo kN, m, °C."""
import math
import re
from pathlib import Path

FICHAS = re.compile(r'([\w/]+)=("[^"]*"|\S+)')


def leer(texto):
    partes = re.split(r'^TABLE:\s+"([^"\n]+)"\s*$', texto, flags=re.M)
    tablas = {}
    for nombre, cuerpo in zip(partes[1::2], partes[2::2]):
        filas = []
        for linea in re.sub(r' _[ \t]*\n[ \t]*', ' ', cuerpo).splitlines():
            if '=' in linea:
                filas.append({k: v.strip('"') for k, v in FICHAS.findall(linea)})
        tablas[nombre] = filas
    return tablas


def serializar(tablas):
    lineas = []
    for nombre in ['PROGRAM CONTROL'] + sorted(set(tablas) - {'PROGRAM CONTROL'}):
        if not tablas[nombre]:
            continue
        lineas.append(f'TABLE:  "{nombre}"')
        for fila in tablas[nombre]:
            campos = []
            for k, v in fila.items():
                if isinstance(v, float):
                    if not math.isfinite(v):
                        raise ValueError(f'{nombre}/{k} no finito')
                    v = format(v, '.15g')
                else:
                    v = str(v)
                if any(c.isspace() for c in v) or not v:
                    v = f'"{v}"'
                campos.append(f'{k}={v}')
            # La exportación de CSI usa " _" como continuación de un registro.
            linea = '  '
            for campo in campos:
                if len(linea) + len(campo) > 220:
                    lineas.append(linea + ' _')
                    linea = '     '
                linea += ' ' + campo
            lineas.append(linea)
        lineas.append('')
    return '\n'.join(lineas + ['END TABLE DATA', ''])


def referencia(carpeta, muro):
    familia = muro.split('-')[0]
    def cargar(nombre):
        ruta = carpeta / nombre / (nombre + '.$2k')
        if not ruta.is_file():
            ruta = ruta.with_suffix('.s2k')
        return ruta, leer(ruta.read_text('utf-8-sig'))
    ruta, tablas = cargar(familia if (carpeta / familia).is_dir() else 'M01')
    control = tablas['PROGRAM CONTROL'][0]
    if control['CurrUnits'].lower() != 'kn, m, c':
        # El piloto M05 está en kgf y cm. Usar el equivalente métrico ya exportado.
        alt, metricas = cargar('M01')
        pref = 'PREFERENCES - CONCRETE SHELL DESIGN - EUROCODE 2-2004'
        if metricas[pref] != tablas[pref] or metricas['PROGRAM CONTROL'][0]['ConcSCode'] != control['ConcSCode']:
            raise ValueError(f'{ruta}: preferencias diferentes de la referencia métrica')
        ruta, tablas = alt, metricas
    if tablas['PROGRAM CONTROL'][0]['CurrUnits'].lower() != 'kn, m, c':
        raise ValueError('Se necesita una referencia en kN, m.')
    conservar = {'PROGRAM CONTROL', 'ACTIVE DEGREES OF FREEDOM', 'ANALYSIS OPTIONS',
                 'COORDINATE SYSTEMS', 'REBAR SIZES', 'GROUPS 1 - DEFINITIONS', 'MASS SOURCE',
                 'LINK PROPERTY DEFINITIONS 01 - GENERAL', 'LINK PROPERTY DEFINITIONS 02 - LINEAR',
                 'PREFERENCES - CONCRETE SHELL DESIGN - EUROCODE 2-2004'}
    salida = {k: [dict(f) for f in v] for k, v in tablas.items()
              if k in conservar or k.startswith('MATERIAL PROPERTIES')}
    for filas in salida.values():
        for fila in filas:
            for campo in ('GUID', 'Notes', 'LicenseNum'):
                fila.pop(campo, None)
    return ruta, tablas, salida


def materiales(tablas, fc, fy, gamma):
    concreto, = tablas['MATERIAL PROPERTIES 03B - CONCRETE DATA']
    fc_ref = float(concreto['Fc'])
    concreto.update(Fc=fc, eFc=fc)
    for fila in tablas['MATERIAL PROPERTIES 02 - BASIC MECHANICAL PROPERTIES']:
        if fila['Material'] == 'concreto':
            ec = float(fila['E1']) * math.sqrt(fc / fc_ref)
            fila.update(UnitWeight=gamma, UnitMass=gamma/9.80665, E1=ec,
                        G12=ec/(2*(1+float(fila['U12']))))
    acero, = tablas['MATERIAL PROPERTIES 03E - REBAR DATA']
    factor = fy / float(acero['Fy'])
    for k in ('Fy', 'Fu', 'EffFy', 'EffFu'):
        acero[k] = float(acero[k]) * factor
    for fila in tablas.get('MATERIAL PROPERTIES 03J - COUPLED NONLINEAR VON MISES DATA', []):
        if fila['Material'] == 'rebar':
            fila['YieldStress'] = acero['EffFy']
