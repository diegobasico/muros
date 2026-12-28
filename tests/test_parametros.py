from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from muros import mathcad, mathcad_run, optimizer
from muros.parametros import cargar, GEOMETRIA
from muros.model.mathcad import Hoja


class ParametrosTest(TestCase):
    def setUp(self):
        self.cfg = cargar()
        self.geo = mathcad.geometria_adoptada(mathcad.PLANTILLA)
        self.muro = dict(nombre='M01', **self.cfg['muros']['M01'])

    def test_maestro_coincide_fs_y_cortante(self):
        # Archivo real, sin COM, con resultados almacenados en el maestro recibido.
        with TemporaryDirectory() as tmp:
            f = Path(tmp)/'M01.mcdx'
            f.write_bytes(mathcad.PLANTILLA.read_bytes())
            self.assertEqual(mathcad_run.verificar([f], self.cfg), [])

    def test_aplicar_parametros_con_unidades_y_geometria(self):
        cfg = deepcopy(self.cfg)
        cfg['generales'].update(fc_kgf_cm2=280, recubrimiento_cm=6.5, factor_kh=0.3,
                                vq=[0,1,0,0.25], FSdS=1.6)
        geo = {**self.geo, 'bf2': 0.27}
        with TemporaryDirectory() as tmp:
            f = Path(tmp)/'M01.mcdx'
            mathcad.generar(self.muro, geo, config=cfg, destino=f)
            mathcad.verificar_entradas(f,cfg)
            self.assertEqual(mathcad.geometria_adoptada(f), geo)
            with self.assertRaisesRegex(ValueError,'difiere'):
                mathcad.verificar_entradas(f,self.cfg)
            with ZipFile(f) as z:
                self.assertIsNone(z.testzip())
            h=Hoja(f.read_bytes())
            self.assertEqual(h.valor("f'c","(kgf/cm^2)"),280)
            self.assertEqual(h.valor('recubrimiento','cm'),6.5)
            self.assertEqual(h.vector('vq'),[0,1,0,0.25])
            optimizer.configurar('M01',config=cfg)
            self.assertAlmostEqual(optimizer.fc,280*98.0665)
            self.assertAlmostEqual(optimizer.rec,.065)
            self.assertAlmostEqual(optimizer.khE,.3*.45*1.05)
            self.assertEqual(optimizer.fsd_min[0],1.6)
            d,_=optimizer.evaluar(**{k:geo[k] for k in GEOMETRIA if k!='bf2'},bf2_adoptado=geo['bf2'])
            self.assertEqual(d['bf2'],0.27)

    def test_geometria_csv_solo_si_falta_mcdx(self):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'M01.mcdx'; csv=Path(tmp)/'resumen.csv'
            csv.write_text('Muro;'+';'.join(GEOMETRIA)+'\nM01;'+';'.join(str(self.geo[k]) for k in GEOMETRIA)+'\n')
            self.assertEqual(mathcad.geometria_adoptada(f,csv),self.geo)
            f.write_bytes(mathcad.PLANTILLA.read_bytes());csv.unlink()
            self.assertEqual(mathcad.geometria_adoptada(f,csv),self.geo)

    def test_regeneracion_no_optimiza_y_publica_solo_si_valida(self):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'M01.mcdx';f.write_bytes(mathcad.PLANTILLA.read_bytes())
            anterior=f.read_bytes(); cfg=deepcopy(self.cfg);cfg['generales']['fc_kgf_cm2']=280
            def recalculo(archivos, config):
                self.assertNotEqual(archivos[0],f)
                self.assertEqual(mathcad.geometria_adoptada(archivos[0]),self.geo)
                mathcad.verificar_entradas(archivos[0],config)
                self.assertEqual(f.read_bytes(),anterior)
                return 1
            with patch.object(mathcad_run,'cargar',return_value=cfg), patch.object(optimizer,'differential_evolution',side_effect=AssertionError('No debe optimizar')), patch.object(mathcad_run,'recalcular_archivos',side_effect=recalculo):
                self.assertEqual(mathcad_run.main([],archivos=[f]),1)
                self.assertEqual(f.read_bytes(),anterior)
            # Simula solo el retorno del COM; la prueba no afirma que los resultados
            # del archivo producido en esta rama se hayan recalculado.
            with patch.object(mathcad_run,'cargar',return_value=cfg), patch.object(optimizer,'differential_evolution',side_effect=AssertionError('No debe optimizar')), patch.object(mathcad_run,'recalcular_archivos',return_value=0):
                self.assertEqual(mathcad_run.main([],archivos=[f]),0)
                mathcad.verificar_entradas(f,cfg)
                self.assertEqual(mathcad.geometria_adoptada(f),self.geo)
