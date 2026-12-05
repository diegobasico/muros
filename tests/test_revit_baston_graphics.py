"""Regression tests for classification inheritance without loading Revit."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path(__file__).resolve().parents[1] / 'src/revit/generador.py'
NAMES = ('Elemento', 'Sentido de Refuerzo')

class Parameter:
    def __init__(self, value=None, readonly=False, storage='String', succeeds=True):
        self.value = value
        self.IsReadOnly = readonly
        self.StorageType = storage
        self.succeeds = succeeds
    def AsString(self):
        return self.value
    def Set(self, value):
        if self.succeeds:
            self.value = value
        return self.succeeds

class Element:
    def __init__(self, id, zone=None, function=None):
        self.id = id
        self.parameters = dict(zip(NAMES, [[Parameter(zone)], [Parameter(function)]]))
    def GetParameters(self, name):
        return self.parameters.get(name, [])

class BastonGraphicsTests(unittest.TestCase):
    def setUp(self):
        names = {'baston_graphic_parameter', 'inherit_baston_graphics', 'verify_baston_graphics', 'require'}
        tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
        subset = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
        self.ns = dict(DB=SimpleNamespace(StorageType=SimpleNamespace(String='String')), eid=lambda e:e.id)
        exec(compile(subset, str(SOURCE), 'exec'), self.ns)
        self.inherit = self.ns['inherit_baston_graphics']
        self.verify = self.ns['verify_baston_graphics']

    def test_screen_and_footing_inherit_exact_text(self):
        for zone in ('Pantalla', 'Zapata'):
            with self.subTest(zone=zone):
                source, target = Element(1, zone, 'Longitudinal'), Element(2)
                target.parameters['Otro'] = [Parameter('intacto')]
                result = self.inherit(target, source, zone)
                self.assertEqual(result, {'reference_id':1, 'parameters':dict(zip(NAMES, [zone, 'Longitudinal']))})
                self.assertEqual(target.parameters['Otro'][0].value, 'intacto')
                self.verify(target, result['parameters'])
                target.parameters[NAMES[0]][0].value = 'Incorrecto'
                with self.assertRaises(Exception):
                    self.verify(target, result['parameters'])

    def test_wrong_reference_classification_fails(self):
        for zone, direction, expected_parameter in (
            ('Zapata', 'Longitudinal', 'Elemento'),
            ('Pantalla', 'Transversal', 'Sentido de Refuerzo'),
            ('Dentellón', 'Longitudinal', 'Elemento'),
        ):
            with self.subTest(zone=zone, direction=direction):
                with self.assertRaises(Exception) as error:
                    self.inherit(Element(2), Element(1, zone, direction), 'Pantalla')
                self.assertIn(expected_parameter, str(error.exception))

    def test_invalid_parameters_fail_explicitly(self):
        for case in ('missing', 'duplicate', 'blank', 'readonly', 'storage', 'set_failure'):
            with self.subTest(case=case):
                source, target = Element(1, 'Pantalla', 'Longitudinal'), Element(2)
                if case == 'missing': del target.parameters[NAMES[0]]
                elif case == 'duplicate': source.parameters[NAMES[0]].append(Parameter('Pantalla'))
                elif case == 'blank': source.parameters[NAMES[0]][0].value = ' '
                elif case == 'readonly': target.parameters[NAMES[0]][0].IsReadOnly = True
                elif case == 'storage': target.parameters[NAMES[0]][0].StorageType = 'Integer'
                elif case == 'set_failure': target.parameters[NAMES[0]][0].succeeds = False
                with self.assertRaises(Exception) as error:
                    self.inherit(target, source, 'Pantalla')
                self.assertIn(NAMES[0], str(error.exception))

if __name__ == '__main__':
    unittest.main()
