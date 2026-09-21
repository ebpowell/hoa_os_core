import os
from setuptools import setup, find_packages

setup(
    name='BeSeen Door Controller - HOA Tools',
    version='0.2',
    packages=find_packages(),

    entry_points={
        'console_scripts': [
            'get_swipes=door_controller.cli_synch_tools.get_swipes:main',
            'get_acl_from_controller=door_controller.cli_synch_tools.get_acl_from_controller:main',
            'get_foblist_from_controller=door_controller.cli_synch_tools.get_foblist_from_controller:main',
            'list_fobs_simple=door_controller.cli_synch_tools.list_fobs_simple:main',
            'list_fobs=door_controller.cli_synch_tools.list_fobs_simple:main',
            'BeSeen_driver=door_controller.cli_synch_tools.BeSeen_driver:main',
            'BeSeen_web=HOA_OS_Application.web_app.app:main',
            'sync_controller=HOA_OS_Application.update_access_v2:main',
            'trim_fobs=HOA_OS_Application.trim_fobs:main',
            'update_access=HOA_OS_Application.update_access_v2:main',
            'deploy_triggers=HOA_OS_Application.deploy_triggers:main',
            'collect_metrics=HOA_OS_Application.collect_metrics:main'
        ]
    },
    package_data={
        'HOA_OS_Application.web_app': ['templates/*.html'],
        'door_controller.key_management_application.web_app': ['templates/*.html'],
    },
    include_package_data=True,
    python_requires='>=3.8',
    url='https://github.com/ebpowell/HOA_OS',
    license='GPL-v2',
    author='ebpowell',
    author_email='ebpowell.chip@gmail.com',
    description='Simplified, HOA Focused toolset for managing door access using the BeSeen Door Controller board.'
)
