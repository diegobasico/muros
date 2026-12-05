"""Unit tests for the sheet policy without loading Revit or Dynamo."""
import ast
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'src/revit/generador.py'


def namespace(*names, **extra):
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    subset = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef)
                              and n.name in names], type_ignores=[])
    def require(ok, msg):
        if not ok:
            raise RuntimeError(msg)
    ns = dict(re=re, require=require, SHEET_TOL_M=0.001, **extra)
    exec(compile(subset, str(SOURCE), 'exec'), ns)
    return ns


def state(vid, sid, x, y, scale=20):
    return dict(view_id=vid, sheet_id=sid, scale=scale,
                box={'min_m': [x, y, 0], 'max_m': [x+.1, y+.1, 0]})


class ManualSheetsTests(unittest.TestCase):
    def test_graph_matches_source(self):
        g = json.loads((ROOT/'src/revit/generador.dyn').read_text(encoding='utf-8'))
        self.assertEqual(next(n['Code'] for n in g['Nodes'] if n['NodeType']=='PythonScriptNode'),
                         SOURCE.read_text(encoding='utf-8'))
        compile(SOURCE.read_text(encoding='utf-8'), str(SOURCE), 'exec')

    def test_rename_preserves_suffixes_and_manual_numbers(self):
        ns = namespace('replace_wall_token', 'renamed_sheet_inventory')
        old = {'1': {'number':'M01-01','name':'M01 - Zapata','viewports':{'101':10}},
               '2': {'number':'MC-M01-02','name':'Elevaciones','viewports':{'102':11}},
               '3': {'number':'M010','name':'General','viewports':{'103':12}}}
        actual = ns['renamed_sheet_inventory'](old, 'M05-B')
        self.assertEqual([x['number'] for x in actual.values()], ['M05-B-01','MC-M05-B-02','M010'])
        self.assertEqual(actual['1']['name'], 'M05-B - Zapata')
        self.assertEqual(actual['2']['viewports'], old['2']['viewports'])
        self.assertEqual(old['1']['number'], 'M01-01')

    def test_rename_collision(self):
        ns = namespace('replace_wall_token','renamed_sheet_inventory')
        with self.assertRaises(RuntimeError):
            ns['renamed_sheet_inventory']({'1':dict(number='M01-01', name='A'),
                                           '2':dict(number='M03-01', name='B')},'M03')

    def test_duplicate_legend_retains_both_viewport_ids(self):
        sheets=[SimpleNamespace(id=1), SimpleNamespace(id=2)]
        ns=namespace('viewport_baseline', real_sheets=lambda:sheets, eid=lambda e:e.id,
                     placed_viewports=lambda sh:{100+sh.id: state(77,sh.id,.1,.1)},
                     viewport_snapshot=lambda vp:vp)
        self.assertEqual(set(ns['viewport_baseline']()), {'101','102'})
        self.assertEqual([x['view_id'] for x in ns['viewport_baseline']().values()], [77,77])

    def test_overlap_checks_are_per_sheet_and_do_not_reposition(self):
        before={'101':state(10,1,.1,.1,25),'102':state(77,1,.15,.15,1),
                '201':state(11,2,.1,.1,20),'202':state(77,2,.8,.8,1)}
        inventory={'1':dict(number='M01-01',name='A',viewports={'101':10,'102':77},schedules={},titleblocks={}),
                   '2':dict(number='M01-02',name='B',viewports={'201':11,'202':77},schedules={},titleblocks={})}
        frame=SimpleNamespace(Min=SimpleNamespace(U=0,V=0),Max=SimpleNamespace(U=.85,V=.85))
        ns=namespace('verify_sheet_layout','replace_wall_token','sheet_overlaps','envelope','outside',
                     sheet_inventory=lambda:inventory,viewport_baseline=lambda:before,
                     get=lambda i:SimpleNamespace(Outline=frame),scaled=lambda v:v,
                     verify_viewport=lambda v,r:None)
        report=dict(sheets_expected=inventory,sheets_before=inventory,view_names_expected={},
                    viewports_before=before,view_adjustment_issues=[])
        self.assertEqual(ns['verify_sheet_layout'](report),[10,11,77])
        self.assertEqual(len(report['viewport_overlaps']),1)
        self.assertEqual(report['viewport_overlaps'][0]['sheet_id'],1)
        self.assertEqual(report['sheet_layout']['overflow'][0]['viewport_id'],202)
        self.assertEqual(report['sheet_layout']['scales_before']['101'],25)
        self.assertEqual(report['sheet_layout']['scales_before'],report['sheet_layout']['scales_after'])
        self.assertEqual(report['sheet_layout']['status'],'review_fit')
        self.assertEqual(report['viewports_after'],before)
        # A moved/deleted viewport or changed sheet inventory is not accepted.
        report['sheets_expected']={'1':inventory['1']}
        with self.assertRaises(RuntimeError):
            ns['verify_sheet_layout'](report)


if __name__=='__main__':
    unittest.main()
