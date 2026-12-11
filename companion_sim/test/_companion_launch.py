"""Shared pieces of the integration tests (test_launch_*.py).

Each test file launches one executable with launch_testing, then talks to
it over ROS like a user would: topics, services, the action, parameters.
After shutdown it checks the process exited cleanly.
"""

import ctypes
import os
import select
import tempfile
import time
import tty

import launch
import launch_ros.actions
import launch_testing.actions
import launch_testing.asserts
import pytest
import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import Pose2D
from std_srvs.srv import Empty, Trigger
from companion_interfaces.action import GoTo

from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
from rcl_interfaces.srv import SetParameters

from rclpy.action import ActionClient


from companion_interfaces.srv import Dash

# A domain of our own: never talk to a companion running on your desktop.
os.environ['ROS_DOMAIN_ID'] = os.environ.get('COMPANION_TEST_DOMAIN', '87')

TIMEOUT = 20.0


def _has_layer_shell():
    try:
        ctypes.CDLL('libgtk4-layer-shell.so.0')
        return True
    except OSError:
        return False


# Put these on generate_test_description: the launch_testing plugin copies
# its marks onto the test. (A module-level pytest.skip() would instead skip
# the whole session, unit tests included.)
needs_wayland = pytest.mark.skipif(
    not os.environ.get('WAYLAND_DISPLAY'),
    reason='needs a Wayland session (see scripts/headless-test.sh)')
needs_layer_shell = pytest.mark.skipif(
    not _has_layer_shell(),
    reason='gtk4-layer-shell is not installed (see scripts/install-gtk4-layer-shell.sh)')


def make_test_description(executable):
    node = launch_ros.actions.Node(package='companion_sim', executable=executable, output='screen')
    return launch.LaunchDescription([node, launch_testing.actions.ReadyToTest()])


class CompanionChecks:
    """Mixed into a unittest.TestCase by each test file."""

    @classmethod
    def setUpClass(cls):
        rclpy.init()
        cls.node = rclpy.create_node('companion_test')
        cls.pose = None

        def on_pose(msg):
            cls.pose = msg
        cls.node.create_subscription(Pose2D, '/companion/pose', on_pose, 10)

    @classmethod
    def tearDownClass(cls):
        cls.node.destroy_node()
        rclpy.shutdown()

    def spin_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)

    def wait_for(self, future, timeout=TIMEOUT):
        rclpy.spin_until_future_complete(self.node, future, timeout_sec=timeout)
        self.assertTrue(future.done(), 'no answer from the companion in time')
        return future.result()

    def call(self, srv_type, name, request):
        client = self.node.create_client(srv_type, name)
        self.assertTrue(client.wait_for_service(timeout_sec=TIMEOUT),
                        f'{name} is not available')
        return self.wait_for(client.call_async(request))

    def latest_pose(self):
        self.pose = None
        end = time.monotonic() + TIMEOUT
        while type(self).pose is None and time.monotonic() < end:
            rclpy.spin_once(self.node, timeout_sec=0.05)
        self.assertIsNotNone(type(self).pose, 'no /companion/pose received')
        return type(self).pose

    def test_0_starts(self, proc_output):
        proc_output.assertWaitFor('Companion spawned', timeout=TIMEOUT)

    def test_1_publishes_pose(self):
        pose = self.latest_pose()
        self.assertGreater(pose.x, 0.0)
        self.assertGreater(pose.y, 0.0)

    def test_2_attack_service(self):
        response = self.call(Trigger, '/companion/attack', Trigger.Request())
        self.assertTrue(response.success)
        self.assertIn('Hyah', response.message)
    def test_3_dash_waits_for_the_beam_in(self):
        # reset beams the companion in again: no dashing while it forms...
        self.call(Empty, '/companion/reset', Empty.Request())
        response = self.call(Dash, '/companion/dash', Dash.Request(distance=1.0))
        self.assertFalse(response.success)
        self.assertIn('materializing', response.message)
        # ...then it can.
        self.spin_for(1.2)
        response = self.call(Dash, '/companion/dash', Dash.Request(distance=1.0))
        self.assertTrue(response.success, response.message)
        self.assertAlmostEqual(response.distance, 1.0, places=3)

    def test_4_goto_action(self):
        self.spin_for(0.5)                       # let the dash land
        pose = self.latest_pose()
        client = ActionClient(self.node, GoTo, '/companion/goto')
        self.assertTrue(client.wait_for_server(timeout_sec=TIMEOUT))
        goal = GoTo.Goal(x=pose.x - 1.5, y=pose.y + 0.5, speed=0.0)
        handle = self.wait_for(client.send_goal_async(goal))
        self.assertTrue(handle.accepted)
        result = self.wait_for(handle.get_result_async())
        self.assertEqual(result.status, GoalStatus.STATUS_SUCCEEDED)
        self.assertAlmostEqual(result.result.x, goal.x, delta=0.1)
        self.assertAlmostEqual(result.result.y, goal.y, delta=0.1)

        far = GoTo.Goal(x=1e6, y=1e6, speed=0.0)
        handle = self.wait_for(client.send_goal_async(far))
        self.assertFalse(handle.accepted, 'a goal outside the world was accepted')
    def test_5_parameters(self):
        def set_color(color):
            value = ParameterValue(type=ParameterType.PARAMETER_STRING,
                                   string_value=color)
            request = SetParameters.Request(
                parameters=[Parameter(name='body_color', value=value)])
            return self.call(SetParameters, '/companion/set_parameters',
                             request).results[0]

        self.assertTrue(set_color('#ff9f43').successful)
        self.assertFalse(set_color('not-a-color').successful)



class ExitChecks:
    """After shutdown: the node must have exited cleanly (exit code 0)."""

    def test_clean_exit(self, proc_info):
        launch_testing.asserts.assertExitCodes(proc_info)
