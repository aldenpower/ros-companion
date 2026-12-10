from glob import glob

from setuptools import find_packages, setup

package_name = 'companion_sim'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml'])
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='aldenpower',
    maintainer_email='andersonfdsl@proton.me',
    description='A pixel-art warrior companion that lives on your Wayland desktop and teaches ROS.',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'companion_node = companion_sim.companion_node:main_overlay',
            'demo = companion_sim.demo:main'
        ],
    },
)
