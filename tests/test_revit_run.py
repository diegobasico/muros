"""Pruebas del lanzador y el protocolo compartido con Dynamo sin Revit."""
import ast
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('revit_run', ROOT/'src/muros/revit_run.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def dynamo_namespace():
    tree = ast.parse((ROOT/'src/revit/generador.py').read_text(encoding='utf-8'))
    names = {'template_key', 'registration_path', 'valid_project_root', 'resolve_project', 'master_name'}
    subset = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
    def require(ok, msg):
        if not ok:
            raise RuntimeError(msg)
    ns = dict(Path=Path, os=os, hashlib=hashlib, json=json, require=require,
              PROJECT_ROOT=None, SELECTED_MASTER=None)
    exec(compile(subset, '<dynamo>', 'exec'), ns)
    return ns


class RevitLauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder/'muros'
        self.default = self.root/'templates/revit/plantilla.rvt'
        self.external = self.folder/'otro maestro.RVT'
        for p in [self.default, self.external, self.root/'pyproject.toml',
                  self.root/'templates/distribucion_acero.xlsx', self.root/'src/revit/datos.py',
                  self.root/'src/revit/generador.dyn']:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'test')
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.folder/'local'))
        env.start(); self.addCleanup(env.stop)
        # Solo se simula el chequeo Windows en el módulo; pathlib conserva su OS real.
        mock_os = SimpleNamespace(name='nt', path=os.path, environ=os.environ, replace=os.replace)
        for obj in [patch.object(runner,'os',mock_os), patch.object(runner,'project_root',return_value=self.root),
                    patch.object(runner,'launch'), patch.object(runner,'select_template')]:
            obj.start(); self.addCleanup(obj.stop)

    def test_default(self):
        self.assertEqual(runner.cli([]),0)
        runner.launch.assert_called_once_with(self.default,self.root)
        runner.select_template.assert_not_called()
        self.assertTrue(runner.registration_path(self.default).is_file())

    def test_dialog_initial_directory(self):
        runner.select_template.return_value=self.external
        self.assertEqual(runner.cli(['--template']),0)
        runner.select_template.assert_called_once_with(self.default.parent)
        runner.launch.assert_called_once_with(self.external,self.root)

    def test_cancel(self):
        runner.select_template.return_value=None
        self.assertEqual(runner.cli(['--template']),0)
        runner.launch.assert_not_called()
        self.assertFalse((self.folder/'local').exists())

    def test_explicit_external_and_dynamo_registration(self):
        self.assertEqual(runner.cli([str(self.external)]),0)
        runner.launch.assert_called_once_with(self.external,self.root)
        ns=dynamo_namespace()
        self.assertEqual(ns['registration_path'](self.external),runner.registration_path(self.external))
        root, selected=ns['resolve_project'](self.external)
        self.assertEqual(root,self.root)
        ns.update(PROJECT_ROOT=root,SELECTED_MASTER=selected)
        self.assertTrue(ns['master_name'](str(self.external)))
        self.assertFalse(ns['master_name'](str(self.folder/'not_selected.rvt')))
        self.assertEqual(self.external.read_bytes(),b'test')
        self.assertEqual(self.default.read_bytes(),b'test')

    def test_direct_canonical_and_legacy_master(self):
        ns=dynamo_namespace()
        root, selected=ns['resolve_project'](self.default)
        ns.update(PROJECT_ROOT=root,SELECTED_MASTER=selected)
        self.assertTrue(ns['master_name'](str(self.default)))
        self.assertTrue(ns['master_name'](str(self.root/'M01_TEST.rvt')))
        self.assertFalse(ns['master_name'](str(self.folder/'M01_TEST.rvt')))
        with self.assertRaises(RuntimeError): ns['resolve_project'](self.external)

    def test_invalid_path_and_conflict(self):
        self.assertEqual(runner.cli([str(self.folder/'missing.rvt')]),1)
        self.assertEqual(runner.cli([str(self.root/'pyproject.toml')]),1)
        with self.assertRaises(SystemExit) as err: runner.cli(['--template',str(self.external)])
        self.assertEqual(err.exception.code,2)
        runner.launch.assert_not_called()

    def test_stale_registration_rejected(self):
        runner.register_template(self.external,self.root)
        (self.root/'src/revit/datos.py').unlink()
        with self.assertRaises(RuntimeError): dynamo_namespace()['resolve_project'](self.external)

    def test_separate_template_registrations(self):
        runner.register_template(self.default,self.root)
        runner.register_template(self.external,self.root)
        self.assertNotEqual(runner.registration_path(self.default),runner.registration_path(self.external))
        self.assertTrue(runner.registration_path(self.default).is_file())
        self.assertTrue(runner.registration_path(self.external).is_file())


if __name__=='__main__': unittest.main()
