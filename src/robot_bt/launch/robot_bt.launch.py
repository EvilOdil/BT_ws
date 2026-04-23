from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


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
        Node(
            package='robot_bt',
            executable='robot_bt',
            output='screen',
            emulate_tty=True,
            arguments=[LaunchConfiguration('config')],
        ),
    ])
