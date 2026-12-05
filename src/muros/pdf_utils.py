"""Validación y publicación de PDF sin trasladar permisos del productor."""
from pathlib import Path
from uuid import uuid4

import pymupdf


class PublicacionPDFError(RuntimeError):
    """Fallo en el destino; no conviene repetir la exportación del lote."""


def validar_bytes_pdf(datos: bytes, origen, *, renderizar: bool = False) -> int:
    if not datos.startswith(b'%PDF-'):
        raise ValueError(f'{origen}: cabecera PDF inválida.')
    if not datos.rstrip().endswith(b'%%EOF'):
        raise ValueError(f'{origen}: PDF incompleto (falta %%EOF).')
    with pymupdf.open(stream=datos, filetype='pdf') as doc:
        if not doc.is_pdf or doc.is_repaired or doc.needs_pass or doc.page_count < 1:
            raise ValueError(f'{origen}: PDF vacío, protegido o dañado.')
        for page in doc:
            if page.rect.is_empty or page.rect.is_infinite:
                raise ValueError(f'{origen}: página inválida.')
            if renderizar:
                page.get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5), alpha=False)
        return doc.page_count


def validar_pdf(archivo: Path, *, renderizar: bool = False) -> int:
    return validar_bytes_pdf(archivo.read_bytes(), archivo, renderizar=renderizar)


def guardar_pdf_temporal(doc, destino: Path) -> Path:
    """Serializa en memoria y escribe con un único descriptor propiedad de Python."""
    temporal = None
    try:
        datos = doc.tobytes(garbage=4, deflate=True, use_objstms=0,
                            encryption=pymupdf.PDF_ENCRYPT_NONE)
        if validar_bytes_pdf(datos, destino, renderizar=True) != doc.page_count:
            raise ValueError('La cantidad de páginas cambió al serializar el PDF.')
        destino.parent.mkdir(parents=True, exist_ok=True)
        candidato = destino.parent / f'.pdf-{uuid4().hex}.pdf'
        with candidato.open('xb') as f:
            temporal = candidato
            f.write(datos)
        if validar_pdf(temporal) != doc.page_count:
            raise ValueError('La cantidad de páginas cambió al escribir el PDF.')
        return temporal
    except BaseException as exc:
        if temporal is not None:
            try:
                temporal.unlink(missing_ok=True)
            except OSError as limpieza:
                print(f'  Advertencia: no se pudo retirar {temporal}: {limpieza}')
        if isinstance(exc, Exception):
            raise PublicacionPDFError(f'No se pudo preparar {destino}: {exc}') from exc
        raise


def publicar_pdf(doc, destino: Path) -> int:
    temporal = guardar_pdf_temporal(doc, destino)
    try:
        temporal.replace(destino)
    except OSError as exc:
        raise PublicacionPDFError(f'No se pudo reemplazar {destino}: {exc}. Cierre el visor y revise los permisos de la carpeta.') from exc
    finally:
        try:
            temporal.unlink(missing_ok=True)
        except OSError as exc:
            print(f'  Advertencia: no se pudo retirar {temporal}: {exc}')
    return doc.page_count
