"""
Guard tests enforcing strict package and container build isolation between
the Web/Cloud (`hoa-os-app`), Edge (`hoa-os-edge`), and Postgres images.
"""
import ast
import os
import subprocess
import sys
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _iter_py_files(rel_dir):
    base = os.path.join(REPO_ROOT, rel_dir)
    for root, _dirs, files in os.walk(base):
        if '__pycache__' in root:
            continue
        for f in files:
            if f.endswith('.py'):
                yield os.path.join(root, f)


def _extract_imports(path):
    with open(path, 'r', encoding='utf-8') as fh:
        tree = ast.parse(fh.read(), filename=path)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.lineno, node.module))
    return found


class TestPackageIsolation(unittest.TestCase):
    def test_web_app_does_not_import_edge_or_archive(self):
        forbidden_prefixes = (
            'HOA_OS_Application.edge',
            'HOA_OS_Application.archive',
            'uhppoted',
            'httpx',
            'pydantic',
        )
        offenders = []
        for path in _iter_py_files('HOA_OS_Application/web_app'):
            for lineno, mod in _extract_imports(path):
                if mod == 'psycopg' or mod.startswith('psycopg.') or any(
                    mod == p or mod.startswith(p + '.') for p in forbidden_prefixes
                ):
                    offenders.append(f"{os.path.relpath(path, REPO_ROOT)}:{lineno} imports {mod}")
        self.assertEqual(offenders, [], "web_app imports edge/archive modules:\n" + "\n".join(offenders))

    def test_edge_does_not_import_web_app_or_gcal_or_archive(self):
        forbidden_prefixes = (
            'HOA_OS_Application.web_app',
            'HOA_OS_Application.archive',
            'GCal_Integration',
            'googleapiclient',
            'google.oauth2',
        )
        offenders = []
        for path in _iter_py_files('HOA_OS_Application/edge'):
            for lineno, mod in _extract_imports(path):
                if any(mod == p or mod.startswith(p + '.') for p in forbidden_prefixes):
                    offenders.append(f"{os.path.relpath(path, REPO_ROOT)}:{lineno} imports {mod}")
        self.assertEqual(offenders, [], "edge imports web_app/GCal/archive modules:\n" + "\n".join(offenders))

    def test_shared_has_no_role_specific_imports(self):
        forbidden_prefixes = (
            'HOA_OS_Application.web_app',
            'HOA_OS_Application.edge',
            'HOA_OS_Application.archive',
            'GCal_Integration',
            'uhppoted',
            'flask',
            'psycopg2',
            'psycopg',
        )
        offenders = []
        for path in _iter_py_files('HOA_OS_Application/shared'):
            for lineno, mod in _extract_imports(path):
                if any(mod == p or mod.startswith(p + '.') for p in forbidden_prefixes):
                    offenders.append(f"{os.path.relpath(path, REPO_ROOT)}:{lineno} imports {mod}")
        self.assertEqual(offenders, [], "shared imports role-specific modules:\n" + "\n".join(offenders))


class TestDockerfileGranularity(unittest.TestCase):
    def _read_active_lines(self, filename):
        with open(os.path.join(REPO_ROOT, filename), 'r', encoding='utf-8') as fh:
            return "\n".join(
                line for line in fh.read().splitlines()
                if not line.lstrip().startswith('#')
            )

    def test_web_dockerfile_excludes_edge_and_archive(self):
        content = self._read_active_lines('Dockerfile.hoa-os-app')
        self.assertIn('HOA_OS_BUILD_TARGET=web', content)
        self.assertIn('requirements_web.txt', content)
        self.assertIn('COPY HOA_OS_Application/web_app', content)
        self.assertIn('COPY HOA_OS_Application/shared', content)
        self.assertNotIn('COPY HOA_OS_Application /app/HOA_OS_Application', content)
        self.assertNotIn('HOA_OS_Application/edge', content)
        self.assertNotIn('HOA_OS_Application/archive', content)
        self.assertNotIn('cmake', content)

    def test_edge_dockerfile_excludes_web_and_uses_multistage_runtime(self):
        content = self._read_active_lines('Dockerfile.edge')
        self.assertIn('HOA_OS_BUILD_TARGET=edge', content)
        self.assertIn('requirements_edge.txt', content)
        self.assertIn('COPY HOA_OS_Application/edge', content)
        self.assertIn('COPY HOA_OS_Application/shared', content)
        self.assertNotIn('COPY HOA_OS_Application /app/HOA_OS_Application', content)
        self.assertNotIn('HOA_OS_Application/web_app', content)
        self.assertNotIn('GCal_Integration', content)
        self.assertNotIn('build-essential', content)

    def test_postgres_dockerfile_excludes_edge_and_web_ui(self):
        content = self._read_active_lines('Dockerfile.postgres')
        self.assertIn('HOA_OS_BUILD_TARGET=postgres', content)
        self.assertIn('requirements_pg.txt', content)
        self.assertNotIn('COPY HOA_OS_Application /app/HOA_OS_Application', content)
        self.assertNotIn('HOA_OS_Application/edge', content)
        self.assertNotIn('HOA_OS_Application/web_app/app.py', content)
        self.assertNotIn('HOA_OS_Application/web_app/templates', content)

    def test_dockerignore_exists_and_excludes_non_runtime_assets(self):
        content = self._read_active_lines('.dockerignore')
        for entry in ('.git', 'documentation/', 'tests/', 'images_logos/'):
            self.assertIn(entry, content)


class TestSetupBuildTargets(unittest.TestCase):
    def _eval_setup_packages(self, target):
        script = (
            "import fnmatch, json, os, sys, types\n"
            "try:\n"
            "    import setuptools\n"
            "except ImportError:\n"
            "    setuptools = types.ModuleType('setuptools')\n"
            "    def _find_packages(where='.', exclude=()):\n"
            "        pkgs = []\n"
            "        for root, dirs, files in os.walk(where):\n"
            "            dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']\n"
            "            if '__init__.py' in files:\n"
            "                rel = os.path.relpath(root, where)\n"
            "                if rel != '.':\n"
            "                    pkg = rel.replace(os.sep, '.')\n"
            "                    if not any(fnmatch.fnmatchcase(pkg, pat) for pat in exclude):\n"
            "                        pkgs.append(pkg)\n"
            "        return sorted(pkgs)\n"
            "    setuptools.find_packages = _find_packages\n"
            "    sys.modules['setuptools'] = setuptools\n"
            "captured = {}\n"
            "def fake_setup(**kw):\n"
            "    captured['packages'] = sorted(kw.get('packages', []))\n"
            "    captured['scripts'] = sorted(kw.get('entry_points', {}).get('console_scripts', []))\n"
            "    captured['requires'] = sorted(kw.get('install_requires', []))\n"
            "setuptools.setup = fake_setup\n"
            "with open('setup.py') as fh:\n"
            "    exec(compile(fh.read(), 'setup.py', 'exec'), {'__file__': 'setup.py'})\n"
            "print(json.dumps(captured))\n"
        )
        env = os.environ.copy()
        env['HOA_OS_BUILD_TARGET'] = target
        res = subprocess.run(
            [sys.executable, '-c', script],
            cwd=REPO_ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        import json
        return json.loads(res.stdout)

    def test_web_target_packages_and_requires(self):
        meta = self._eval_setup_packages('web')
        self.assertIn('HOA_OS_Application.web_app', meta['packages'])
        self.assertIn('HOA_OS_Application.shared', meta['packages'])
        self.assertIn('GCal_Integration', meta['packages'])
        self.assertNotIn('HOA_OS_Application.edge', meta['packages'])
        self.assertNotIn('HOA_OS_Application.archive', meta['packages'])
        self.assertNotIn('uhppoted', meta['requires'])
        self.assertNotIn('httpx', meta['requires'])
        self.assertTrue(any(s.startswith('hoa_os_web=') for s in meta['scripts']))
        self.assertFalse(any(s.startswith('hoa_os_edge=') for s in meta['scripts']))

    def test_edge_target_packages_and_requires(self):
        meta = self._eval_setup_packages('edge')
        self.assertIn('HOA_OS_Application.edge', meta['packages'])
        self.assertIn('HOA_OS_Application.shared', meta['packages'])
        self.assertNotIn('HOA_OS_Application.web_app', meta['packages'])
        self.assertNotIn('HOA_OS_Application.archive', meta['packages'])
        self.assertNotIn('GCal_Integration', meta['packages'])
        self.assertIn('uhppoted', meta['requires'])
        self.assertNotIn('google-api-python-client', meta['requires'])
        self.assertTrue(any(s.startswith('hoa_os_edge=') for s in meta['scripts']))
        self.assertFalse(any(s.startswith('hoa_os_web=') for s in meta['scripts']))

    def test_postgres_target_packages_and_requires(self):
        meta = self._eval_setup_packages('postgres')
        self.assertIn('HOA_OS_Application.shared', meta['packages'])
        self.assertIn('GCal_Integration', meta['packages'])
        self.assertNotIn('HOA_OS_Application.edge', meta['packages'])
        self.assertNotIn('HOA_OS_Application.archive', meta['packages'])
        self.assertEqual(meta['scripts'], [])
        self.assertNotIn('Flask', meta['requires'])
        self.assertNotIn('uhppoted', meta['requires'])


if __name__ == '__main__':
    unittest.main()
