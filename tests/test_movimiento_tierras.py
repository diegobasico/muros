"""Tests of report consolidation; no Autodesk required."""
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import sys
import types
from decimal import Decimal
from muros.movimiento_tierras import cli, select_dwg, HEADERS, FIELDS, read_report, consolidate, station_label, native_number, validate_coverage


class EarthworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)

    def report(self, wall, kind, stations=('0+028.000', '0+030.125'),
               values=None, curve=False, alignment_name="muros"):
        if values is None:
            values = ([['14.88','0.00','0.00','0.00','0.00','0.00','0.00','0.00','0.00'],
                       ['14.64','29.53','29.53','0.00','0.00','29.53','29.53','0.00','29.53']]
                      if kind == 'corte' else
                      [['0.00','0.00','0.00','12.37','0.00','0.00','0.00','0.00','0.00'],
                       ['0.00','0.00','0.00','12.48','24.85','0.00','0.00','24.85','-24.85']])
        name = f'{alignment_name}-{wall}-{kind}.xml'
        root = ET.Element('AeccEarthworkXML')
        settings = ET.SubElement(root, 'Settings')
        for tag, unit in [('Distance','meter'),('Station','meter'),('Area','square meter'),('Volume','cubic meter')]:
            ET.SubElement(settings, tag, unit=unit)
        alignment = ET.SubElement(root, 'Alignment', name=alignment_name)
        group = ET.SubElement(alignment, 'CrossSects', name=wall)
        ml = ET.SubElement(group, 'MaterialList')
        ET.SubElement(ml, 'Material', quantityType='Cut' if kind == 'corte' else 'Fill')
        native = [Decimal(s.replace('+','')) for s in stations]
        for sta, row in zip(native, values):
            ET.SubElement(group,'CrossSect', sta=str(sta),staEq=str(sta), **dict(zip(FIELDS,row)))
        ET.ElementTree(root).write(self.out/name, encoding='utf-8', xml_declaration=True)
        return {'muro':wall,'alignment':alignment_name,'tipo':kind,'xml':name,'stations':[float(v) for v in native],
                'curve_correction':curve}

    def test_native_values_and_headers(self):
        result = {'ok':True,'reports':[self.report('M01','corte'), self.report('M01','relleno')]}
        summary = consolidate(self.out, result)
        self.assertEqual(summary['muros']['M01'], {'corte':'29.53','relleno':'24.85'})
        with (self.out/'relleno.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.reader(f))
        self.assertEqual(rows[0], list(HEADERS))
        self.assertEqual(rows[2], ['M01','0+030.125','0.00','0.00','0.00','12.48','24.85','0.00','0.00','24.85','-24.85'])

    def test_dynamic_groups(self):
        reports=[]
        for wall in ['M01','M04-B','Z99']:
            reports.extend(self.report(wall,k) for k in ('corte','relleno'))
        summary=consolidate(self.out,{'ok':True,'reports':reports})
        self.assertEqual(summary['filas'],{'corte':6,'relleno':6})
        with (self.out/'corte.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.reader(f))
        self.assertEqual([r[0] for r in rows[1:]],['M01','M01','M04-B','M04-B','Z99','Z99'])
        self.assertEqual(rows[3][7],'0.00')

    def test_arbitrary_groups_and_axes(self):
        reports = []
        for axis, name in [('Vía principal','Sector norte'), ('Vía principal','Sector sur'),
                           ('Ramal','Talud oeste'), ('Ramal','Estribo'), ('Acceso','Plataforma')]:
            reports.extend(self.report(name, k, alignment_name=axis) for k in ('corte', 'relleno'))
        expected = [{'muro': r['muro'], 'alignment': r['alignment']} for r in reports if r['tipo'] == 'corte']
        result = {'ok': True, 'reports': reports, 'expected_groups': expected,
                  'corridors': [{'muro': 'Vía', 'out_of_date': False}]}
        summary = consolidate(self.out, result)
        self.assertEqual(summary['filas'], {'corte':10, 'relleno':10})
        self.assertEqual(len(summary['muros']), 5)

    def test_missing_discovered_group(self):
        result = {'ok': True, 'reports': [self.report('Sector', k) for k in ('corte','relleno')],
                  'expected_groups': [{'muro':'Sector','alignment':'muros'}, {'muro':'Otro','alignment':'muros'}]}
        with self.assertRaisesRegex(ValueError, 'faltantes'):
            consolidate(self.out, result)
        self.assertFalse((self.out/'corte.csv').exists())

    def test_no_corridor_required(self):
        reports = [self.report('Plataforma', k) for k in ('corte','relleno')]
        summary = consolidate(self.out, {'ok': True, 'reports': reports, 'corridors': []})
        self.assertEqual(summary['filas'], {'corte':2, 'relleno':2})

    def test_existing_reports_with_stale_corridor_are_exported(self):
        reports = [self.report('Tramo', k) for k in ('corte', 'relleno')]
        summary = consolidate(self.out, {'ok': True, 'reports': reports,
                                        'corridors': [{'muro': 'Tramo', 'out_of_date': True}]})
        self.assertEqual(summary['filas'], {'corte': 2, 'relleno': 2})

    def test_native_export_does_not_inspect_or_modify_corridors(self):
        source = (Path(__file__).resolve().parents[1] / 'src/civil3d/MovimientoTierras.cs').read_text()
        self.assertIn('SampleLineGroup.ReportQuantities', source)
        for forbidden in ('IsOutOfDate', '.Rebuild(', '.SaveAs(', 'CorridorCollection',
                          'OpenMode.ForWrite', 'UpgradeOpen', 'GetSectionSources'):
            self.assertNotIn(forbidden, source)

    def test_cli_has_no_model_update_or_geometry_gate(self):
        source = (Path(__file__).resolve().parents[1] / 'src/muros/movimiento_tierras.py').read_text()
        self.assertNotIn('--actualizar-modelo', source)
        self.assertNotIn('intersection with target could not be computed', source.lower())
        self.assertNotIn('updated_stage', source)

    def test_same_group_name_different_alignments(self):
        reports = [self.report('Tramo', k, alignment_name=axis)
                   for axis in ('Eje A', 'Eje B') for k in ('corte','relleno')]
        summary = consolidate(self.out, {'ok':True,'reports':reports})
        self.assertEqual(set(summary['muros']), {'Eje A / Tramo', 'Eje B / Tramo'})
        self.assertEqual(summary['filas'], {'corte':4, 'relleno':4})

    def test_conflicting_axes(self):
        result = {'ok':True,'reports':[self.report('M01','corte',alignment_name='M01'),self.report('M01','relleno',alignment_name='muros')]}
        with self.assertRaisesRegex(ValueError, 'faltan reportes'):
            consolidate(self.out,result)

    def test_empty_inventory(self):
        with self.assertRaisesRegex(ValueError, 'No hay reportes'):
            validate_coverage({'ok':True, 'reports': []})

    def test_rounded_station_collision(self):
        r = self.report('M01','corte',stations=('0+028.0001','0+028.0002'))
        with self.assertRaisesRegex(ValueError, 'coinciden al redondear'):
            consolidate(self.out,{'ok':True,'reports':[r]})

    def test_missing_report(self):
        with self.assertRaisesRegex(ValueError,'faltan reportes'):
            consolidate(self.out,{'ok':True,'reports':[self.report('M01','corte')]})
        self.assertFalse((self.out/'corte.csv').exists())

    def test_duplicate_report(self):
        report=self.report('M01','corte')
        with self.assertRaisesRegex(ValueError,'duplicado'):
            consolidate(self.out,{'ok':True,'reports':[report,report]})

    def test_mismatched_station_sets(self):
        a=self.report('M01','corte')
        b=self.report('M01','relleno',stations=('0+028.000','0+031.125'))
        with self.assertRaisesRegex(ValueError,'progresivas.*difieren'):
            consolidate(self.out,{'ok':True,'reports':[a,b]})

    def test_missing_station_row(self):
        r=self.report('M01','corte'); r['stations'].append(35)
        with self.assertRaisesRegex(ValueError,'Sample Lines'):
            read_report(self.out/r['xml'],'corte',r['stations'],r['muro'],r['alignment'])

    def test_native_station_mismatch(self):
        r=self.report('M01','corte'); r['stations'][1]=30.5
        with self.assertRaisesRegex(ValueError,'no coincide'):
            read_report(self.out/r['xml'],'corte',r['stations'],r['muro'],r['alignment'])

    def test_wrong_material(self):
        r=self.report('M01','relleno')
        with self.assertRaisesRegex(ValueError,'tipo de material'):
            read_report(self.out/r['xml'],'corte',r['stations'],r['muro'],r['alignment'])

    def test_curve_warning(self):
        summary=consolidate(self.out,{'ok':True,'reports':[self.report('M01','corte',curve=True),self.report('M01','relleno')]})
        self.assertEqual(len(summary['advertencias']),1)
        self.assertIn('Curve Tolerance',summary['advertencias'][0])

    def test_station_and_number(self):
        self.assertEqual(station_label(Decimal('1112.1254')),'1+112.125')
        self.assertEqual(station_label(Decimal('28')),'0+028.000')
        self.assertEqual(native_number(ET.Element('n', x='1.234E+2'),'x'),Decimal('123.4'))
        with self.assertRaises(ValueError): native_number(ET.Element('n',x='NaN'),'x')

    def test_station_rounding_and_carry(self):
        for raw, expected in [('1016.66281853508', '1+016.663'),
                              ('1033.69357952801', '1+033.694'),
                              ('1050.72434052095', '1+050.724'),
                              ('999.9995', '1+000.000'),
                              ('28.0005', '0+028.001')]:
            with self.subTest(raw=raw):
                self.assertEqual(station_label(Decimal(raw)), expected)

    def test_not_metric_report(self):
        r=self.report('M01','corte'); p=self.out/r['xml']
        p.write_text(p.read_text().replace('square meter','square foot'))
        with self.assertRaisesRegex(ValueError,'métrica'):
            read_report(p,'corte',r['stations'],r['muro'],r['alignment'])

    def test_cumulative_inconsistency(self):
        r=self.report('M01','corte'); p=self.out/r['xml']
        p.write_text(p.read_text().replace('volumeCut="29.53"','volumeCut="99.53"'))
        with self.assertRaisesRegex(ValueError,'acumulados inconsistentes'):
            read_report(p,'corte',r['stations'],r['muro'],r['alignment'])

    def test_missing_attribute(self):
        r=self.report('M01','corte'); p=self.out/r['xml']
        p.write_text(p.read_text().replace('areaCut="14.88"',''))
        with self.assertRaisesRegex(ValueError,'areaCut'):
            read_report(p,'corte',r['stations'],r['muro'],r['alignment'])

    def test_wrong_group(self):
        r=self.report('M01','corte')
        with self.assertRaisesRegex(ValueError,'grupo no coincide'):
            read_report(self.out/r['xml'],'corte',r['stations'],'M02','muros')

    def test_xml_native_precision(self):
        r=self.report('M01','corte',stations=('0+028.000','0+030.123456789'))
        rows=read_report(self.out/r['xml'],'corte',r['stations'],r['muro'],r['alignment'])
        self.assertEqual(rows[-1][0], Decimal('30.123456789'))
        self.assertEqual(station_label(rows[-1][0]), '0+030.123')

    def test_outside_path(self):
        r=self.report('M01','corte'); r['xml']='../outside.xml'
        with self.assertRaisesRegex(ValueError,'fuera de output'):
            consolidate(self.out,{'ok':True,'reports':[r]})

    def test_recover_without_autodesk(self):
        result={'ok':True,'reports':[self.report('M01','corte'),self.report('M01','relleno')]}
        (self.out/'resultado.json').write_text(json.dumps(result))
        with patch.object(sys,'argv',['movimiento-tierras','--from-reports',str(self.out)]), \
             patch('muros.movimiento_tierras.select_dwg') as select, \
             patch('muros.movimiento_tierras.subprocess.run') as run:
            self.assertEqual(cli(),0)
            select.assert_not_called(); run.assert_not_called()
            self.assertEqual(cli(),1) # refuse to replace an existing CSV pair

    def test_failed_native_report(self):
        with self.assertRaisesRegex(ValueError,'native error'):
            consolidate(self.out,{'ok':False,'error':'native error'})


class FileDialogTests(unittest.TestCase):
    def fake_tk(self, selection):
        tk = types.ModuleType('tkinter')
        tk.TclError = type('TclError', (Exception,), {})
        tk.Tk = MagicMock()
        tk.filedialog = MagicMock()
        tk.filedialog.askopenfilename.return_value = selection
        return tk

    def test_selection(self):
        tk = self.fake_tk('folder with spaces/model.dwg')
        with patch.dict(sys.modules, {'tkinter': tk}):
            self.assertEqual(select_dwg(), Path('folder with spaces/model.dwg'))
        root = tk.Tk.return_value
        root.withdraw.assert_called_once()
        root.destroy.assert_called_once()
        self.assertEqual(tk.filedialog.askopenfilename.call_args.kwargs['filetypes'],
                         [('Dibujo de AutoCAD', '*.dwg')])

    def test_cancel_dialog(self):
        tk = self.fake_tk('')
        with patch.dict(sys.modules, {'tkinter': tk}):
            self.assertIsNone(select_dwg())
        tk.Tk.return_value.destroy.assert_called_once()

    def test_dialog_failure(self):
        tk = self.fake_tk('')
        tk.filedialog.askopenfilename.side_effect = tk.TclError('no display')
        with patch.dict(sys.modules, {'tkinter': tk}):
            with self.assertRaisesRegex(ValueError, 'ruta DWG'):
                select_dwg()
        tk.Tk.return_value.destroy.assert_called_once()

    def test_missing_tkinter(self):
        with patch.dict(sys.modules, {'tkinter': None}):
            with self.assertRaisesRegex(ValueError, 'Tkinter no está disponible'):
                select_dwg()

    def test_cli_cancel_without_native_launch(self):
        with patch.object(sys, 'argv', ['movimiento-tierras', '--wall', 'M01']), \
             patch('muros.movimiento_tierras.select_dwg', return_value=None) as select, \
             patch('muros.movimiento_tierras.subprocess.run') as run:
            self.assertEqual(cli(), 0)
            select.assert_called_once()
            run.assert_not_called()

    def test_explicit_path_skips_dialog(self):
        with patch.object(sys, 'argv', ['movimiento-tierras', 'nonexistent.dwg']), \
             patch('muros.movimiento_tierras.select_dwg') as select:
            self.assertEqual(cli(), 1)
            select.assert_not_called()


if __name__=='__main__':
    unittest.main()
