from pathlib import Path
from tomllib import load
from zipfile import ZipFile
from io import BytesIO
from unittest import TestCase
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from tempfile import TemporaryDirectory
from muros.memorias import ASSETS, ROOT, contexto, cli, firma_cache, firma_expresiones
from muros.model.mathcad import Hoja
from muros.memorias.formulas import formulaciones


class MemoriasTest(TestCase):
    def setUp(self):
        self.maestro = ROOT / 'templates' / 'mathcad' / 'plantilla.mcdx'
        self.datos = self.maestro.read_bytes()
        with (ASSETS / 'proyecto.toml').open('rb') as f:
            self.cfg = load(f)

    def test_contexto(self):
        c = contexto(Hoja(self.datos), self.maestro, self.datos, self.cfg, True)
        self.assertEqual(c['v']['B'], c['v']['bp'] + c['v']['bf1'] + c['v']['bh'])
        self.assertEqual(len(c['casos']), 4)
        self.assertTrue(c['figura'].startswith('data:image/svg+xml;base64,'))
        self.assertLess(sum(len(g['formulas']) for g in c['grupos']), 30)
        self.assertTrue(all(g['formulas_svg'][0].startswith('data:image/svg+xml;base64,') for g in c['grupos']))
        self.assertNotEqual(c['fundacion']['filas'], c['relleno']['filas'])

    def test_admite_maestro_con_expresiones_identicas(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'M01.mcdx').write_bytes(self.datos)
            self.assertEqual(cli(['--archivo', str(p/'M01.mcdx'), '--salida', str(p/'out')]), 0)
            self.assertTrue((p/'out'/'M01.pdf').exists())

    def test_rechaza_resultados_obsoletos(self):
        # Las fórmulas generales son simbólicas; se conserva el control de caché.
        buffer = BytesIO()
        with ZipFile(BytesIO(self.datos)) as src, ZipFile(buffer, 'w') as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == 'mathcad/worksheet.xml':
                    data = data.replace(b'<ml:real>0.25</ml:real>', b'<ml:real>0.26</ml:real>')
                dst.writestr(name, data)
        self.assertEqual(firma_cache(self.datos), firma_cache(buffer.getvalue()))
        self.assertNotEqual(firma_expresiones(self.datos), firma_expresiones(buffer.getvalue()))
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/'M01.mcdx').write_bytes(buffer.getvalue())
            self.assertEqual(cli(['--archivo', str(p/'M01.mcdx'), '--salida', str(p/'out')]), 1)
            self.assertFalse((p/'out'/'M01.pdf').exists())

    def test_formulacion_general(self):
        con = formulaciones(True)
        sin = formulaciones(False)
        self.assertTrue(any("dentellón" in g["titulo"] for g in con))
        self.assertFalse(any("dentellón" in g["titulo"] for g in sin))
        self.assertTrue(any(r"\begin{cases}" in f for g in con for f in g["formulas"]))

    def test_estilos_estados(self):
        c = contexto(Hoja(self.datos), self.maestro, self.datos, self.cfg, True)
        fs = c['secciones'][1]['tablas'][-1]
        fs['filas'][0][2] = 'No Cumple'
        plantilla = Environment(loader=FileSystemLoader(ASSETS), autoescape=True,
                                undefined=StrictUndefined, trim_blocks=True,
                                lstrip_blocks=True).get_template('memoria.html')
        html = plantilla.render(**c)
        self.assertIn('class="estado-bad">No Cumple</td>', html)
        self.assertIn('class="estado-ok">Cumple</td>', html)

    def test_svg_vectorial_y_cache_compartida(self):
        from base64 import b64decode
        from unittest.mock import patch
        from xml.etree.ElementTree import fromstring
        from muros.memorias import preparar_grupos_formula, renderizar_formulas_svg, ejecutar_latex
        renderizar_formulas_svg.cache_clear()
        try:
            with patch('muros.memorias.ejecutar_latex', wraps=ejecutar_latex) as compilar:
                con = preparar_grupos_formula(True)
                sin = preparar_grupos_formula(False)
                self.assertEqual(compilar.call_count, 1)
            self.assertEqual(con[0]['formulas_svg'], sin[0]['formulas_svg'])
            for g in con + sin:
                svg = fromstring(b64decode(g['formulas_svg'][0].split(',', 1)[1]))
                self.assertEqual(svg.tag, '{http://www.w3.org/2000/svg}svg')
                self.assertTrue(svg.findall('.//{*}path'))
                self.assertFalse(svg.findall('.//{*}text'))
        finally:
            renderizar_formulas_svg.cache_clear()

    def test_error_comun_no_reintenta(self):
        from unittest.mock import patch
        from muros.memorias import ErrorFormulas
        # Simular dos archivos con firmas distintas para llegar a contexto.
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            for n in ('M01', 'M02'):
                (p / f'{n}.mcdx').write_bytes(self.datos)
            with patch('muros.memorias.firma_cache', side_effect=['a', 'b', 'maestro']), \
                 patch('muros.memorias.contexto', side_effect=ErrorFormulas('fallo simulado')) as ctx:
                self.assertEqual(cli(['--muro', 'M01', '--muro', 'M02', '--plantillas', str(p), '--salida', str(p / 'out')]), 1)
                self.assertEqual(ctx.call_count, 1)
                self.assertFalse(list((p / 'out').glob('*.pdf')))

    def test_captura_sap2000_png_opcional(self):
        from base64 import b64decode
        from contextlib import redirect_stdout
        from io import BytesIO, StringIO
        from unittest.mock import patch
        from PIL import Image, ImageDraw
        from muros.memorias import captura_sap2000
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            with patch('muros.memorias.SAP2000', p):
                original = Image.new('RGB', (600, 669), 'white')
                dibujo = ImageDraw.Draw(original)
                dibujo.rectangle((0, 0, 599, 668), outline='gray')
                dibujo.rectangle((100, 120, 499, 519), fill='blue')
                original.save(p / 'M04-A.png')
                bytes_originales = (p / 'M04-A.png').read_bytes()
                Image.new('RGB', (600, 669), 'blue').save(p / 'M01.jpg')
                (p / 'M02.png').write_bytes(b'no es un PNG')
                salida = StringIO()
                with redirect_stdout(salida):
                    captura = captura_sap2000('M04-A')
                    self.assertIsNone(captura_sap2000('M01'))
                    self.assertIsNone(captura_sap2000('M02'))
                self.assertIsNotNone(captura)
                with Image.open(BytesIO(b64decode(captura.split(',', 1)[1]))) as recorte:
                    self.assertEqual(recorte.size, (412, 412))
                    self.assertEqual(recorte.getpixel((0, 0)), (255, 255, 255))
                    self.assertEqual(recorte.getpixel((206, 206)), (0, 0, 255))
                self.assertEqual((p / 'M04-A.png').read_bytes(), bytes_originales)
                self.assertIn('WARNING: M01: no se encontró', salida.getvalue())
                self.assertIn('WARNING: M02: PNG no utilizable', salida.getvalue())
                self.assertEqual(salida.getvalue().count('se generará la memoria sin captura de SAP2000'), 2)

    def test_captura_sap2000_paginacion(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from PIL import Image
        import pymupdf
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'M01.mcdx').write_bytes(self.datos)
            args = ['--archivo', str(p / 'M01.mcdx'), '--salida', str(p / 'out')]
            with patch('muros.memorias.SAP2000', p):
                aviso = StringIO()
                with redirect_stdout(aviso):
                    self.assertEqual(cli(args), 0)
                self.assertIn('WARNING: M01:', aviso.getvalue())
                html = p / 'out' / 'M01.html'
                pdf = p / 'out' / 'M01.pdf'
                self.assertNotIn('<figure class="captura-sap2000">', html.read_text(encoding='utf-8'))
                with pymupdf.open(pdf) as doc:
                    paginas = len(doc)
                Image.new('RGB', (600, 669), 'blue').save(p / 'M01.png')
                aviso = StringIO()
                with redirect_stdout(aviso):
                    self.assertEqual(cli(args), 0)
                self.assertNotIn('WARNING: M01:', aviso.getvalue())
                texto = html.read_text(encoding='utf-8')
                self.assertLess(texto.index('</h1>'), texto.index('<figure class="captura-sap2000">'))
                self.assertLess(texto.index('<figure class="captura-sap2000">'), texto.index('<h2>Datos generales'))
                with pymupdf.open(pdf) as doc:
                    self.assertEqual(len(doc), paginas)
                    primera = doc[0]
                    self.assertIn('1.1 Sección transversal', primera.get_text())
                    self.assertIn('Longitud de paño (bw)', primera.get_text())
                    self.assertNotIn('2. Normativa', primera.get_text())
                    imagen = next(i for i in primera.get_image_info() if i['width'] == 612 and i['height'] == 681)
                    x0, y0, x1, y1 = imagen['bbox']
                    self.assertLessEqual(y1 - y0, 76 * 72 / 25.4 + 0.1)
                    self.assertAlmostEqual((x1 - x0) / (y1 - y0), 612 / 681, places=3)
