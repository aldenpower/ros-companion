"""demo: a guided tour of everything the companion can do (~1.5 min).

Start a companion first (ros2 run companion_sim companion_overlay), then:
  ros2 run companion_sim demo

Every chapter uses one kind of ROS interface, and the companion narrates it
in its speech bubble. Read the code as a cheat sheet: it is written as a
plain top-to-bottom script.

Why blocking calls are fine here (unlike in trainer.py): the node is spun by
an executor in a *background thread*, so while this main thread waits in
client.call(...) or wait(future), that thread is free to deliver the
response. Inside a callback of a single-threaded node, the same call would
deadlock.

Gotcha: rclpy's Future.result() does NOT wait. It returns None if the
answer hasn't arrived yet. Use wait(future) below (or a done-callback).
"""

import math
import threading
import time

import rclpy
from action_msgs.msg import GoalStatus
from companion_interfaces.action import GoTo
from companion_interfaces.srv import Dash, Leap
from geometry_msgs.msg import Pose2D, Twist
from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
from rcl_interfaces.srv import SetParameters
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Empty, Trigger

STATUS = {GoalStatus.STATUS_SUCCEEDED: 'SUCCEEDED',
          GoalStatus.STATUS_CANCELED: 'CANCELED',
          GoalStatus.STATUS_ABORTED: 'ABORTED'}


def wait(future):
    """Block until an rclpy Future is done (needs another thread spinning)."""
    done = threading.Event()
    future.add_done_callback(lambda _f: done.set())
    done.wait()
    return future.result()


class Demo(Node):

    def __init__(self):
        super().__init__('demo')
        self.cmd_pub = self.create_publisher(Twist, '/companion/cmd_vel', 10)
        self.say_pub = self.create_publisher(String, '/companion/say', 10)
        self.mood_pub = self.create_publisher(String, '/companion/mood', 10)
        self.pose = None
        self.create_subscription(Pose2D, '/companion/pose', self._on_pose, 10)

        self.reset_cli = self.create_client(Empty, '/companion/reset')
        self.attack_cli = self.create_client(Trigger, '/companion/attack')
        self.dash_cli = self.create_client(Dash, '/companion/dash')
        self.leap_cli = self.create_client(Leap, '/companion/leap')
        self.param_cli = self.create_client(SetParameters, '/companion/set_parameters')
        self.goto = ActionClient(self, GoTo, '/companion/goto')

    def _on_pose(self, msg):
        self.pose = msg

    # ---- small helpers, one per kind of interface ------------------------------

    def chapter(self, number, title):
        self.get_logger().info(f'=== {number}. {title} ===')

    def say(self, text, pause=1.8):
        """Topic: publish a String; the companion shows it in a bubble."""
        self.get_logger().info(f'  say: {text}')
        self.say_pub.publish(String(data=text))
        time.sleep(pause)

    def drive(self, linear, angular, seconds):
        """Topic: cmd_vel must keep coming, or the companion stops after 1 s."""
        msg = Twist()
        msg.linear.x, msg.angular.z = float(linear), float(angular)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.cmd_pub.publish(msg)
            time.sleep(0.05)
        self.cmd_pub.publish(Twist())          # all zeros: stop

    def turn_to(self, heading):
        """Topic: rotate on the spot to an absolute heading, using /pose."""
        while True:
            error = math.atan2(math.sin(heading - self.pose.theta),
                               math.cos(heading - self.pose.theta))
            if abs(error) < 0.03:
                break
            msg = Twist()
            msg.angular.z = max(-4.0, min(4.0, 5.0 * error))
            self.cmd_pub.publish(msg)
            time.sleep(0.03)
        self.cmd_pub.publish(Twist())

    def mood(self, name, text):
        self.mood_pub.publish(String(data=name))
        self.say(f'{name}: {text}')

    def set_color(self, color):
        """Parameter: set_parameters is just a service every node has."""
        value = ParameterValue(type=ParameterType.PARAMETER_STRING, string_value=color)
        req = SetParameters.Request(parameters=[Parameter(name='body_color', value=value)])
        result = self.param_cli.call(req).results[0]
        self.get_logger().info(f'  body_color={color}: successful={result.successful}')

    def attack(self):
        """Service: Trigger has an empty request and a success+message reply."""
        return self.attack_cli.call(Trigger.Request()).message

    def dash(self, distance=0.0):
        """Service: our own Dash.srv, which can say no."""
        r = self.dash_cli.call(Dash.Request(distance=float(distance)))
        self.get_logger().info(f'  dash: success={r.success} distance={r.distance:.2f} '
                               f'"{r.message}"')
        return r

    def leap(self, x, y):
        """Service: Leap.srv answers at takeoff; we wait out the flight."""
        r = self.leap_cli.call(Leap.Request(x=float(x), y=float(y)))
        self.get_logger().info(f'  leap: success={r.success} distance={r.distance:.2f} '
                               f'flight={r.flight_time:.2f} s "{r.message}"')
        if r.success:
            time.sleep(r.flight_time)
        return r

    def go_to(self, x, y, speed=0.0, cancel_after=None):
        """Action: send a goal, watch feedback, get the result (or cancel)."""
        goal = GoTo.Goal(x=float(x), y=float(y), speed=float(speed))
        last_log = [0.0]

        def on_feedback(msg):
            if time.monotonic() - last_log[0] > 0.5:
                last_log[0] = time.monotonic()
                self.get_logger().info(
                    f'    feedback: {msg.feedback.distance_remaining:.2f} m to go')

        handle = wait(self.goto.send_goal_async(goal, feedback_callback=on_feedback))
        if not handle.accepted:
            self.get_logger().info(f'  goto ({x:.1f}, {y:.1f}): REJECTED')
            return 'REJECTED'
        result_future = handle.get_result_async()
        if cancel_after is not None:
            time.sleep(cancel_after)
            wait(handle.cancel_goal_async())
        response = wait(result_future)
        status = STATUS.get(response.status, str(response.status))
        self.get_logger().info(
            f'  goto ({x:.1f}, {y:.1f}): {status} after '
            f'{response.result.distance_traveled:.2f} m')
        return status

    def wait_for_companion(self):
        for cli in (self.reset_cli, self.attack_cli, self.dash_cli, self.param_cli):
            cli.wait_for_service()
        self.goto.wait_for_server()
        while self.pose is None:
            time.sleep(0.05)

    # ---- the tour -----------------------------------------------------------------

    def run(self):
        self.get_logger().info('Waiting for the companion...')
        self.wait_for_companion()

        self.chapter(1, 'Services: reset')
        self.reset_cli.call(Empty.Request())
        time.sleep(0.3)
        home = (self.pose.x, self.pose.y)
        self.get_logger().info(f'  home is ({home[0]:.2f}, {home[1]:.2f})')
        self.say('Hi! I am your ROS 2 companion.', 2.5)
        self.say("Let's tour everything I can do!", 2.2)

        self.chapter(2, 'Topics: /companion/cmd_vel')
        self.say('Topic cmd_vel: I walk...', 0.5)
        self.drive(2.0, 0.0, 1.0)
        self.say('...and turn...', 0.3)
        self.drive(0.0, 3.0, 1.0)
        self.say('...and walk in circles!', 0.3)
        self.drive(3.0, 2.5, 2.6)

        self.chapter(3, 'Topics: /companion/pose')
        p = self.pose
        self.say(f'Topic pose: x={p.x:.1f} y={p.y:.1f}', 2.5)

        self.chapter(4, 'Topics: /companion/mood')
        self.mood('surprised', 'Oh!')
        self.mood('sad', 'so sad...')
        self.mood('sleepy', 'zzz...')
        self.mood('happy', 'yay!')

        self.chapter(5, 'Parameters: body_color')
        self.say('Parameter body_color:', 1.0)
        for color in ('#ff9f43', '#a55eea', '#26de81', '#fc5c65', '#7ec8e3'):
            self.set_color(color)
            time.sleep(0.6)
        time.sleep(0.6)

        self.chapter(6, 'Services: /companion/attack (faster calls = faster swings)')
        self.say('Service attack, slowly...', 0.3)
        for _ in range(3):
            self.get_logger().info(f'  {self.attack()}')
            time.sleep(0.6)
        self.say('...now at 12 calls per second!', 0.2)
        for _ in range(18):
            msg = self.attack()
            time.sleep(1 / 12)
        self.get_logger().info(f'  {msg}')
        time.sleep(1.2)

        self.chapter(7, 'Actions: /companion/goto')
        self.say('Action goto: walking to a point', 0.2)
        self.go_to(home[0] + 4.0, home[1] + 2.5)
        self.say('Cancel a goal halfway...', 0.2)
        self.go_to(home[0] - 4.0, home[1] - 2.0, speed=2.0, cancel_after=1.2)
        self.say('Goals outside the world are rejected', 0.5)
        self.go_to(1000.0, 1000.0)
        time.sleep(1.2)
        self.say('A new goal replaces the old one', 0.2)
        first = threading.Thread(target=self.go_to,
                                 args=(home[0] + 4.0, home[1] - 2.5, 2.0))
        first.start()
        time.sleep(1.2)
        self.go_to(home[0], home[1])
        first.join()

        self.chapter(8, 'Services: /companion/dash (custom Dash.srv)')
        self.turn_to(math.pi)
        self.say('Service dash!', 0.4)
        self.dash()
        time.sleep(0.1)
        self.say('Dash again right away? Cooldown!', 0.2)
        self.dash()
        time.sleep(1.6)
        self.turn_to(0.0)
        self.say('Dash and strike!', 0.2)
        self.dash(5.0)
        time.sleep(0.25)
        for _ in range(8):
            self.attack()
            time.sleep(1 / 10)
        time.sleep(1.0)

        self.chapter(9, 'Services: /companion/leap (custom Leap.srv)')
        self.go_to(*home)
        self.say('Service leap: watch the ground!', 0.4)
        self.leap(home[0] + 3.0, home[1])
        time.sleep(1.2)
        self.say('And back, over there!', 0.4)
        self.leap(home[0] - 2.5, home[1] + 1.0)
        time.sleep(0.3)
        self.say('Leap again right away? Cooldown!', 0.2)
        self.leap(home[0], home[1])
        time.sleep(1.5)

        self.chapter(10, 'Back home')
        self.go_to(*home)
        self.turn_to(0.0)
        self.mood_pub.publish(String(data='happy'))
        self.say('That was everything! Try: ros2 run companion_sim demo', 3.0)
        self.get_logger().info('Demo finished.')


def main(args=None):
    rclpy.init(args=args)
    node = Demo()
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    spinner = threading.Thread(target=executor.spin, daemon=True)
    spinner.start()
    try:
        node.run()
    except KeyboardInterrupt:
        node.cmd_pub.publish(Twist())
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
