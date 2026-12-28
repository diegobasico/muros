"""Generación de hojas a partir del maestro y las entradas del TOML."""
import csv
import math
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from .parametros import GENERALES, PARTICULARES, DIMENSIONES, GEOMETRIA, cargar
from .model.mathcad import literal, nombre

ROOT = Path(__file__).resolve().parents[2]
PLANTILLA = ROOT / 'templates' / 'mathcad' / 'plantilla.mcdx'
OUTPUT = ROOT / 'output' / 'mathcad'
RESUMEN = ROOT / 'output' / 'optimizer' / 'resumen_DE.csv'
NS = {'ws':'http://schemas.mathsoft.com/worksheet50','ml':'http://schemas.mathsoft.com/math50'}
REGIONES = {**GENERALES, **PARTICULARES, **DIMENSIONES}


def definicion(raiz, rid, esperado):
    d = raiz.find(f".//ws:region[@region-id='{rid}']/ws:math/ml:define", NS)
    if d is None or nombre(d[0]) != esperado:
        raise ValueError(f'Región {rid}: se esperaba {esperado}. Revisar plantilla.')
    return d[1]


def reemplazar(xml, rid, esperado, numeros, *, ultimos=False):
    patron = rb'<region\b[^>]*\bregion-id="' + str(rid).encode() + rb'"[^>]*>.*?</region>'
    def cambiar(m):
        bloque = m[0]
        reales = list(re.finditer(rb'(<ml:real>)[^<]+(</ml:real>)', bloque))
        if len(reales) < len(numeros):
            raise ValueError(f'Faltan valores numéricos en {esperado}.')
        elegidos = reales[-len(numeros):] if ultimos else reales[:len(numeros)]
        for r, v in reversed(list(zip(elegidos, numeros, strict=True))):
            if not math.isfinite(float(v)):
                raise ValueError(f'Valor inválido: {esperado}')
            # Conserva las unidades, namespaces, formato XAML y precisión del dato.
            # Evitar cambios puramente de formato en entradas ya coincidentes.
            if float(r[0][len(r[1]):-len(r[2])]) == float(v):
                continue
            nuevo = r[1] + format(float(v), '.15g').encode() + r[2]
            bloque = bloque[:r.start()] + nuevo + bloque[r.end():]
        return bloque
    xml, n = re.subn(patron, cambiar, xml, flags=re.S)
    if n != 1:
        raise ValueError(f'Error en región {rid}.')
    return xml


def actualizar_xml(xml, valores):
    raiz = ET.fromstring(xml)
    for clave, (rid, esperado, unidad) in REGIONES.items():
        expr = definicion(raiz, rid, esperado)
        _, u = literal(expr)
        if u != unidad:
            raise ValueError(f'{esperado}: unidad {u}, esperada {unidad}.')
        xml = reemplazar(xml, rid, esperado, [valores[clave]])
    # Coeficiente del método pseudoestático: se cambia exclusivamente el primer
    # escalar de khE = factor * As, no la definición de As ni otros coeficientes.
    kh = definicion(raiz, 47, 'khE')
    mult = kh.find('ml:apply', NS)
    if mult is None or len(mult) != 3 or mult[0].tag != '{'+NS['ml']+'}mult' or mult[1].tag != '{'+NS['ml']+'}real' or nombre(mult[2]) != 'As':
        raise ValueError('Definición inesperada de khE.')
    xml = reemplazar(xml, 47, 'khE', [valores['factor_kh']])
    for rid, k in ((141,'vq'), (143,'hq')):
        matriz = definicion(raiz, rid, k).find('ml:matrix',NS)
        if matriz is None or len(matriz) != 4 or any(x.tag != '{'+NS['ml']+'}real' for x in matriz):
            raise ValueError(f'Vector inesperado: {k}.')
        xml = reemplazar(xml, rid, k, valores[k])
    # Tabla de mínimos de la plantilla (también se imprime en el anexo).
    m = definicion(raiz, 239, 'FSmínimos')
    if len(m) != 8 or (m.get('rows'),m.get('cols')) != ('4','2') or [x.text for x in m[:4]] != ['Deslizamiento Estático','Volteo Estático','Deslizamiento Dinámico','Volteo Dinámico']:
        raise ValueError('Tabla FSmínimos inesperada.')
    xml = reemplazar(xml,239,'FSmínimos',[valores[k] for k in ('FSdS','FSvS','FSdE','FSvE')],ultimos=True)
    return xml


def entradas(muro, geometria, config):
    return {**config['generales'], **{k:muro[k] for k in PARTICULARES}, **{k:geometria[k] for k in GEOMETRIA}}


def generar(muro, mejor, *, config=None, destino=None):
    if mejor is None:
        return None
    config = cargar() if config is None else config
    valores = entradas(muro, mejor, config)
    destino = Path(destino) if destino is not None else OUTPUT / f"{muro['nombre']}.mcdx"
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.parent / f'.{uuid4().hex}.tmp'
    try:
        with zipfile.ZipFile(PLANTILLA) as origen, zipfile.ZipFile(tmp,'w') as salida:
            xml = actualizar_xml(origen.read('mathcad/worksheet.xml'), valores)
            for item in origen.infolist():
                salida.writestr(item, xml if item.filename == 'mathcad/worksheet.xml' else origen.read(item))
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise IOError(f'Archivo corrupto: {destino}')
        tmp.replace(destino)
    finally:
        tmp.unlink(missing_ok=True)
    print(f'Mathcad generado (pendiente de recálculo): {destino}')
    return destino


def geometria_adoptada(archivo, resumen=None):
    """Conserva la geometría existente; recurre al CSV solo para hojas ausentes."""
    archivo = Path(archivo)
    if archivo.is_file():
        with zipfile.ZipFile(archivo) as z:
            raiz = ET.fromstring(z.read('mathcad/worksheet.xml'))
        d = {}
        for k,(rid,n,u) in DIMENSIONES.items():
            v, unidad = literal(definicion(raiz,rid,n))
            if unidad != u:
                raise ValueError(f'{archivo.name}: unidad de {k} inesperada.')
            d[k] = v
    else:
        with Path(resumen or RESUMEN).open(encoding='utf-8-sig',newline='') as f:
            filas = [r for r in csv.DictReader(f,delimiter=';') if r['Muro'].strip() == archivo.stem]
        if len(filas) != 1:
            raise ValueError(f'{archivo.stem}: no hay una geometría única en resumen_DE.csv.')
        d = {k:float(filas[0][k]) for k in GEOMETRIA}
    if not all(math.isfinite(v) for v in d.values()) or any(d[k] <= 0 for k in ('bh','bf1','bf2','t')) or any(d[k]<0 for k in ('bp','bk','dk')) or (d['bk']==0)!=(d['dk']==0):
        raise ValueError(f'{archivo.stem}: geometría inválida.')
    return d


def verificar_entradas(archivo, config):
    """Comprueba entradas explícitas, no confía en resultados cacheados."""
    archivo = Path(archivo)
    muro = config['muros'][archivo.stem]
    with zipfile.ZipFile(archivo) as z:
        raiz = ET.fromstring(z.read('mathcad/worksheet.xml'))
    valores = {**config['generales'], **muro}
    for k,(rid,n,u) in {**GENERALES,**PARTICULARES}.items():
        v, unidad = literal(definicion(raiz,rid,n))
        if unidad != u or not math.isclose(v,valores[k],rel_tol=1e-10,abs_tol=1e-10):
            raise ValueError(f'{archivo.stem}: {k} difiere de config/parametros.toml; ejecutar uv run mathcad.')
    factor = definicion(raiz,47,'khE').find('ml:apply/ml:real',NS)
    if factor is None or not math.isclose(float(factor.text),valores['factor_kh'],abs_tol=1e-10):
        raise ValueError(f'{archivo.stem}: factor_kh desactualizado.')
    for rid,k in ((141,'vq'),(143,'hq')):
        m = definicion(raiz,rid,k).find('ml:matrix',NS)
        if m is None or [float(x.text) for x in m] != valores[k]:
            raise ValueError(f'{archivo.stem}: {k} desactualizado.')
    m = definicion(raiz,239,'FSmínimos')
    if [float(x.text) for x in m[4:]] != [valores[k] for k in ('FSdS','FSvS','FSdE','FSvE')]:
        raise ValueError(f'{archivo.stem}: tabla de mínimos desactualizada.')
