"""Exportación nativa de hojas Mathcad Prime a PDF mediante COM."""
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, rmtree
from uuid import uuid4
from time import monotonic, sleep
from typing import Callable

import pymupdf

from .pdf_utils import validar_pdf, validar_bytes_pdf, publicar_pdf, PublicacionPDFError


class CierreFallido(RuntimeError):
    """No es seguro seguir abriendo hojas si no se pudo cerrar la anterior."""


def esperar_pdf_bytes(archivo: Path, bombear: Callable[[], None], timeout: float = 30) -> tuple[bytes, int]:
    """Lee instantáneas sin dejar el archivo abierto; exige estabilidad del contenido."""
    fin = monotonic() + timeout
    anterior = None
    estable_desde = None
    while True:
        try:
            datos = archivo.read_bytes()
            paginas = validar_bytes_pdf(datos, archivo)
            firma = sha256(datos).digest()
            ahora = monotonic()
            if timeout == 0:
                return datos, paginas
            if firma != anterior:
                anterior, estable_desde = firma, ahora
            elif estable_desde is not None and ahora - estable_desde >= 0.6:
                return datos, paginas
            ultimo_error = "El contenido aún no permanece estable."
        except (OSError, ValueError, RuntimeError) as exc:
            anterior, estable_desde = None, None
            ultimo_error = str(exc)
        if monotonic() >= fin:
            raise RuntimeError(f"No se obtuvo un PDF válido: {ultimo_error}")
        bombear()
        sleep(0.2)


def limpiar_temporal(tmp: Path, bombear: Callable[[], None], timeout: float = 3) -> bool:
    fin = monotonic() + timeout
    while True:
        try:
            rmtree(tmp)
            return True
        except FileNotFoundError:
            if not tmp.exists():
                return True
        except OSError as exc:
            if monotonic() >= fin:
                print(f"  Advertencia: temporal conservado {tmp}: {exc}")
                return False
        if monotonic() >= fin:
            return False
        bombear()
        sleep(0.2)


def crear_temporal(padre: Path) -> Path:
    """Directorio único con ACL heredada; evita mkdir(0700) de mkdtemp en Windows."""
    tmp = padre / f".mathcad-print-{uuid4().hex}"
    tmp.mkdir()  # modo predeterminado, no 0700; nunca reutilizar un directorio
    return tmp


def exportar(archivo: Path, app, convertir_hoja, descartar, bombear,
             timeout: float = 30, pendientes: list[Path] | None = None) -> tuple[Path, int]:
    """Abre una copia, exporta, cierra sin guardar y publica el PDF validado."""
    archivo = archivo.resolve(strict=True)
    destino = archivo.parent / "print" / archivo.with_suffix(".pdf").name
    firma = sha256(archivo.read_bytes()).digest()
    # Mismo volumen para reemplazo atómico; mismo nombre para encabezados.
    tmp = crear_temporal(archivo.parent)
    conservar = False
    try:
        copia = tmp / archivo.name
        pdf = tmp / destino.name
        copyfile(archivo, copia)
        if sha256(copia.read_bytes()).digest() != firma:
            raise RuntimeError("El MCDX cambió durante la copia.")
        hoja = app.Open(str(copia))
        if hoja is None:
            raise RuntimeError("Mathcad no pudo abrir la copia de trabajo.")
        try:
            # Si CastTo falla, se conserva la referencia inicial para el cierre.
            hoja = convertir_hoja(hoja)
            if Path(str(hoja.FullName)).resolve() != copia.resolve():
                # No cerrar un documento distinto que podría ser del usuario.
                hoja = None
                raise CierreFallido("Mathcad devolvió un documento distinto a la copia.")
            hoja.WorksheetWorkingDirectory = str(archivo.parent)
            hoja.SaveAs(str(pdf))
            # Esperar una salida válida antes de cerrar la hoja.
            esperar_pdf_bytes(pdf, bombear, timeout)
        finally:
            if hoja is not None:
                try:
                    hoja.Close(descartar)
                    if hoja.IsOpen():
                        raise RuntimeError("La hoja sigue abierta.")
                except Exception as exc:
                    raise CierreFallido(f"No se pudo cerrar la copia: {exc}") from exc
                finally:
                    hoja = None
        # La impresión puede terminar de vaciar su búfer tras Close.
        datos_pdf, paginas = esperar_pdf_bytes(pdf, bombear, timeout)
        if sha256(archivo.read_bytes()).digest() != firma:
            raise RuntimeError("El MCDX original cambió durante la exportación.")
        paginas = validar_bytes_pdf(datos_pdf, pdf, renderizar=True)
        # No abrir el PDF de la impresora desde MuPDF: trabajar en memoria.
        with pymupdf.open(stream=datos_pdf, filetype="pdf") as doc:
            if doc.page_count != paginas:
                raise ValueError("El PDF cambió durante la exportación.")
            publicar_pdf(doc, destino)
    except CierreFallido:
        conservar = True
        print(f"  Copia conservada para diagnóstico: {tmp}")
        raise
    finally:
        if not conservar:
            if pendientes is not None:
                pendientes.append(tmp)
            else:
                limpiar_temporal(tmp, bombear)
    return destino, paginas


def imprimir_lote(archivos, app, convertir_hoja, descartar, bombear,
                  timeout: float = 30, pendientes: list[Path] | None = None) -> int:
    correctos = 0
    errores = []
    for i, archivo in enumerate(archivos, 1):
        print(f"[{i}/{len(archivos)}] {archivo.name}", flush=True)
        try:
            destino, paginas = exportar(archivo, app, convertir_hoja, descartar,
                                        bombear, timeout, pendientes)
            print(f"  OK: {destino} ({paginas} páginas)", flush=True)
            correctos += 1
        except Exception as exc:
            errores.append((archivo.name, str(exc)))
            print(f"  ERROR: {exc}", flush=True)
            if isinstance(exc, (CierreFallido, PublicacionPDFError)):
                print("Lote interrumpido: revisar el error antes de continuar.")
                break
    print(f"\nPDF publicados: {correctos}/{len(archivos)}")
    for nombre, error in errores:
        print(f"  {nombre}: {error}")
    if correctos != len(archivos):
        print("Revisar salidas anteriores: los PDF no regenerados no se sustituyeron.")
    return int(correctos != len(archivos))


def imprimir(archivos) -> int:
    """Inicializa COM una sola vez, sin cambiar la impresora ni cerrar otras hojas."""
    import pythoncom
    import win32print
    from win32com.client import CastTo, constants
    from win32com.client.gencache import EnsureDispatch

    app = None
    pendientes: list[Path] = []
    pythoncom.CoInitialize()
    try:
        impresoras = win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL, None, 2)
        if not any("microsoft print to pdf" in ((p.get("pPrinterName") or "").casefold(),
                                                  (p.get("pDriverName") or "").casefold())
                   for p in impresoras):
            raise RuntimeError("Active Microsoft Print to PDF en Windows.")
        app = EnsureDispatch("MathcadPrime.Application")
        print(f"Mathcad Prime: {app.GetVersion()}")
        return imprimir_lote(archivos, app,
                             lambda h: CastTo(h, "IMathcadPrimeWorksheet3"),
                             constants.SaveOption_spDiscardChanges,
                             pythoncom.PumpWaitingMessages, pendientes=pendientes)
    except Exception as exc:
        print(f"ERROR de impresión: {exc}")
        return 1
    finally:
        # No Quit/CloseAll: la sesión COM podría pertenecer al usuario.
        app = None
        pythoncom.CoUninitialize()
        # Esperar a que se liberen los archivos sin cerrar sesiones ajenas.
        for tmp in pendientes:
            limpiar_temporal(tmp, lambda: None)
