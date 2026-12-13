"""
Guard test: HOA_OS must interact with BeSeen only through its REST API.

Fails if any HOA_OS source file imports BeSeen code (BeSeenDoorController.*,
door_controller.*) or if the BeSeen API blueprint is mounted in the web app.
"""
import ast
import os
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SOURCE_DIRS = ['HOA_OS_Application', 'GCal_Integration', 'PaymentProcessing', 'DocumentProcessing', 'tests']
FORBIDDEN_ROOTS = {'BeSeenDoorController', 'door_controller', 'ww_door_controller'}


def _python_files():
    for d in SOURCE_DIRS:
        for root, _dirs, files in os.walk(os.path.join(REPO_ROOT, d)):
            if '__pycache__' in root:
                continue
            for f in files:
                if f.endswith('.py'):
                    yield os.path.join(root, f)


class TestBeSeenDecoupling(unittest.TestCase):
    def test_no_beseen_python_imports(self):
        offenders = []
        for path in _python_files():
            with open(path, 'r', encoding='utf-8') as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module]
                for n in names:
                    if n.split('.')[0] in FORBIDDEN_ROOTS:
                        offenders.append(f"{os.path.relpath(path, REPO_ROOT)}:{node.lineno} imports {n}")
        self.assertEqual(offenders, [], "BeSeen code imported directly:\n" + "\n".join(offenders))

    def test_no_submodule(self):
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, '.gitmodules')))

    def test_web_app_does_not_mount_beseen_api(self):
        from HOA_OS_Application.web_app.app import app
        self.assertNotIn('api', app.blueprints)
        rules = {r.rule for r in app.url_map.iter_rules()}
        for beseen_route in ('/api/fob', '/api/fob/permissions', '/api/controller/fobs', '/api/swipes'):
            self.assertNotIn(beseen_route, rules)


if __name__ == '__main__':
    unittest.main()
