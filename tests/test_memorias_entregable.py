from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pymupdf

from muros import memorias, mathcad_print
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

    def cli(self):
        return memorias.cli(['--mathcad', '--plantillas', str(self.mathcad),
                             '--salida', str(self.mem)])

    def test_cli_imprime_antes_de_unir_sin_latex(self):
        # Simula la impresión, incluida la sustitución de archivos antiguos.
        (self.prints / 'M02.pdf').unlink()
        def imprimir(archivos):
            self.assertEqual(set(archivos), set(self.archivos))
            self.assertFalse(self.dest.exists())
            for archivo in archivos:
                self.pdf(self.prints / archivo.with_suffix('.pdf').name,
                         ['nuevo ' + archivo.stem])
            return 0
        with patch.object(memorias, 'verificar_dependencias_latex', side_effect=AssertionError), \
             patch.object(mathcad_print, 'imprimir', side_effect=imprimir) as mock:
            self.assertEqual(self.cli(), 0)
            mock.assert_called_once()
        self.assertEqual(self.textos(self.dest / 'memoria.pdf')[:4],
                         ['mem M01', 'nuevo M01', 'mem M02', 'nuevo M02'])
        self.assertEqual({p.name for p in self.dest.iterdir()}, {'memoria.pdf'})

    def test_cli_fallo_impresion_no_reutiliza_pdf_antiguos(self):
        # Todas las impresiones antiguas son válidas, pero no deben usarse.
        self.dest.mkdir()
        previo = self.dest / 'memoria.pdf'
        previo.write_bytes(b'anterior')
        with patch.object(mathcad_print, 'imprimir', return_value=1) as mock, \
             patch('muros.memorias.entregable.consolidar') as unir:
            self.assertEqual(self.cli(), 1)
            mock.assert_called_once()
            unir.assert_not_called()
        self.assertEqual(previo.read_bytes(), b'anterior')
        self.assertFalse((self.dest / 'M01.pdf').exists())

    def test_cli_excepcion_impresion_no_consolida(self):
        with patch.object(mathcad_print, 'imprimir', side_effect=RuntimeError('COM')), \
             patch('muros.memorias.entregable.consolidar') as unir:
            self.assertEqual(self.cli(), 1)
            unir.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_cli_rechaza_seleccion_parcial(self):
        with self.assertRaises(SystemExit):
            memorias.cli(['--mathcad','--muro','M01'])
