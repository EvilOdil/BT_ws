from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare

# Use the system Python 3.12 directly so that conda (which puts Python 3.13 on
# PATH via /usr/bin/env python3) cannot intercept the launch.
_PYTHON = '/usr/bin/python3'


def generate_launch_description():
    config_arg = DeclareLaunchArgument(
        'config',
        default_value=PathJoinSubstitution(
            [FindPackageShare('robot_bt'), 'config', 'default.yaml']
        ),
        description='Absolute path to the robot_bt config YAML',
    )

    return LaunchDescription([
        config_arg,
        ExecuteProcess(
            cmd=[_PYTHON, '-m', 'robot_bt.main', LaunchConfiguration('config')],
            output='screen',
            emulate_tty=True,
        ),
    ])
