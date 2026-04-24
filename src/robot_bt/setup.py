from setuptools import find_packages, setup

setup(
    name='robot_bt',
    version='0.1.0',
    packages=find_packages(),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/robot_bt']),
        ('share/robot_bt', ['package.xml']),
        ('share/robot_bt/config', ['config/default.yaml']),
        ('share/robot_bt/launch', ['launch/robot_bt.launch.py']),
    ],
    install_requires=[
        'setuptools',
        'py-trees>=2.4.0',
        'paho-mqtt>=2.0',
        'sqlalchemy>=2.0',
        'psycopg2-binary>=2.9',
        'pydantic>=2.0',
        'pyyaml>=6.0',
    ],
    zip_safe=True,
    maintainer='EvilOdil',
    maintainer_email='odiljanandith@gmail.com',
    description='Behavior tree orchestrator for legged robot mapping and navigation',
    entry_points={
        'console_scripts': [
            'robot_bt = robot_bt.main:run',
        ],
    },
)
