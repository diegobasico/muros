from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pymupdf

from muros import mathcad_print as mp, mathcad_run as mr


class Hoja:
    def __init__(self, path, modo):
        self.FullName = path
        self.modo = modo
        self.abierta = True
        self.cierres = []

    def SaveAs(self, path):
        if self.modo == 'error':
            raise RuntimeError('E_ABORT')
        if self.modo == 'incompleto':
            Path(path).write_bytes(b'%PDF-1.7\n')
            return
        with pymupdf.open() as doc:
            for _ in range(2):
                doc.new_page().insert_text((50, 50), 'Mathcad test')
            doc.save(path)
        # Simula modificación de la copia, no del original.
        Path(self.FullName).write_bytes(b'copia modificada')

    def Close(self, opcion):
        self.cierres.append(opcion)
        if self.modo == 'cierre':
            raise RuntimeError('No se pudo cerrar')
        self.abierta = False

    def IsOpen(self):
        return self.abierta


class App:
    def __init__(self, modos=None):
        self.modos = modos or {}
        self.hojas = []

    def Open(self, path):
        h = Hoja(path, self.modos.get(Path(path).stem))
        self.hojas.append(h)
        return h


class MathcadPrintTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a = self.root / 'M01.mcdx'
        self.b = self.root / 'M02.mcdx'
        self.a.write_bytes(b'original A')
        self.b.write_bytes(b'original B')

    def run_batch(self, app):
        return mp.imprimir_lote([self.a, self.b], app, lambda h: h, 2, lambda: None, 0)

    def test_dos_pdfs_y_originales_intactos(self):
        app = App()
        self.assertEqual(self.run_batch(app), 0)
        for f, original in [(self.a, b'original A'), (self.b, b'original B')]:
            self.assertEqual(f.read_bytes(), original)
            self.assertEqual(mp.validar_pdf(self.root / 'print' / f.with_suffix('.pdf').name), 2)
        self.assertEqual([h.cierres for h in app.hojas], [[2], [2]])
        self.assertEqual([Path(h.FullName).name for h in app.hojas], [self.a.name, self.b.name])
        self.assertTrue(all(h.WorksheetWorkingDirectory == str(self.root) for h in app.hojas))
        self.assertFalse(list(self.root.glob('.mathcad-print-*')))

    def test_error_conserva_pdf_previo_y_continua(self):
        anterior = (self.root / 'print' / 'M01.pdf')
        anterior.parent.mkdir()
        anterior.write_bytes(b'previo')
        app = App({'M01': 'error'})
        self.assertEqual(self.run_batch(app), 1)
        self.assertEqual(anterior.read_bytes(), b'previo')
        self.assertEqual(mp.validar_pdf((self.root / 'print' / 'M02.pdf')), 2)
        self.assertEqual(app.hojas[0].cierres, [2])

    def test_pdf_incompleto_no_se_publica(self):
        app = App({'M01': 'incompleto'})
        self.assertEqual(self.run_batch(app), 1)
        self.assertFalse((self.root / 'print' / 'M01.pdf').exists())
        self.assertEqual(app.hojas[0].cierres, [2])

    def test_cierre_fallido_interrumpe_lote(self):
        app = App({'M01': 'cierre'})
        self.assertEqual(self.run_batch(app), 1)
        self.assertEqual(len(app.hojas), 1)
        self.assertFalse((self.root / 'print' / 'M01.pdf').exists())

    def test_cast_fallido_cierra_copia(self):
        app = App()
        def fallo(h):
            raise RuntimeError('CastTo falló')
        with self.assertRaisesRegex(RuntimeError, 'CastTo'):
            mp.exportar(self.a, app, fallo, 2, lambda: None, 0)
        self.assertEqual(app.hojas[0].cierres, [2])
        self.assertFalse((self.root / 'print' / 'M01.pdf').exists())

    def test_temporal_creado_con_modo_predeterminado(self):
        with patch.object(Path, 'mkdir', autospec=True) as mkdir:
            directorio = mp.crear_temporal(self.root)
            mkdir.assert_called_once_with(directorio)
            self.assertEqual(directorio.parent, self.root)
            self.assertTrue(directorio.name.startswith('.mathcad-print-'))

    def test_serializacion_sin_save_a_archivo_abierto(self):
        from muros.pdf_utils import publicar_pdf
        guardar = pymupdf.Document.save
        def solo_memoria(doc, destino, *args, **kwargs):
            from io import BytesIO
            self.assertIsInstance(destino, BytesIO)
            return guardar(doc, destino, *args, **kwargs)
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50, 50), 'Prueba')
            with patch.object(pymupdf.Document, 'save', solo_memoria):
                self.assertEqual(publicar_pdf(doc, self.root / 'print' / 'prueba.pdf'), 1)
        self.assertEqual(mp.validar_pdf(self.root / 'print' / 'prueba.pdf'), 1)

    def test_error_de_publicacion_interrumpe_lote(self):
        app = App()
        with patch.object(mp, 'publicar_pdf', side_effect=mp.PublicacionPDFError('Permiso denegado')):
            self.assertEqual(self.run_batch(app), 1)
        self.assertEqual(len(app.hojas), 1)
        self.assertEqual(app.hojas[0].cierres, [2])

    def test_cli_print_limit_no_recalcula(self):
        (self.root / '~M00.mcdx').touch()
        (self.root / 'M00.mcdx').mkdir()
        with patch.object(mr, 'OUTPUT', self.root), patch.object(mp, 'imprimir', return_value=0) as imprimir:
            self.assertEqual(mr.main(['--print', '--limit', '1']), 0)
            imprimir.assert_called_once_with([self.a])

    def test_cli_sin_hojas(self):
        with patch.object(mr, 'OUTPUT', self.root / 'ausente'), patch.object(mp, 'imprimir') as imprimir:
            self.assertEqual(mr.main(['--print']), 1)
            imprimir.assert_not_called()

    def test_cli_limite_invalido(self):
        with self.assertRaises(SystemExit) as exc:
            mr.main(['--print', '--limit', '0'])
        self.assertEqual(exc.exception.code, 2)
