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
                self.assertEqual(cli(['--plantillas', str(p), '--salida', str(p / 'out')]), 1)
                self.assertEqual(ctx.call_count, 1)
                self.assertFalse(list((p / 'out').glob('*.pdf')))
