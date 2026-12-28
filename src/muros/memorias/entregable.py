"""Consolidación de memorias existentes y anexos nativos de Mathcad."""
from pathlib import Path
import re

import pymupdf

from ..pdf_utils import publicar_pdf, validar_pdf


A4_ANCHO = 210 * 72 / 25.4
A4_ALTO = 297 * 72 / 25.4


def orden_natural(nombre: str):
    return tuple((1, int(x)) if x.isdigit() else (0, x.casefold())
                 for x in re.split(r'(\d+)', nombre))


def insertar_a4(total: pymupdf.Document, origen: pymupdf.Document) -> None:
    """Coloca cada página visible en A4 vertical, sin recorte ni rasterización."""
    for numero in range(origen.page_count):
        pagina = origen[numero]
        if pagina.rotation:
            # Materializar la rotación en la copia en memoria, nunca en el archivo.
            pagina.remove_rotation()
        nueva = total.new_page(width=A4_ANCHO, height=A4_ALTO)
        if pagina.get_contents():
            nueva.show_pdf_page(nueva.rect, origen, numero, keep_proportion=True)


def consolidar(archivos: list[Path], memorias: Path, *, mathcad: bool = True) -> int:
    """Comprueba las memorias y, opcionalmente, sus anexos; publica un único A4."""
    archivos = sorted(archivos, key=lambda p: orden_natural(p.stem))
    if not archivos:
        raise ValueError('No se encontraron MCDX para identificar los muros.')
    nombres = [p.stem.casefold() for p in archivos]
    if len(set(nombres)) != len(nombres) or 'memoria' in nombres:
        raise ValueError('Identificadores de muro duplicados o reservados.')
    destino = memorias / 'entregable'
    pares = []
    errores = []
    for mcdx in archivos:
        a = memorias / (mcdx.stem + '.pdf')
        b = mcdx.parent / 'print' / (mcdx.stem + '.pdf')
        entradas = (a, b) if mathcad else (a,)
        for pdf in entradas:
            try:
                validar_pdf(pdf, renderizar=True)
                if pdf.stat().st_mtime_ns < mcdx.stat().st_mtime_ns:
                    print(f'AVISO: {pdf} es anterior al MCDX; verificar vigencia.')
            except Exception as exc:
                errores.append(f'{pdf}: {exc}')
        pares.append(entradas)
    if errores:
        raise ValueError('No se publicaron entregables. Revisar entradas:\n' + '\n'.join(errores))

    final = destino / 'memoria.pdf'
    with pymupdf.open() as total:
        for entradas in pares:
            for pdf in entradas:
                with pymupdf.open(pdf) as origen:
                    insertar_a4(total, origen)
        paginas = publicar_pdf(total, final)
    print(f'OK: {final}')

    # Retirar solamente los individuales de los muros consolidados, generados
    # por versiones anteriores. No tocar las entradas ni otros documentos.
    errores_limpieza = []
    for entradas in pares:
        anterior = destino / entradas[0].name
        try:
            anterior.unlink(missing_ok=True)
        except OSError as exc:
            errores_limpieza.append(f'{anterior}: {exc}')
    print(f'Consolidado: {len(pares)} muros, {paginas} páginas A4.')
    if errores_limpieza:
        print('AVISO: consolidado publicado, pero no se pudieron retirar los '
              'individuales anteriores. Cierre el visor y repita:\n' +
              '\n'.join(errores_limpieza))
        return 1
    return 0
