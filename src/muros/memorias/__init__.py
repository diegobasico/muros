"""Generador de memorias: uv run memorias."""
import subprocess
from functools import lru_cache
from shutil import which
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError, fromstring, tostring

import pymupdf
from PIL import Image, ImageChops, ImageOps

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from weasyprint import HTML

from ..model.mathcad import Hoja, convertir
from .formulas import formulaciones
from base64 import b64encode
from argparse import ArgumentParser
from tomllib import load
from math import isclose, tan, radians
from io import BytesIO
from zipfile import ZipFile
from collections import Counter


BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
ASSETS = BASE / "assets"
PLANTILLAS = ROOT / "output" / "mathcad"
SALIDA = ROOT / "output" / "memorias"
SAP2000 = ROOT / "output" / "sap2000"

# Variables de la plantilla agrupadas por unidad de presentación.
CAMPOS = {
    "m": "Hp bp bh bf1 bf2 t bk dk bw B H hwr hwf dtraf xb xf xk xr xq zE",
    "cm": "sadm recubrimiento",
    "mm": "ϕbarra",
    "deg": "ϕ ϕ'rell δb θE",
    "(kgf/cm^2)": "c c'rell qadm Es f'c f'y",
    "(kN/m^3)": "γrell γsat γ'f γw γc ks kh_base",
    "kPa": "q G",
    "(kN/m)": "Ps Pq Pwr Pwf U Wb Wf Wk Wr Wq V0 Ppf Ppk PE",
    "kN": "Ms Mq Mwr Mwf MU Mpf Mpk MV0",
    "": "ν μ Ka Kp KAE PGA FPGA As khE kvE ηS ηE If ϕcortante FSdS FSvS FSdE FSvE DCeU",
}


class ErrorFormulas(ValueError):
    """Fallo común a todas las memorias; no debe repetirse por cada muro."""


def verificar_dependencias_latex() -> str:
    latexmk = which("latexmk")
    if latexmk is None or which("lualatex") is None:
        raise ErrorFormulas(
            "Se requiere latexmk y lualatex en PATH. "
            "Instalar TeX Live con standalone, amsmath y amssymb."
        )
    return latexmk


def ejecutar_latex(comando: list[str], carpeta: Path) -> None:
    try:
        subprocess.run(comando, cwd=carpeta, check=True, timeout=120,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       encoding="utf-8", errors="replace")
    except subprocess.CalledProcessError as exc:
        raise ErrorFormulas(f"Error al ejecutar {comando[0]}:\n{exc.stdout}") from exc
    except subprocess.TimeoutExpired as exc:
        raise ErrorFormulas(f"Tiempo límite agotado al ejecutar {comando[0]}.") from exc
    except OSError as exc:
        raise ErrorFormulas(f"No se pudo ejecutar {comando[0]}: {exc}") from exc


@lru_cache(maxsize=16)
def renderizar_formulas_svg(formulas: tuple[str, ...]) -> tuple[str, ...]:
    """Una página por grupo; conversión vectorial con MuPDF integrado en Python."""
    if not formulas:
        return ()
    latexmk = verificar_dependencias_latex()
    grupos_tex = [r"\begin{formula}$\displaystyle\begin{gathered}" + tex
                  + r"\end{gathered}$\end{formula}" for tex in formulas]
    documento = "\n".join([
        r"\documentclass[10pt,border=2pt,multi=formula]{standalone}",
        r"\usepackage{amsmath,amssymb}",
        r"\newenvironment{formula}{}{}",
        r"\begin{document}", *grupos_tex, r"\end{document}",
    ])
    try:
        with TemporaryDirectory() as directorio:
            carpeta = Path(directorio)
            (carpeta / "formula.tex").write_text(documento, encoding="utf-8")
            ejecutar_latex([latexmk, "-norc", "-lualatex", "-interaction=nonstopmode",
                            "-halt-on-error", "formula.tex"], carpeta)
            resultados = []
            with pymupdf.open(str(carpeta / "formula.pdf")) as pdf:
                if pdf.page_count != len(formulas):
                    raise ErrorFormulas(
                        f"Se esperaban {len(formulas)} páginas de fórmulas; "
                        f"se obtuvieron {pdf.page_count}."
                    )
                for pagina in pdf:
                    svg = pagina.get_svg_image(text_as_path=True)
                    raiz = fromstring(svg)
                    if raiz.tag != "{http://www.w3.org/2000/svg}svg" or not any(
                        nodo.tag in {"{http://www.w3.org/2000/svg}path", "{http://www.w3.org/2000/svg}use"}
                        for nodo in raiz.iter()
                    ):
                        raise ErrorFormulas("Se obtuvo un SVG sin contenido vectorial.")
                    resultados.append("data:image/svg+xml;base64," + b64encode(svg.encode("utf-8")).decode("ascii"))
        return tuple(resultados)
    except ErrorFormulas:
        raise
    except (OSError, RuntimeError, ValueError, ParseError) as exc:
        raise ErrorFormulas(f"No se pudieron generar los SVG de las fórmulas: {exc}") from exc


def preparar_grupos_formula(dentellon: bool):
    # Las dos variantes comparten siete grupos; se compilan todas las expresiones
    # únicas en una sola ejecución y se reutilizan para todos los muros.
    grupos = formulaciones(dentellon)
    unicas = tuple(dict.fromkeys(
        r"\\[2pt]".join(g["formulas"])
        for variante in (True, False) for g in formulaciones(variante)
    ))
    imagenes = dict(zip(unicas, renderizar_formulas_svg(unicas), strict=True))
    return [{**g, "formulas_svg": [imagenes[r"\\[2pt]".join(g["formulas"])]]} for g in grupos]


def recortar_captura_sap2000(imagen: Image.Image) -> Image.Image:
    """Elimina marcos finos grises y márgenes blancos de las vistas de SAP2000."""
    rgba = imagen.convert("RGBA")
    base = Image.new("RGB", rgba.size, "white")
    base.paste(rgba, mask=rgba.getchannel("A"))

    def es_marco(linea: Image.Image) -> bool:
        # Un marco es una línea casi íntegramente gris y no blanca.
        # No se eliminan líneas de colores, como la escala de resultados.
        r, g, b = linea.split()
        maximo = ImageChops.lighter(ImageChops.lighter(r, g), b)
        minimo = ImageChops.darker(ImageChops.darker(r, g), b)
        neutro = ImageChops.subtract(maximo, minimo).point(
            lambda p: 255 if p <= 15 else 0)
        oscuro = maximo.point(lambda p: 255 if p < 240 else 0)
        mascara = ImageChops.multiply(neutro, oscuro)
        return mascara.histogram()[255] >= 0.98 * linea.width * linea.height

    # Limitar la búsqueda a unos pocos píxeles externos.
    limite = min(8, max(1, min(base.size) // 100))
    for lado in ("arriba", "izquierda", "abajo", "derecha"):
        for _ in range(limite):
            w, h = base.size
            if min(w, h) <= 2:
                break
            borde, interior = {
                "arriba": ((0, 0, w, 1), (0, 1, w, h)),
                "izquierda": ((0, 0, 1, h), (1, 0, w, h)),
                "abajo": ((0, h-1, w, h), (0, 0, w, h-1)),
                "derecha": ((w-1, 0, w, h), (0, 0, w-1, h)),
            }[lado]
            if not es_marco(base.crop(borde)):
                break
            base = base.crop(interior)

    # Detectar contenido sobre fondo blanco sin confundir artefactos leves
    # con el modelo. Se conserva el contorno completo de la leyenda.
    r, g, b = base.split()
    minimo = ImageChops.darker(ImageChops.darker(r, g), b)
    contenido = minimo.point(lambda p: 255 if p < 235 else 0)
    caja = contenido.getbbox()
    if caja is None:
        return base
    margen = max(3, round(min(base.size) * 0.01))
    return ImageOps.expand(base.crop(caja), border=margen, fill="white")


def captura_sap2000(muro: str) -> str | None:
    """Carga y recorta el PNG homónimo sin modificar el original."""
    archivo = SAP2000 / f"{muro}.png"
    try:
        datos = archivo.read_bytes()
        with Image.open(BytesIO(datos), formats=["PNG"]) as imagen:
            imagen.load()
            recortada = recortar_captura_sap2000(imagen)
            buffer = BytesIO()
            recortada.save(buffer, format="PNG", optimize=True)
            datos = buffer.getvalue()
    except FileNotFoundError:
        print(f"WARNING: {muro}: no se encontró {archivo}; se generará la memoria sin captura de SAP2000.", flush=True)
        return None
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        print(f"WARNING: {muro}: PNG no utilizable ({archivo}: {exc}); se generará la memoria sin captura de SAP2000.", flush=True)
        return None
    return "data:image/png;base64," + b64encode(datos).decode("ascii")


def contexto(hoja, archivo, _datos, config, demo=False):
    v = {k: hoja.valor(k, u) for u, claves in CAMPOS.items() for k in claves.split()}
    if min(v["bk"], v["dk"]) < 0 or ((v["bk"] == 0) != (v["dk"] == 0)):
        raise ValueError("Geometría de dentellón inconsistente. Revisar bₖ y dₖ.")
    hay_dentellon = v["dk"] > 0
    for clave, esperado in [("B", v["bp"]+v["bf1"]+v["bh"]), ("H", v["Hp"]+v["t"]), ("Wb", v["B"]*v["t"]*v["γc"]), ("G", convertir(v["Es"], "(kgf/cm^2)", "kPa")/(2*(1+v["ν"])) )]:
        if not isclose(v[clave], esperado, rel_tol=1e-7, abs_tol=1e-8):
            raise ValueError(f"Resultado inconsistente: {clave}; recalcular antes de publicar.")
    if min(v[k] for k in ("Hp", "B", "H", "t", "bh", "bf1", "bf2", "bw", "qadm", "Es", "sadm", "γrell")) <= 0 or not 0 <= v["ν"] < 0.5:
        raise ValueError("Parámetros geométricos o geotécnicos fuera de dominio.")
    if hay_dentellon:
        v["kh_dent"] = hoja.valor("kh_dent", "(kN/m^3)")

    def verificar(nombre, observado, esperado):
        if not isclose(observado, esperado, rel_tol=1e-7, abs_tol=1e-8):
            raise ValueError(f"Resultado inconsistente: {nombre}; recalcular antes de publicar.")
    verificar("μ", v["μ"], tan(radians(v["δb"])))
    verificar("V0", v["V0"], sum(v[k] for k in ("Wb", "Wf", "Wk", "Wr")))
    verificar("MV0", v["MV0"], sum(v[w]*v[x] for w,x in (("Wb","xb"),("Wf","xf"),("Wk","xk"),("Wr","xr"))))
    fs = hoja.tabla("FS", [str, "", str, "", str])
    dc = hoja.tabla("DC", [str, "", ""])
    contacto = hoja.tabla("Contacto", [str, "m", "m", str])
    vectores = [hoja.vector(k) for k in ("vq", "hq", "kh", "η")]
    casos, servicio = [], []
    for f, dc_fila, c, vq, hq, kh, eta in zip(fs, dc, contacto, *vectores, strict=True):
        if f[0] != dc_fila[0] or f[0] != c[0]:
            raise ValueError("Las tablas FS, DC y Contacto difieren en el orden de casos.")
        # Contraste de coherencia de los resultados tabulados, sin modificar el diseño.
        N = v["V0"] + vq*v["Wq"] - v["U"]
        if N <= 0:
            raise ValueError(f"{f[0]}: reacción vertical no positiva.")
        verificar(f"{f[0]} B/6", c[2], v["B"]/6)
        xR = v["B"]/2 - c[1]
        if not 0 < xR < v["B"]:
            raise ValueError(f"{f[0]}: resultante fuera de la base.")
        qmax = N/v["B"]*(1+6*abs(c[1])/v["B"]) if abs(c[1]) <= c[2] else 2*N/(3*min(xR,v["B"]-xR))
        verificar(f"{f[0]} presión", dc_fila[1]*v["qadm"], convertir(qmax,"kPa","(kgf/cm^2)"))
        qeq = N/v["B"] if abs(c[1]) <= c[2] else N/(v["B"]-2*abs(c[1]))
        verificar(f"{f[0]} asentamiento", dc_fila[2]*v["sadm"]/100, qeq*v["B"]*(1-v["ν"]**2)/convertir(v["Es"],"(kgf/cm^2)","kPa")*v["If"])
        for valor, estado, minimo in [(f[1],f[2],v["FSdS"] if kh == 0 else v["FSdE"]),(f[3],f[4],v["FSvS"] if kh == 0 else v["FSvE"])]:
            if estado.casefold() != ("cumple" if valor >= minimo else "no cumple"):
                raise ValueError(f"{f[0]}: estado de estabilidad inconsistente.")
        casos.append((f[0], vq, hq, kh, eta, f[1], f[2], f[3], f[4]))
        # Mathcad guarda dos relaciones D/C. Se recuperan las magnitudes en la unidad indicada.
        servicio.append((f[0], c[1], c[2], c[3], dc_fila[1]*v["qadm"], dc_fila[1],
                         dc_fila[2]*v["sadm"]*10, dc_fila[2]))

    cortes = []
    for elemento in ("pantalla", "talón", "dentellón"):
        if elemento == "dentellón" and not hay_dentellon:
            continue
        d = hoja.valor("d" + elemento, "m")
        vr = hoja.valor("VR_" + elemento, "kN")
        relacion = hoja.valor(f"VU_{elemento}/VR_{elemento}")
        # Para el dentellón, VU es una definición sin evaluación visible en la hoja.
        vu = relacion * vr if elemento == "dentellón" else hoja.valor("VU_" + elemento, "kN")
        if elemento != "dentellón" and vr > 0:
            verificar(f"{elemento} D/C", relacion, vu/vr)
        estado = "Revisar sección" if min(d, vr) <= 0 else ("Cumple" if 0 <= relacion <= 1 else "No cumple")
        cortes.append((elemento.capitalize(), d, vu, vr, relacion, estado))
    v["heq"] = v["q"] / v["γrell"]
    for k in ("ca", "cp"):
        v[k] = hoja.valor(k, "kPa")
    ctx = dict(
        muro=archivo.stem,
        v=v,
        casos=casos,
        servicio=servicio,
        cortes=cortes,
        dentellon=hay_dentellon,
        demo=demo,
        proyecto=config["proyecto"],
        normas=config["normas"],
        grupos=preparar_grupos_formula(hay_dentellon),
    )
    ctx.update(tablas(v, casos, servicio, cortes, hay_dentellon))
    ctx["resumen"] = dict(
        fsd=min(casos, key=lambda r: r[5]), fsv=min(casos, key=lambda r: r[7]),
        presion=max(servicio, key=lambda r: r[4]), asentamiento=max(servicio, key=lambda r: r[6]),
        cortante=max(cortes, key=lambda r: r[4]))
    ctx["alerta_contacto"] = v["DCeU"] > 1
    ctx["figura"] = "data:image/svg+xml;base64," + b64encode((ASSETS / "seccion.svg").read_bytes()).decode()
    ctx["captura_sap2000"] = None if demo else captura_sap2000(archivo.stem)
    return ctx


def tabla(titulo, columnas, filas):
    return dict(titulo=titulo, columnas=columnas, filas=filas)


def tablas(v, casos, servicio, cortes, dentellon):
    def f(x, d=3): return f"{x:.{d}f}" if isinstance(x, (float, int)) else x
    def param(titulo, especificaciones):
        return tabla(titulo, ["Parámetro", "Valor", "Unidad"],
                     [(nombre, f(v[k], d), unidad) for nombre, k, unidad, d in especificaciones])
    def datos(titulo, cols, rows):
        return tabla(titulo, cols, [[f(x) for x in r] for r in rows])
    geo = param("Dimensiones", [(n,k,"m",2) for n,k in [
        ("Altura de pantalla (Hp)","Hp"),("Altura total (H)","H"),("Pantalla al pie (bf1)","bf1"),
        ("Pantalla en corona (bf2)","bf2"),("Puntera (bp)","bp"),("Talón (bh)","bh"),("Base (B)","B"),
        ("Espesor de zapata (t)","t"),("Ancho de dentellón (bk)","bk"),("Profundidad de dentellón (dk)","dk"),("Longitud de paño (bw)","bw")]])
    fund = param("Parámetros del suelo de fundación", [
        ("Ángulo de fricción (φ)","ϕ","°",2),("Cohesión (c)","c","kgf/cm²",2),
        ("Peso específico efectivo frontal (γ′f)","γ'f","kN/m³",2),("Peso específico saturado (γsat)","γsat","kN/m³",2),
        ("Presión admisible (qadm)","qadm","kgf/cm²",2),("Módulo elástico (Es)","Es","kgf/cm²",2),
        ("Coeficiente de Poisson (ν)","ν","—",2),("Asentamiento admisible (sadm)","sadm","cm",2),
        ("Altura de agua frontal (hwf)","hwf","m",2),("Fricción de interfaz (δb)","δb","°",2),
        ("Coeficiente de fricción (μ)","μ","—",4),("Adhesión calculada (ca)","ca","kPa",3),("Cohesión pasiva calculada (cp)","cp","kPa",3)])
    rell = param("Parámetros del relleno", [("Ángulo de fricción (φ′rell)","ϕ'rell","°",2),
        ("Cohesión (c′rell)","c'rell","kgf/cm²",2),("Peso específico sobre agua (γrell)","γrell","kN/m³",2),
        ("Peso específico saturado compartido (γsat)","γsat","kN/m³",2),("Altura de agua en trasdós (hwr)","hwr","m",2),
        ("Peso específico del agua (γw)","γw","kN/m³",2)])
    acc = param("Coeficientes y sobrecarga", [("Coeficiente activo","Ka","—",4),("Coeficiente pasivo","Kp","—",4),
        ("Distancia del tránsito","dtraf","m",2),("Altura equivalente","heq","m",3),("Sobrecarga","q","kPa",3)])
    fuerzas = datos("Resultantes y momentos", ["Acción","Resultante (kN/m)","Momento (kN·m/m)"],
        [(n,v[p],v[m]) for n,p,m in [("Suelo activo","Ps","Ms"),("Tránsito horizontal","Pq","Mq"),
        ("Agua en trasdós","Pwr","Mwr"),("Agua frontal","Pwf","Mwf"),("Subpresión","U","MU"),
        ("Pasivo frente a zapata","Ppf","Mpf"),("Pasivo frente a dentellón","Ppk","Mpk")]])
    pesos = datos("Pesos y brazos", ["Componente","Peso (kN/m)","Brazo (m)"],[(n,v[w],v[x]) for n,w,x in [
        ("Zapata","Wb","xb"),("Pantalla","Wf","xf"),("Dentellón","Wk","xk"),("Relleno","Wr","xr"),("Tránsito","Wq","xq")]]+
        [("Total permanente",v["V0"],v["MV0"]/v["V0"])])
    sismo = param("Parámetros pseudoestáticos", [(n,k,u,d) for n,k,u,d in [
        ("PGA/g","PGA","—",3),("Factor de sitio","FPGA","—",3),("As","As","—",4),("khE","khE","—",6),("kvE","kvE","—",3),
        ("Ángulo de inercia","θE","°",3),("Coeficiente activo sísmico","KAE","—",4),("Incremento activo","PE","kN/m",3),("Altura de aplicación","zE","m",3)]])
    combinaciones = datos("Combinaciones consideradas",["Caso","vq","hq","kh","η"],[r[:5] for r in casos])
    minimos = datos("Factores de seguridad mínimos",["Condición","Deslizamiento","Volteo"],[("Estática",v["FSdS"],v["FSvS"]),("Pseudoestática",v["FSdE"],v["FSvE"])])
    fs = datos("Factores de seguridad obtenidos",["Caso","FS desl.","Estado","FS volt.","Estado"],[(r[0],*r[5:]) for r in casos])
    contacto = datos("Contacto y capacidad portante",["Caso","e (m)","B/6 (m)","Contacto","q máx. (kgf/cm²)","D/C"],[r[:6] for r in servicio])
    asent = datos("Asentamientos",["Caso","s (mm)","s adm. (mm)","D/C"],[(r[0],r[6],v["sadm"]*10,r[7]) for r in servicio])
    balasto = param("Módulos de balasto e influencia",[("Factor de influencia","If","—",4),("Módulo de corte","G","kPa",2),
        ("Vertical de base","ks","kN/m³",2),("Horizontal de base","kh_base","kN/m³",2)]+([("Horizontal de dentellón","kh_dent","kN/m³",2)] if dentellon else []))
    materiales = param("Materiales y sección resistente",[("Resistencia del concreto","f'c","kgf/cm²",2),("Fluencia del acero","f'y","kgf/cm²",2),
        ("Peso específico del concreto","γc","kN/m³",2),("Recubrimiento","recubrimiento","cm",2),("Diámetro considerado","ϕbarra","mm",2),
        ("Factor de resistencia al cortante","ϕcortante","—",3),("Indicador de excentricidad mayorada","DCeU","—",3)])
    cort = datos("Verificación de cortante",["Elemento","d (m)","Vu (kN)","Vr (kN)","D/C","Estado"],cortes)
    return dict(geometria=geo,fundacion=fund,relleno=rell,secciones=[
        dict(titulo="Acciones y equilibrio",tablas=[acc,fuerzas,pesos]),
        dict(titulo="Estabilidad estática y pseudoestática",tablas=[sismo,combinaciones,minimos,fs]),
        dict(titulo="Capacidad portante, asentamientos y módulos de balasto",tablas=[contacto,asent,balasto]),
        dict(titulo="Resistencia por cortante",tablas=[materiales,cort], alerta=v["DCeU"] > 1)])


def publicar(archivo, html, salida):
    # En Windows un archivo movido conserva los permisos con los que nació.
    # Ambos archivos nuevos deben heredar los permisos de la carpeta de salida.
    token = uuid4().hex
    pdf = salida / (archivo.stem + ".pdf")
    pagina = pdf.with_suffix(".html")
    pdf_nuevo = salida / f".{token}.pdf.tmp"
    html_nuevo = salida / f".{token}.html.tmp"
    try:
        HTML(string=html, base_url=salida.as_uri() + "/").write_pdf(pdf_nuevo)
        html_nuevo.write_text(html, encoding="utf-8")
        with TemporaryDirectory(dir=salida) as tmp:
            respaldo = Path(tmp) / pagina.name
            if pagina.exists():
                pagina.replace(respaldo)
            try:
                html_nuevo.replace(pagina)
                pdf_nuevo.replace(pdf)
            except OSError:
                if respaldo.exists():
                    respaldo.replace(pagina)
                else:
                    pagina.unlink(missing_ok=True)
                raise
    finally:
        pdf_nuevo.unlink(missing_ok=True)
        html_nuevo.unlink(missing_ok=True)


def firma_cache(datos):
    with ZipFile(BytesIO(datos)) as z:
        return sha256(z.read("mathcad/result.xml")).hexdigest()


def firma_expresiones(datos):
    """Compara las expresiones y sus referencias, no metadatos del documento."""
    with ZipFile(BytesIO(datos)) as z:
        raiz = fromstring(z.read("mathcad/worksheet.xml"))
    return tuple((m.get("resultRef"), tostring(m[0])) for m in raiz.findall(".//{*}math") if len(m))


def cli(argv=None):
    parser = ArgumentParser(description="Regenera Mathcad, genera memorias e imprime anexos en un consolidado A4.")
    parser.add_argument("--plantillas", type=Path, default=PLANTILLAS)
    parser.add_argument("--salida", type=Path, default=SALIDA)
    parser.add_argument("--config", type=Path, default=ASSETS / "proyecto.toml")
    parser.add_argument("--archivo", type=Path, help="Archivo individual recalculado, en cualquier carpeta")
    parser.add_argument("--muro", action="append", help="Identificador de muro; repetible")
    parser.add_argument("--demo", action="store_true", help="Solo prueba con la plantilla maestra; salida separada")
    parser.add_argument("--mathcad", action="store_true", help="Alias de compatibilidad: el lote completo ya incluye Mathcad por defecto.")
    args = parser.parse_args(argv)
    if args.mathcad and (args.demo or args.archivo or args.muro):
        parser.error("--mathcad consolida todos los muros; no se combina con --demo, --archivo ni --muro.")
    lote_completo = not (args.demo or args.archivo or args.muro)
    maestro = ROOT / "templates" / "mathcad" / "plantilla.mcdx"
    salida = (args.salida if not args.demo or args.salida != SALIDA else ROOT / "output" / "memorias_demo").resolve()
    archivos = [maestro] if args.demo else sorted(p for p in args.plantillas.iterdir() if p.is_file() and p.suffix.lower() == ".mcdx" and not p.name.startswith("~") and (not args.muro or p.stem in args.muro)) if args.plantillas.is_dir() else []
    if args.archivo:
        if args.demo or args.muro:
            parser.error("--archivo no se combina con --demo ni --muro.")
        if not args.archivo.is_file() or args.archivo.suffix.lower() != ".mcdx":
            parser.error("--archivo requiere un .mcdx existente.")
        archivos = [args.archivo]
    if args.muro and not args.demo and set(args.muro) - {p.stem for p in archivos}:
        parser.error(f"Muros no encontrados: {sorted(set(args.muro) - {p.stem for p in archivos})}")
    if lote_completo:
        from ..parametros import cargar as cargar_parametros
        try:
            archivos = sorted(args.plantillas / f"{n}.mcdx" for n in cargar_parametros()["muros"])
        except (OSError, ValueError, KeyError) as exc:
            print(f"ERROR en parámetros maestros: {exc}")
            return 1
    elif not args.demo and not args.archivo and args.plantillas.resolve() == PLANTILLAS.resolve():
        from ..parametros import cargar as cargar_parametros
        from ..mathcad import verificar_entradas
        try:
            parametros = cargar_parametros()
            esperados = set(args.muro or parametros["muros"])
            if {p.stem for p in archivos} != esperados:
                raise ValueError("Las hojas no coinciden con el lote maestro; ejecutar uv run mathcad y retirar hojas obsoletas.")
            for archivo in archivos:
                verificar_entradas(archivo, parametros)
        except (OSError, ValueError, KeyError) as exc:
            print(f"ERROR: {exc}")
            return 1
    if not archivos:
        parser.error(f"No se encontraron muros para procesar en {args.plantillas}.")
    try:
        verificar_dependencias_latex()
    except ValueError as exc:
        parser.error(str(exc))
    with args.config.open("rb") as f:
        config = load(f)
    if lote_completo:
        from ..mathcad_run import main as recalcular_mathcad
        try:
            print("Recálculo y validación de Mathcad...", flush=True)
            if recalcular_mathcad([], archivos=archivos) != 0:
                print("Generación cancelada: falló el recálculo o la validación cruzada.")
                return 1
        except Exception as exc:
            print(f"ERROR de recálculo Mathcad: {exc}")
            return 1
    entorno = Environment(loader=FileSystemLoader(ASSETS), autoescape=True,
                          undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    plantilla = entorno.get_template("memoria.html")
    salida.mkdir(parents=True, exist_ok=True)
    errores = []
    entradas = {}
    for archivo in archivos:
        try:
            datos = archivo.read_bytes()
            entradas[archivo] = (datos, firma_cache(datos))
        except (OSError, BadZipFile, KeyError) as exc:
            errores.append(f"{archivo.name}: {exc}")
    grupos = Counter(firma for _, firma in entradas.values())
    datos_maestro = maestro.read_bytes() if maestro.exists() else None
    cache_maestro = firma_cache(datos_maestro) if datos_maestro else None
    for archivo, (datos, firma) in entradas.items():
        try:
            if not args.demo and firma == cache_maestro:
                if firma_expresiones(datos) != firma_expresiones(datos_maestro):
                    raise ValueError("Resultados idénticos al maestro con expresiones diferentes; recalcular.")
                print(f"Aviso: {archivo.name} coincide en expresiones y resultados con el maestro; verificar identificación del muro.")
            if not args.demo and grupos[firma] > 1:
                raise ValueError("Resultados idénticos a otro muro seleccionado; verificar identificación y recalcular.")
            ctx = contexto(Hoja(datos), archivo, datos, config, args.demo)
            html = plantilla.render(**ctx)
            publicar(archivo, html, salida)
            print(f"{archivo.name} -> {salida / (archivo.stem + '.pdf')}")
        except ErrorFormulas as exc:
            print(f"Generación interrumpida por error común de fórmulas (no se reintentará):\n{exc}")
            if errores:
                print("Errores anteriores:\n" + "\n".join(errores))
            return 1
        except (OSError, BadZipFile, ParseError, KeyError, ValueError, ZeroDivisionError) as exc:
            errores.append(f"{archivo.name}: {exc}")
    if errores:
        print("No regenerados (revisar cualquier salida anterior):\n" + "\n".join(errores))
        return 1
    # Una prueba o selección parcial no debe reemplazar el entregable completo.
    if not lote_completo:
        return 0
    from .entregable import consolidar
    try:
        from ..mathcad_print import imprimir
        print("Impresión de anexos Mathcad...", flush=True)
        if imprimir(archivos) != 0:
            print("Consolidación cancelada: no se imprimieron todas las hojas. "
                  "No se utilizarán PDF de impresiones anteriores.")
            return 1
        return consolidar(archivos, salida, mathcad=True)
    except Exception as exc:
        print(f"ERROR de consolidación: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
