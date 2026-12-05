import csv
import math
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import time
import hashlib
import zipfile
import argparse

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output" / "mathcad"

TOL_FS = 0.001
RESUMEN = ROOT / "output" / "optimizer" / "resumen_DE.csv"

CAMPOS_FS = (
    "FSds1",
    "FSds2",
    "FSde1",
    "FSde2",
    "FSvs1",
    "FSvs2",
    "FSve1",
    "FSve2",
)

NS = {
    "ws": "http://schemas.mathsoft.com/worksheet50",
    "ml": "http://schemas.mathsoft.com/math50",
    "res": "http://schemas.mathsoft.com/result10",
}


# Tiempo de espera para el recálculo completo (segundos)
tiempo_calculo = 15


def esperar(segundos):
    import pythoncom

    fin = time.monotonic() + segundos

    while time.monotonic() < fin:
        pythoncom.PumpWaitingMessages()
        time.sleep(0.10)


def recalcular(hoja):
    hoja.ResumeCalculation()
    hoja.Synchronize()
    esperar(tiempo_calculo)


def firma_resultados(archivo):
    with zipfile.ZipFile(archivo) as z:
        partes = [
            n for n in z.namelist() if n.endswith("/result.xml") or n == "result.xml"
        ]

        if not partes:
            raise RuntimeError(f"No se encontró result.xml en {archivo.name}")

        return hashlib.sha256(z.read(partes[0])).hexdigest()


def leer_fs(archivo) -> dict[str, float]:
    with ZipFile(archivo) as z:
        ws = ET.fromstring(z.read("mathcad/worksheet.xml"))
        res = ET.fromstring(z.read("mathcad/result.xml"))

    # Localizar la evaluación de la variable FS
    refs = [
        m.get("resultRef")
        for m in ws.findall(".//ws:math", NS)
        if m.findtext("ml:eval/ml:id", namespaces=NS) == "FS"
    ]

    if len(refs) != 1 or not refs[0]:
        raise ValueError("No se identificó la evaluación FS.")

    resultado = res.find(f"res:resultData[@result-id='{refs[0]}']", NS)

    if resultado is None:
        raise ValueError("No se encontraron los resultados FS.")

    if resultado.get("calculation-status") != "Synchronized":
        raise ValueError("Resultados FS no sincronizados.")

    matriz = resultado.find("ml:result/ml:matrix", NS)

    if matriz is None or (matriz.get("rows"), matriz.get("cols")) != ("5", "5"):
        raise ValueError("Matriz FS inesperada.")

    celdas = list(matriz)

    encabezados = [celdas[i].text for i in (0, 5, 10, 15, 20)]

    casos = [c.text for c in celdas[1:5]]

    if encabezados != ["Caso", "FS desl", "Check", "FS volt", "Check"] or casos != [
        "Estático s/tráfico",
        "Estático c/tráfico",
        "Sismo s/tráfico",
        "Sismo c/tráfico",
    ]:
        raise ValueError("Estructura FS inesperada.")

    # Mathcad almacena las matrices por columnas
    valores: list[float] = []

    for i in (*range(6, 10), *range(16, 20)):
        texto = celdas[i].text

        if texto is None:
            raise ValueError(f"Celda FS vacía: índice {i}")

        valores.append(float(texto))

    if not all(math.isfinite(v) for v in valores):
        raise ValueError("Factores de seguridad no finitos.")

    return dict(zip(CAMPOS_FS, valores))


def verificar(archivos):

    with RESUMEN.open(encoding="utf-8-sig") as f:
        referencia = {d["Muro"].strip(): d for d in csv.DictReader(f, delimiter=";")}

    discrepancias = []

    print(f"\n{'=' * 60}")
    print("VALIDACIÓN CRUZADA PYTHON - MATHCAD")
    print(f"Tolerancia absoluta: {TOL_FS}")
    print(f"{'=' * 60}\n")

    print(f"{'Muro':>8} {'Error máx.':>12} {'Estado':>15}")

    for archivo in archivos:
        nombre = archivo.stem

        try:
            fs_mc: dict[str, float] = leer_fs(archivo)

            fs_py: dict[str, float] = {
                c: float(referencia[nombre][c]) for c in CAMPOS_FS
            }

            if not all(math.isfinite(v) for v in fs_py.values()):
                raise ValueError("FS de Python no finitos.")

            diferencias: dict[str, float] = {
                c: abs(fs_mc[c] - fs_py[c]) for c in CAMPOS_FS
            }

            error_max = max(diferencias.values())
            cumple = error_max <= TOL_FS

            estado = "OK" if cumple else "DISCREPANCIA"

            print(f"{nombre:>8} {error_max:12.6f} {estado:>15}")

            if not cumple:
                discrepancias.append(nombre)

                for c, error in diferencias.items():
                    if error > TOL_FS:
                        print(
                            f"  {c}: "
                            f"Python={fs_py[c]:.6f} | "
                            f"Mathcad={fs_mc[c]:.6f} | "
                            f"Error={error:.6f}"
                        )

        except Exception as e:
            discrepancias.append(nombre)
            print(f"{nombre:>8} ERROR: {e}")

    print(f"\nMuros verificados: {len(archivos)}")
    print(f"Discrepancias o errores: {len(discrepancias)}")

    return discrepancias


def main(argv=None):
    parser = argparse.ArgumentParser(description="Recalcula hojas Mathcad o las exporta a PDF.")
    parser.add_argument("--limit", type=int, default=None, help="Procesa solo las primeras N hojas.")
    parser.add_argument("--print", action="store_true", dest="imprimir", help="Exporta a PDF sin guardar cambios en los MCDX.")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit debe ser mayor que cero.")

    archivos = sorted(
        p for p in OUTPUT.glob("*")
        if p.is_file() and p.suffix.lower() == ".mcdx" and not p.name.startswith("~")
    )

    if args.limit is not None:
        archivos = archivos[: args.limit]

    if not archivos:
        print("No se encontraron hojas de Mathcad.")
        return 1

    if args.imprimir:
        from .mathcad_print import imprimir

        return imprimir(archivos)

    import pythoncom
    from win32com.client import CastTo, constants
    from win32com.client.gencache import EnsureDispatch

    pythoncom.CoInitialize()

    app = None
    hoja = None
    correctos = 0
    errores = []
    procesados = []

    try:
        app = EnsureDispatch("MathcadPrime.Application")
        app.Visible = False

        guardar = constants.SaveOption_spSaveChanges
        descartar = constants.SaveOption_spDiscardChanges
        preguntar = constants.SaveOption_spPromptToSaveChanges

        print(f"Mathcad Prime: {app.GetVersion()}")
        print(f"Hojas encontradas: {len(archivos)}")

        for i, archivo in enumerate(archivos, 1):
            hoja = None

            print(f"\n[{i}/{len(archivos)}] {archivo.name}")

            try:
                # Abrir y convertir a la interfaz COM correcta
                firma_anterior = firma_resultados(archivo)

                hoja = app.Open(str(archivo.resolve()))

                if hoja is None:
                    raise RuntimeError("No se pudo abrir la hoja.")

                hoja = CastTo(
                    hoja,
                    "IMathcadPrimeWorksheet3",
                )

                # Forzar recálculo completo
                print("Recalculando (Ctrl+F5)...")
                recalcular(hoja)

                # Guardar y cerrar
                print("Guardando...")
                hoja.Modified = True
                hoja.Close(guardar)
                hoja = None

                procesados.append(archivo)

                esperar(1)

                # Comprobar resultados almacenados
                firma_nueva = firma_resultados(archivo)

                if firma_anterior != firma_nueva:
                    print("OK: contenido de resultados actualizado.")
                else:
                    print("ADVERTENCIA: los resultados almacenados no han cambiado.")

                correctos += 1

                print("OK")

            except Exception as e:
                errores.append((archivo.name, str(e)))
                print(f"ERROR: {e}")

                if hoja is not None:
                    try:
                        hoja.Close(descartar)
                    except Exception as cierre:
                        print(f"Error al cerrar: {cierre}")

            finally:
                hoja = None

        if not errores:
            try:
                app.Quit(preguntar)
            except Exception as e:
                print(f"Advertencia al cerrar Mathcad: {e}")
        else:
            print("\nMathcad permanece abierto para diagnóstico.")

    finally:
        hoja = None
        app = None
        pythoncom.CoUninitialize()

    print(f"\n{'=' * 60}")
    print("RESUMEN DE RECÁLCULO")
    print(f"{'=' * 60}")
    print(f"Procesados: {correctos}/{len(archivos)}")
    print(f"Errores: {len(errores)}")

    for nombre, error in errores:
        print(f"  {nombre}: {error}")

    discrepancias = verificar(procesados)

    return int(bool(errores or discrepancias))


def cli():
    return main()


if __name__ == "__main__":
    raise SystemExit(cli())
