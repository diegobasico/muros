import math
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLANTILLA = ROOT / "templates" / "mathcad" / "plantilla.mcdx"
OUTPUT = ROOT / "output" / "mathcad"

NS = {
    "ws": "http://schemas.mathsoft.com/worksheet50",
    "ml": "http://schemas.mathsoft.com/math50",
}

# Variable: (ID de región, identificador en Mathcad)
REGIONES = {
    "Hp": (2, "Hp"),
    "bp": (3, "bp"),
    "t": (4, "t"),
    "bh": (5, "bh"),
    "bk": (6, "bk"),
    "bf1": (7, "bf1"),
    "dk": (8, "dk"),
    "bf2": (9, "bf2"),
    "phi": (19, "ϕ"),
    "qadm": (38, "qadm"),
    "Es": (40, "Es"),
}


def actualizar_xml(xml, valores):
    raiz = ET.fromstring(xml)

    for clave, (rid, esperado) in REGIONES.items():
        definicion = raiz.find(
            f".//ws:region[@region-id='{rid}']/ws:math/ml:define",
            NS,
        )

        # Validar que la región corresponda a la variable
        if definicion is None:
            raise ValueError(f"Región inexistente: {rid}")

        identificador = "".join(definicion[0].itertext())

        if identificador != esperado:
            raise ValueError(
                f"Región {rid}: se esperaba {esperado}, se encontró {identificador}"
            )

        if definicion[1].find("ml:real", NS) is None:
            raise ValueError(f"Entrada no numérica: {clave}")

        valor = float(valores[clave])

        if not math.isfinite(valor):
            raise ValueError(f"Valor inválido: {clave}")

        patron = (
            rb'<region\b[^>]*\bregion-id="'
            + str(rid).encode()
            + rb'"[^>]*>.*?</region>'
        )

        def cambiar(m):
            bloque, n = re.subn(
                rb"(<ml:real>)[^<]+(</ml:real>)",
                lambda x: x[1] + f"{valor:.2f}".encode() + x[2],
                m[0],
                count=1,
            )

            if n != 1:
                raise ValueError(f"No se pudo modificar {clave}")

            return bloque

        xml, n = re.subn(patron, cambiar, xml, flags=re.S)

        if n != 1:
            raise ValueError(f"Error en región {rid}")

    return xml


def generar(muro, mejor):
    if mejor is None:
        return None

    valores = {
        **mejor,
        "Hp": muro["Hp"],
        "phi": muro["phi"],
        "qadm": muro["qadm"],
        "Es": muro["Es"],
    }

    OUTPUT.mkdir(parents=True, exist_ok=True)

    destino = OUTPUT / f"{muro['nombre']}.mcdx"

    with zipfile.ZipFile(PLANTILLA, "r") as origen:
        xml = actualizar_xml(
            origen.read("mathcad/worksheet.xml"),
            valores,
        )

        with zipfile.ZipFile(destino, "w") as salida:
            for archivo in origen.infolist():
                contenido = (
                    xml
                    if archivo.filename == "mathcad/worksheet.xml"
                    else origen.read(archivo)
                )

                salida.writestr(archivo, contenido)

    with zipfile.ZipFile(destino) as archivo:
        if archivo.testzip() is not None:
            raise IOError(f"Archivo corrupto: {destino}")

    print(f"Mathcad generado (pendiente de recálculo): {destino}")

    return destino
