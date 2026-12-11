import os
from setuptools import setup, find_packages

setup(
    name='HOA-OS',
    version='0.2',
    packages=find_packages(exclude=['tests', 'tests.*', 'my_venv*', '.venv*']),
    install_requires=[
        'requests', 'psycopg2-binary', 'psycopg[binary]', 'PyYAML', 'Flask',
        'waitress', 'Werkzeug', 'pyOpenSSL', 'cryptography',
    ],

    entry_points={
        'console_scripts': [
            'hoa_os_web=HOA_OS_Application.web_app.app:main',
            'sync_controller=HOA_OS_Application.archive.update_access_v2:main',
            'update_access=HOA_OS_Application.archive.update_access_v2:main',
            'deploy_triggers=HOA_OS_Application.deploy_triggers:main',
            'collect_metrics=HOA_OS_Application.archive.collect_metrics:main',
            'double_swipe_lock=HOA_OS_Application.double_swipe_lock:main'
        ]
    },
    package_data={
        'HOA_OS_Application.web_app': [
            'templates/*.html',
            'static/*',
            'static/*/*',
            'static/**/*',
        ],
    },
    include_package_data=True,
    python_requires='>=3.8',
    url='https://github.com/ebpowell/HOA_OS',
    license='GPL-v2',
    author='ebpowell',
    author_email='ebpowell.chip@gmail.com',
    description='HOA_OS - Homeowners Association Door Controller & Property Operations System'
)
