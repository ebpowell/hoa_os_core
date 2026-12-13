import os
from setuptools import setup, find_packages

BUILD_TARGET = os.environ.get('HOA_OS_BUILD_TARGET', 'all').strip().lower()

WEB_REQUIRES = [
    'Flask',
    'waitress',
    'Werkzeug',
    'psycopg2-binary',
    'PyYAML',
    'requests',
    'pyOpenSSL',
    'cryptography',
    'google-api-python-client',
    'google-auth',
]

EDGE_REQUIRES = [
    'psycopg2-binary',
    'psycopg[binary]',
    'PyYAML',
    'Flask',
    'waitress',
    'uhppoted',
    'httpx',
    'pydantic',
]

POSTGRES_REQUIRES = [
    'psycopg2-binary',
    'PyYAML',
    'Werkzeug',
    'google-api-python-client',
    'google-auth',
]

ALL_REQUIRES = list(dict.fromkeys(WEB_REQUIRES + EDGE_REQUIRES))

WEB_CONSOLE_SCRIPTS = [
    'hoa_os_web=HOA_OS_Application.web_app.app:main',
    'deploy_triggers=HOA_OS_Application.web_app.deploy_triggers:main',
]

EDGE_CONSOLE_SCRIPTS = [
    'hoa_os_edge=HOA_OS_Application.edge.edge_runner:main',
    'double_swipe_lock=HOA_OS_Application.edge.double_swipe_lock:main',
]

ARCHIVE_CONSOLE_SCRIPTS = [
    'sync_controller=HOA_OS_Application.archive.update_access_v2:main',
    'update_access=HOA_OS_Application.archive.update_access_v2:main',
    'collect_metrics=HOA_OS_Application.archive.collect_metrics:main',
]

WEB_PACKAGE_DATA = {
    'HOA_OS_Application.web_app': [
        'templates/*.html',
        'static/*',
        'static/*/*',
        'static/**/*',
    ],
}

BASE_EXCLUDES = ['tests', 'tests.*', 'my_venv*', '.venv*']

if BUILD_TARGET == 'web':
    packages = find_packages(
        exclude=BASE_EXCLUDES + ['HOA_OS_Application.edge*', 'HOA_OS_Application.archive*']
    )
    install_requires = WEB_REQUIRES
    console_scripts = WEB_CONSOLE_SCRIPTS
    package_data = WEB_PACKAGE_DATA
    include_package_data = True
elif BUILD_TARGET == 'edge':
    packages = find_packages(
        exclude=BASE_EXCLUDES + [
            'HOA_OS_Application.web_app*',
            'HOA_OS_Application.archive*',
            'GCal_Integration*',
        ]
    )
    install_requires = EDGE_REQUIRES
    console_scripts = EDGE_CONSOLE_SCRIPTS
    package_data = {}
    include_package_data = False
elif BUILD_TARGET == 'postgres':
    packages = find_packages(
        exclude=BASE_EXCLUDES + ['HOA_OS_Application.edge*', 'HOA_OS_Application.archive*']
    )
    install_requires = POSTGRES_REQUIRES
    console_scripts = []
    package_data = {}
    include_package_data = False
else:
    packages = find_packages(exclude=BASE_EXCLUDES)
    install_requires = ALL_REQUIRES
    console_scripts = WEB_CONSOLE_SCRIPTS + EDGE_CONSOLE_SCRIPTS + ARCHIVE_CONSOLE_SCRIPTS
    package_data = WEB_PACKAGE_DATA
    include_package_data = True

setup(
    name='HOA-OS',
    version='0.2',
    packages=packages,
    install_requires=install_requires,
    extras_require={
        'web': WEB_REQUIRES,
        'edge': EDGE_REQUIRES,
        'postgres': POSTGRES_REQUIRES,
        'all': ALL_REQUIRES,
    },
    entry_points={
        'console_scripts': console_scripts,
    },
    package_data=package_data,
    include_package_data=include_package_data,
    python_requires='>=3.8',
    url='https://github.com/ebpowell/HOA_OS',
    license='GPL-v2',
    author='ebpowell',
    author_email='ebpowell.chip@gmail.com',
    description='HOA_OS - Homeowners Association Door Controller & Property Operations System',
)
