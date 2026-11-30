"""Lectura de las definiciones y de los resultados guardados por Mathcad Prime."""
from io import BytesIO
from math import isfinite
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def tag(nodo):
    return nodo.tag.rsplit("}", 1)[-1]


def nombre(nodo):
    return "".join(nodo.itertext()).strip()


def numero(texto):
    valor = float(texto)
    if not isfinite(valor):
        raise ValueError(f"Resultado no finito: {texto}")
    return valor


def unidad(nodo):
    """Mantiene separados productos, cocientes y exponentes de la hoja."""
    if tag(nodo) == "id":
        return nombre(nodo)
    if tag(nodo) == "placeholder":
        return ""
    if tag(nodo) == "parens":
        return unidad(nodo[0])
    if tag(nodo) == "apply":
        op, a, b = nodo
        if tag(op) == "pow":
            return unidad(a) + "^" + nombre(b)
        if tag(op) == "div":
            return f"({unidad(a)}/{unidad(b)})"
        if tag(op) in {"mult", "scale"}:
            return f"({unidad(a)}*{unidad(b)})"
    raise ValueError(f"Unidad no reconocida: {ET.tostring(nodo, encoding='unicode')}")


# Magnitud, factor a la unidad base. Las conversiones se hacen antes de rotular una tabla.
UNIDADES = {
    "": ("número", 1), "deg": ("ángulo", 1), "rad": ("ángulo", 180 / 3.141592653589793),
    "m": ("longitud", 1), "cm": ("longitud", 0.01), "mm": ("longitud", 0.001),
    "kPa": ("presión", 1), "MPa": ("presión", 1000), "Pa": ("presión", 0.001),
    "(kgf/cm^2)": ("presión", 98.0665), "(kN/m^2)": ("presión", 1),
    "(kN/m^3)": ("peso específico", 1), "(kN/m)": ("fuerza por longitud", 1),
    "kN": ("fuerza", 1), "(kN*(m/m))": ("fuerza", 1), "((kN*m)/m)": ("fuerza", 1),
}


def convertir(valor, origen, destino):
    dim, factor = UNIDADES[origen]
    dim_dest, factor_dest = UNIDADES[destino]
    if dim != dim_dest:
        raise ValueError(f"Unidades incompatibles: {origen} y {destino}")
    return valor * factor / factor_dest


def literal(nodo):
    if tag(nodo) == "real":
        return numero(nodo.text), ""
    if tag(nodo) == "parens":
        return literal(nodo[0])
    if tag(nodo) == "apply":
        op = tag(nodo[0])
        if op == "degree_op":
            return numero(nodo[1].text), "deg"
        if op in {"mult", "scale"} and tag(nodo[1]) == "real":
            return numero(nodo[1].text), unidad(nodo[2])
        if op == "neg":
            valor, u = literal(nodo[1])
            return -valor, u
    raise ValueError("Se esperaba un dato literal o una evaluación guardada.")


def escalar(nodo, unidad_elegida=""):
    if tag(nodo) == "real":
        return numero(nodo.text), unidad_elegida
    if tag(nodo) == "unitedValue":
        refs = nodo.findall("{*}unitMonomial/{*}unitReference")
        if len(refs) == 1 and refs[0].get("unit") == "meter" and all(
            refs[0].get(k) == "1" for k in ("power-numerator", "power-denominator")
        ):
            return numero(nodo.findtext("{*}real")), "m"
    raise ValueError(f"Cantidad o unidad de resultado no reconocida: {tag(nodo)}")


class Hoja:
    def __init__(self, contenido):
        with ZipFile(BytesIO(contenido)) as archivo:
            hoja = ET.fromstring(archivo.read("mathcad/worksheet.xml"))
            cache = ET.fromstring(archivo.read("mathcad/result.xml"))
        self.definiciones = {}
        self.evaluaciones = {}
        self.resultados = {r.get("result-id"): r for r in cache}
        for region in hoja.findall(".//{*}math"):
            expr = region[0]
            ref = region.get("resultRef")
            if tag(expr) == "define" and tag(expr[0]) == "id":
                self.definiciones[nombre(expr[0])] = expr[1]
                if tag(expr[1]) == "eval":
                    self.evaluaciones[nombre(expr[0])] = ref, expr[1]
            elif tag(expr) == "eval":
                arg = expr[0]
                if tag(arg) == "id":
                    self.evaluaciones[nombre(arg)] = ref, expr
                elif tag(arg) == "apply" and tag(arg[0]) == "div":
                    self.evaluaciones[nombre(arg[1]) + "/" + nombre(arg[2])] = ref, expr

    def resultado(self, clave):
        ref, expr = self.evaluaciones[clave]
        dato = self.resultados[ref]
        valor = dato.find("{*}result")
        if dato.get("calculation-status") != "Synchronized" or valor is None or not len(valor) or dato.find("{*}engineErrors") is not None:
            raise ValueError(f"{clave}: resultado ausente, con error o sin actualizar. Recalcular y guardar en Mathcad.")
        return valor[0], expr

    def valor(self, clave, destino=""):
        try:
            if clave in self.evaluaciones:
                nodo, expr = self.resultado(clave)
                override = expr.find("{*}unitOverride")
                u = unidad(override[0]) if override is not None and len(override) else ""
                valor, origen = escalar(nodo, u)
            else:
                valor, origen = literal(self.definiciones[clave])
            return convertir(valor, origen, destino)
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"{clave}: {exc}") from exc

    def vector(self, clave):
        expr = self.definiciones[clave]
        matriz = expr.find(".//{*}matrix")
        if matriz is None or min(int(matriz.get(k)) for k in ("rows", "cols")) != 1:
            raise ValueError(f"{clave}: se esperaba un vector de casos.")
        return [self.valor(nombre(c)) if tag(c) == "id" else numero(c.text) for c in matriz]

    def tabla(self, clave, columnas):
        matriz, _ = self.resultado(clave)
        if tag(matriz) != "matrix":
            raise ValueError(f"{clave}: falta la matriz de resultados.")
        filas = int(matriz.get("rows"))
        if int(matriz.get("cols")) != len(columnas) or len(matriz) != filas * len(columnas) or filas < 2:
            raise ValueError(f"{clave}: cambió la estructura de la tabla.")
        # Las matrices de Prime se almacenan por columnas, incluida la cabecera.
        datos = []
        for i in range(1, filas):
            fila = []
            for j, destino in enumerate(columnas):
                celda = matriz[i + filas * j]
                if destino is str:
                    if tag(celda) != "str":
                        raise ValueError(f"{clave}: se esperaba texto en columna {j + 1}.")
                    fila.append(celda.text)
                else:
                    valor, origen = escalar(celda)
                    fila.append(convertir(valor, origen, destino))
            datos.append(fila)
        return datos
