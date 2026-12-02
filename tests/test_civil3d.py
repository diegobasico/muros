"""Pruebas sin Autodesk ni dependencias de Windows: python -m unittest discover -s tests."""
import csv
import math
import json
import shutil
from pathlib import Path
import tempfile
import unittest
from muros.civil3d import GEOM, build_wall, layout, manifest, area, resolve_aec_base, compiler_errors, prepare_work_copy

KEY = dict(zip(GEOM, (2.2,.4,1.5,.3,.3,.4,.3,.6,2.2)))
NO_KEY = dict(zip(GEOM, (4.5,.65,2.65,.45,.45,.45,0,0,3.75)))

class Civil3DTests(unittest.TestCase):
    def write_csv(self, names, g=KEY, volume=None):
        td=tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        p=Path(td.name)/'resumen_DE.csv'
        with p.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=['Muro',*GEOM,'volumen'],delimiter=';')
            writer.writeheader()
            for name in names: writer.writerow(dict(Muro=name,**g,volumen=volume if volume is not None else ''))
        return p
    def test_key_geometry(self):
        w=build_wall('A',KEY); self.assertEqual(len(w['parts']),10)
        self.assertEqual(w['fondo'],[1.3,4.5,-2.7]); self.assertEqual(w['prof_max'],3.3)
        self.assertAlmostEqual(w['area_concreto'],1.7425); self.assertAlmostEqual(w['area_solado'],.22)
        self.assertAlmostEqual(w['area_dentellon_exc'],.54)
    def test_no_key_geometry(self):
        w=build_wall('B',NO_KEY); self.assertEqual(len(w['parts']),8)
        self.assertEqual(w['prof_max'],5.05)
        sol=[p for p in w['parts'] if p['shape']=='solado']; self.assertEqual(len(sol),1)
        self.assertAlmostEqual(area(sol[0]['points']),.375)
        exc=next(p for p in w['parts'] if p['id']=='exc_fondo'); self.assertEqual(len(exc['points']),2)
    def test_hook_positions_and_closure(self):
        for geom in [KEY,NO_KEY]:
            w=build_wall('X',geom); known={}
            for p in w['parts']:
                if p['parent']: self.assertIn(p['points'][0],known[p['parent']]['points'])
                if p['shape']: self.assertEqual(p['points'][0],p['points'][-1])
                self.assertLessEqual(len(p['points'])-1,12); known[p['id']]=p
    def test_arbitrary_grid(self):
        for n in [1,2,5,9,10,17,36]:
            walls=[build_wall(f'X{i}',KEY) for i in range(n)]; g=layout(walls)
            self.assertEqual(g['columns'],math.ceil(math.sqrt(n)))
            self.assertEqual(g['rows'],math.ceil(n/g['columns']))
            self.assertEqual(len({tuple(w['location']) for w in walls}),n)
    def test_annotation_endpoints_and_values(self):
        for geom in (KEY,NO_KEY,dict(KEY,bf2=.2)):
            w=build_wall('X',geom); parts={p['id']:p['points'] for p in w['parts']}
            annotations={a['id']:a for a in w['annotations']}
            self.assertEqual(len(annotations),18 if geom['dk'] else 15)
            for a in annotations.values():
                i=0 if a['axis']=='x' else 1
                for key in ('a','b'):
                    v=a[key]; self.assertIn(v['point'],parts[v['part']])
                self.assertAlmostEqual(abs(a['a']['point'][i]-a['b']['point'][i]),a['expected'])
            for key in ('Hp','bf1','bf2','B','t','bh','bp'):
                self.assertAlmostEqual(annotations[key]['expected'],geom[key])
            self.assertEqual(annotations['sardinel_alto']['expected'],.15)
            self.assertEqual(annotations['solado']['expected'],.10)
            self.assertEqual('dk' in annotations,bool(geom['dk']))
            self.assertEqual('bk' in annotations,bool(geom['dk']))
            self.assertEqual('prof_max' in annotations,bool(geom['dk']))
    def test_annotation_grid_bounds(self):
        walls=[build_wall(f'X{i}',KEY if i%2 else NO_KEY) for i in range(10)]
        layout(walls,margin=.25)
        rects=[]
        for w in walls:
            x,y,_=w['location']; lo,b,hi,t=w['annotation_bounds']
            self.assertLess(w['label'][1],t)
            for a in w['annotations']:
                self.assertLessEqual(lo,a['line'][0]); self.assertLessEqual(a['line'][0],hi)
                self.assertLessEqual(b,a['line'][1]); self.assertLessEqual(a['line'][1],t)
            rect=(x+lo,y+b,x+hi,y+t)
            for old in rects:
                self.assertTrue(rect[2]<old[0] or old[2]<rect[0] or rect[3]<old[1] or old[3]<rect[1])
            rects.append(rect)
    def test_copy_outside_output(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); template=root/'plantilla.dwg'; template.write_bytes(b'master')
            out=root/'output'; out.mkdir(); job=out/'assemblies.json'
            data={'schema':3}; work=prepare_work_copy(template,job,data)
            self.addCleanup(shutil.rmtree,work.parent,True)
            self.assertEqual(work.read_bytes(),template.read_bytes())
            self.assertFalse(work.is_relative_to(out))
            self.assertEqual(list(out.glob('*.dwg')),[])
            self.assertEqual(Path(json.loads(job.read_text())['working_dwg']),work.resolve())
    def test_csv_names_and_filter(self):
        p=self.write_csv(['X17','Otro-2'],volume=1.72)
        self.assertEqual([w['name'] for w in manifest(p)['walls']],['X17','Otro-2'])
        self.assertEqual(manifest(p,'otro-2')['walls'][0]['name'],'Otro-2')
        with self.assertRaises(ValueError): manifest(p,'inexistente')
    def test_duplicate_case_insensitive(self):
        with self.assertRaises(ValueError): manifest(self.write_csv(['Ab','aB']))
    def test_inconsistent_dimensions(self):
        for g in [dict(KEY,B=2.1),dict(KEY,dk=0),dict(KEY,dk=4),dict(KEY,Hp=float('nan'))]:
            with self.assertRaises(ValueError): build_wall('X',g)
    def test_volume_mismatch(self):
        with self.assertRaises(ValueError): manifest(self.write_csv(['X'],volume=2.0))
    def test_trapezoid(self):
        w=build_wall('X',dict(KEY,bf2=.2)); self.assertAlmostEqual(w['area_concreto'],1.6325)
    def test_no_rows(self):
        with self.assertRaises(ValueError): manifest(self.write_csv([]))

class BuildTests(unittest.TestCase):
    def test_aec_base_location(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'ACA').mkdir()
            dll=root/'ACA'/'AecBaseMgd.dll'
            dll.touch()
            self.assertEqual(resolve_aec_base(root),dll)
            self.assertEqual(resolve_aec_base(root,dll),dll.resolve())
            with self.assertRaises(ValueError):
                resolve_aec_base(root,root/'missing.dll')

    def test_missing_aec_base(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                resolve_aec_base(Path(td))

    def test_build_error_deduplication(self):
        with tempfile.TemporaryDirectory() as td:
            log=Path(td)/'build.log'
            err='CSC : error CS1705: incompatible framework'
            log.write_text('warning MSB3277: conflict\n'+err+'\n'+err,encoding='utf-8')
            self.assertEqual(compiler_errors(log),err)


if __name__=='__main__': unittest.main()
