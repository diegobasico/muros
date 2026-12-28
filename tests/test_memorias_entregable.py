from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pymupdf

from muros import memorias, mathcad_print, mathcad_run
from muros.memorias.entregable import consolidar, A4_ANCHO, A4_ALTO


class EntregableTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mathcad = self.root / 'mathcad'
        self.prints = self.mathcad / 'print'
        self.mem = self.root / 'memorias'
        self.dest = self.mem / 'entregable'
        self.prints.mkdir(parents=True)
        self.mem.mkdir()
        self.archivos = []
        for muro in ('M10', 'M04-B', 'M02', 'M04-A', 'M01'):
            mcdx = self.mathcad / (muro + '.mcdx')
            mcdx.write_bytes(b'original')
            self.archivos.append(mcdx)
            self.pdf(self.mem / (muro + '.pdf'), ['mem ' + muro])
            self.pdf(self.prints / (muro + '.pdf'), ['mc ' + muro, 'mc2 ' + muro])

    def pdf(self, path, textos):
        with pymupdf.open() as doc:
            for texto in textos:
                # Mezcla A4, carta y una página apaisada para comprobar el escalado.
                ancho, alto = (A4_ANCHO, A4_ALTO) if texto.startswith('mem ') else (612, 792)
                pagina = doc.new_page(width=ancho, height=alto)
                pagina.insert_text((50, 50), texto)
                if texto.startswith('mc2 '):
                    pagina.set_rotation(90)
            doc.save(path)

    def textos(self, path):
        with pymupdf.open(path) as doc:
            return [p.get_text().strip() for p in doc]

    def test_orden_y_paginas(self):
        self.assertEqual(consolidar(self.archivos, self.mem), 0)
        esperado = []
        for muro in ('M01','M02','M04-A','M04-B','M10'):
            textos = ['mem ' + muro, 'mc ' + muro, 'mc2 ' + muro]
            esperado.extend(textos)
        self.assertEqual(self.textos(self.dest / 'memoria.pdf'), esperado)
        self.assertEqual({p.name for p in self.dest.iterdir()}, {'memoria.pdf'})
        with pymupdf.open(self.dest / 'memoria.pdf') as doc:
            for page in doc:
                self.assertAlmostEqual(page.rect.width, A4_ANCHO, places=3)
                self.assertAlmostEqual(page.rect.height, A4_ALTO, places=3)
                self.assertEqual(page.rotation, 0)
                self.assertFalse(page.get_images())
        self.assertEqual(self.textos(self.mem / 'M01.pdf'), ['mem M01'])
        self.assertEqual(self.textos(self.prints / 'M01.pdf'), ['mc M01','mc2 M01'])

    def test_limpieza_individuales_anteriores(self):
        self.dest.mkdir()
        for mcdx in self.archivos:
            self.pdf(self.dest / mcdx.with_suffix('.pdf').name, ['anterior'])
        otro = self.dest / 'otro.pdf'
        self.pdf(otro, ['ajeno'])
        self.assertEqual(consolidar(self.archivos, self.mem), 0)
        self.assertEqual({p.name for p in self.dest.iterdir()}, {'memoria.pdf', 'otro.pdf'})
        self.assertEqual(self.textos(otro), ['ajeno'])

    def test_pagina_vacia(self):
        with pymupdf.open() as doc:
            doc.new_page(width=612, height=792)
            doc.save(self.prints / 'M01.pdf')
        self.assertEqual(consolidar(self.archivos, self.mem), 0)
        with pymupdf.open(self.dest / 'memoria.pdf') as doc:
            self.assertEqual(doc.page_count, 14)
            self.assertEqual(doc[1].get_text(), '')

    def test_faltante_no_publica(self):
        (self.prints / 'M02.pdf').unlink()
        self.dest.mkdir()
        anterior = self.dest / 'memoria.pdf'
        anterior.write_bytes(b'anterior')
        with self.assertRaisesRegex(ValueError, 'M02.pdf'):
            consolidar(self.archivos, self.mem)
        self.assertEqual(anterior.read_bytes(), b'anterior')
        self.assertFalse((self.dest / 'M01.pdf').exists())

    def test_corrupto_no_publica(self):
        (self.prints / 'M02.pdf').write_bytes(b'%PDF-1.7\n%%EOF')
        with self.assertRaisesRegex(ValueError, 'M02.pdf'):
            consolidar(self.archivos, self.mem)
        self.assertFalse(self.dest.exists())

    def cli(self, *flags):
        return memorias.cli([*flags, '--plantillas', str(self.mathcad),
                             '--salida', str(self.mem)])

    def simular_generacion(self, archivo, html, salida):
        self.pdf(salida / archivo.with_suffix('.pdf').name, ['nueva mem ' + archivo.stem])
        self.eventos.append('mem ' + archivo.stem)

    def ejecutar_flujo(self, *flags, recalculo=0, impresion=0, falla_generacion=False):
        from contextlib import ExitStack
        self.eventos = []
        def recalcular(argv, *, archivos):
            self.assertEqual(argv, [])
            self.assertEqual(set(archivos), set(self.archivos))
            self.eventos.append('recalculo')
            if recalculo == 0:
                for archivo in archivos:
                    if not archivo.exists():
                        archivo.write_bytes(b'regenerado')
            return recalculo
        def imprimir(archivos):
            self.assertEqual(set(archivos), set(self.archivos))
            self.eventos.append('impresion')
            if isinstance(impresion, Exception):
                raise impresion
            if impresion == 0:
                for archivo in archivos:
                    self.pdf(self.prints / archivo.with_suffix('.pdf').name,
                             ['nuevo ' + archivo.stem])
            return impresion
        def unir(*args, **kwargs):
            self.eventos.append('consolidacion')
            return consolidar(*args, **kwargs)
        def publicar(*args):
            if falla_generacion:
                raise ValueError('fallo simulado')
            self.simular_generacion(*args)
        with ExitStack() as stack:
            for objeto, nombre, opciones in (
                (memorias, 'verificar_dependencias_latex', {'return_value': 'latexmk'}),
                (memorias, 'firma_cache', {'side_effect': [*range(len(self.archivos)), 'maestro']}),
                (memorias, 'Hoja', {'return_value': None}),
                (memorias, 'contexto', {'return_value': {}}),
                (memorias, 'Environment', {}),
                (memorias, 'publicar', {'side_effect': publicar}),
                (mathcad_run, 'main', {'side_effect': recalcular}),
                (mathcad_print, 'imprimir', {'side_effect': imprimir}),
            ):
                stack.enter_context(patch.object(objeto, nombre, **opciones))
            from muros.parametros import cargar
            cfg = cargar()
            cfg['muros'] = {p.stem: {} for p in self.archivos}
            stack.enter_context(patch('muros.parametros.cargar', return_value=cfg))
            stack.enter_context(patch('muros.memorias.entregable.consolidar', side_effect=unir))
            return self.cli(*flags)

    def test_consolidar_sin_anexos(self):
        for pdf in self.prints.glob('*.pdf'):
            pdf.unlink()
        self.assertEqual(consolidar(self.archivos, self.mem, mathcad=False), 0)
        self.assertEqual(self.textos(self.dest / 'memoria.pdf'),
                         ['mem ' + n for n in ('M01', 'M02', 'M04-A', 'M04-B', 'M10')])

    def test_cli_normal_recalcula_genera_imprime_y_consolida(self):
        # No depender de la existencia de impresiones anteriores.
        for pdf in self.prints.glob('*.pdf'):
            pdf.unlink()
        self.assertEqual(self.ejecutar_flujo(), 0)
        orden = ('M01', 'M02', 'M04-A', 'M04-B', 'M10')
        self.assertEqual(self.eventos, ['recalculo'] + ['mem ' + n for n in orden] + ['impresion', 'consolidacion'])
        self.assertEqual(self.textos(self.dest / 'memoria.pdf'),
                         [texto for n in orden for texto in ('nueva mem ' + n, 'nuevo ' + n)])

    def test_cli_normal_admite_mcdx_ausente_antes_de_recalcular(self):
        archivo = self.mathcad / 'M01.mcdx'
        archivo.unlink()
        # El recálculo simulado crea la hoja ausente como haría el respaldo CSV.
        self.assertEqual(self.ejecutar_flujo(), 0)
        self.assertTrue(archivo.exists())
        self.assertEqual(self.eventos[0], 'recalculo')

    def test_cli_muro_no_recalcula_ni_imprime_ni_consolida(self):
        self.assertEqual(self.ejecutar_flujo('--muro', 'M01'), 0)
        self.assertEqual(self.eventos, ['mem M01'])
        self.assertFalse(self.dest.exists())

    def test_cli_mathcad_recalcula_genera_imprime_y_consolida(self):
        self.assertEqual(self.ejecutar_flujo('--mathcad'), 0)
        self.assertEqual(self.eventos, ['recalculo'] + ['mem ' + n for n in ('M01', 'M02', 'M04-A', 'M04-B', 'M10')] + ['impresion', 'consolidacion'])
        self.assertEqual(self.textos(self.dest / 'memoria.pdf')[:4],
                         ['nueva mem M01', 'nuevo M01', 'nueva mem M02', 'nuevo M02'])

    def test_cli_fallo_recalculo_no_consolida(self):
        self.assertEqual(self.ejecutar_flujo(recalculo=1), 1)
        self.assertEqual(self.eventos, ['recalculo'])
        self.assertFalse(self.dest.exists())

    def test_cli_fallo_impresion_no_reutiliza_pdf_antiguos(self):
        self.dest.mkdir()
        previo = self.dest / 'memoria.pdf'
        previo.write_bytes(b'anterior')
        self.assertEqual(self.ejecutar_flujo(impresion=1), 1)
        self.assertNotIn('consolidacion', self.eventos)
        self.assertEqual(previo.read_bytes(), b'anterior')

    def test_cli_excepcion_impresion_no_consolida(self):
        self.assertEqual(self.ejecutar_flujo(impresion=RuntimeError('COM')), 1)
        self.assertNotIn('consolidacion', self.eventos)
        self.assertFalse(self.dest.exists())

    def test_cli_fallo_generacion_no_imprime_ni_consolida(self):
        self.assertEqual(self.ejecutar_flujo(falla_generacion=True), 1)
        self.assertEqual(self.eventos, ['recalculo'])
        self.assertFalse(self.dest.exists())

    def test_cli_rechaza_seleccion_parcial(self):
        with self.assertRaises(SystemExit):
            memorias.cli(['--mathcad','--muro','M01'])
