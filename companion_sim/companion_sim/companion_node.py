"""The companion node: a pixel-art warrior that lives on your Wayland desktop.

Executable: companion_overlay. The warrior walks on top of your whole desktop,
in a transparent, click-through layer (wlroots-style compositors such as
Hyprland or Sway, and KDE; needs gtk4-layer-shell). The world is your
monitor, in meters: pixels_per_meter sets the scale.

ROS interface:

  Subscriptions
    /companion/cmd_vel   geometry_msgs/Twist   linear.x + angular.z drive it
                                               (takes over from a go-to goal)
    /companion/mood      std_msgs/String       happy | sad | sleepy | surprised
    /companion/say       std_msgs/String       show a speech bubble for 3 s
  Publications
    /companion/pose      geometry_msgs/Pose2D  x, y (meters), theta (rad)
  Services
    /companion/reset     std_srvs/Empty        beam back to the spawn pose
    /companion/attack    std_srvs/Trigger      swing the sword; call it faster
                                               (e.g. -r 10) for faster swings
    /companion/dash      companion_interfaces/Dash   burst forward along the
                                               heading (1 s cooldown)
    /companion/leap      companion_interfaces/Leap   jump to (x, y) and land
                                               with a ground-breaking strike
                                               (takes over from a go-to goal)
  Actions
    /companion/goto      companion_interfaces/GoTo   walk to (x, y), with
                                               distance_remaining feedback
  Parameters
    body_color           string  '#rrggbb' tunic color, can change at runtime
    spawn_x, spawn_y     double  where it appears (meters); < 0 = center
    spawn_theta          double  heading at spawn (radians)
    pixel_size           int     screen pixels per sprite pixel
    pixels_per_meter     double  how big a meter is on screen
    device_path          string  where the sword's device port appears
                                 (default /tmp/companion_tty; '' = none)

Device port: the sword is a joint you can also drive from outside, over a
pseudo-serial line, like hardware behind /dev/ttyUSB0. See device.py.

Threads: GTK and ROS each get one.
  GTK owns the main thread: a ~60 Hz timer steps the model and redraws.
  ROS spins a MultiThreadedExecutor in a background thread, so a go-to goal
  can run its control loop for seconds while topics and services keep
  flowing. Both threads touch the model, so every access holds self.lock.
"""

import math
import os
import signal
import sys
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk  # noqa: E402

import rclpy  # noqa: E402
from companion_interfaces.action import GoTo  # noqa: E402
from companion_interfaces.srv import Dash, Leap  # noqa: E402
from geometry_msgs.msg import Pose2D, Twist  # noqa: E402
from rcl_interfaces.msg import SetParametersResult  # noqa: E402
from rclpy.action import ActionServer, CancelResponse, GoalResponse  # noqa: E402
from rclpy.callback_groups import ReentrantCallbackGroup  # noqa: E402
from rclpy.executors import MultiThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from std_msgs.msg import String  # noqa: E402
from std_srvs.srv import Empty, Trigger  # noqa: E402

from . import sprites  # noqa: E402
from .device import DEFAULT_PATH, DevicePort  # noqa: E402
from .drawing import bubble_width, draw_frame, hex_to_rgb  # noqa: E402
from .model import GOTO_TOLERANCE, MOODS, Companion  # noqa: E402

FRAME_MS = 16
GOTO_HZ = 30.0             # control loop rate of a go-to goal
GOTO_DEFAULT_SPEED = 3.0   # m/s when the goal says speed: 0
LAYER_SHELL_LIB = 'libgtk4-layer-shell.so.0'


class CompanionNode(Node):

    def __init__(self):
        super().__init__('companion')
        self.lock = threading.Lock()
        self.model = Companion()
        self._goto = None              # goal handle currently in control
        self._goto_stop_reason = ''

        self.declare_parameter('body_color', '#7ec8e3')
        self.declare_parameter('spawn_x', -1.0)
        self.declare_parameter('spawn_y', -1.0)
        self.declare_parameter('spawn_theta', 0.0)
        self.declare_parameter('pixel_size', 4)
        self.declare_parameter('pixels_per_meter', 50.0)
        self.declare_parameter('device_path', DEFAULT_PATH)
        self.body_rgb = hex_to_rgb(self.get_parameter('body_color').value)
        self._apply_spawn(self.get_parameter('spawn_x').value,
                          self.get_parameter('spawn_y').value,
                          self.get_parameter('spawn_theta').value)
        self.model.reset()
        self.add_on_set_parameters_callback(self._on_params)

        self.device = None
        path = self.get_parameter('device_path').value
        if path:
            self.device = DevicePort(self.model, self.lock, time.monotonic, path)
            self.get_logger().info(
                f'Sword device port on {path} (-> {self.device.slave_name})')

        self.create_subscription(Twist, '/companion/cmd_vel', self._on_cmd_vel, 10)
        self.create_subscription(String, '/companion/mood', self._on_mood, 10)
        self.create_subscription(String, '/companion/say', self._on_say, 10)
        self.pose_pub = self.create_publisher(Pose2D, '/companion/pose', 10)
        self.create_service(Empty, '/companion/reset', self._on_reset)
        self.create_service(Trigger, '/companion/attack', self._on_attack)
        self.create_service(Dash, '/companion/dash', self._on_dash)
        self.create_service(Leap, '/companion/leap', self._on_leap)
        # Reentrant group: goal and cancel requests are handled even while
        # another goal's execute loop is running.
        self.goto_server = ActionServer(
            self, GoTo, '/companion/goto',
            execute_callback=self._execute_goto,
            goal_callback=self._on_goto_goal,
            cancel_callback=lambda _goal: CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())

    def log_spawn(self, extra=''):
        m = self.model
        self.get_logger().info(
            f'Companion spawned at x={m.x:.2f} y={m.y:.2f} '
            f'theta={m.theta:.2f} in a {m.width:.1f} x {m.height:.1f} m world{extra}')

    # ---- topic and service callbacks (ROS thread) --------------------------

    def _on_cmd_vel(self, msg: Twist):
        with self.lock:
            if self._goto is not None:
                self._stop_goto('cmd_vel took over')
            self.model.set_velocity(msg.linear.x, msg.angular.z, time.monotonic())

    def _on_mood(self, msg: String):
        with self.lock:
            ok = self.model.set_mood(msg.data, time.monotonic())
        if not ok:
            self.get_logger().warn(
                f'Unknown mood {msg.data!r}, try one of: {", ".join(MOODS)}')

    def _on_say(self, msg: String):
        with self.lock:
            self.model.say(msg.data, time.monotonic())

    def _on_reset(self, request, response):
        with self.lock:
            if self._goto is not None:
                self._stop_goto('reset')
            self.model.reset()
            self.model.beam_in(time.monotonic())      # arrive in a beam of light
            x, y = self.model.x, self.model.y
        self.get_logger().info(f'Reset to the spawn point x={x:.2f} y={y:.2f}')
        return response

    def _on_attack(self, request, response):
        with self.lock:
            m = self.model
            ok = m.attack(time.monotonic())
            combo, rate, swing = m.combo, m.attack_rate, m.attack_time
        response.success = ok
        if not ok:
            response.message = 'The sword is driven through the device port right now'
        elif combo == 1:
            response.message = f'Hyah! (swing {swing * 1000:.0f} ms)'
        else:
            response.message = (f'Hyah! combo x{combo} at {rate:.1f} calls/s '
                                f'-> swing {swing * 1000:.0f} ms')
        return response

    def _on_dash(self, request, response):
        with self.lock:
            ok, distance, message = self.model.dash(request.distance, time.monotonic())
        response.success, response.distance, response.message = ok, distance, message
        if not ok:
            self.get_logger().info(f'Dash refused: {message}')
        return response

    def _on_leap(self, request, response):
        with self.lock:
            ok, distance, flight, message = self.model.leap(
                request.x, request.y, time.monotonic())
            if ok and self._goto is not None:
                self._stop_goto('a leap took over')
        response.success, response.message = ok, message
        response.distance, response.flight_time = distance, flight
        if not ok:
            self.get_logger().info(f'Leap refused: {message}')
        return response

    def _apply_spawn(self, x, y, theta):
        """Negative x or y means 'center of the world' (its size may not be
        known yet: it comes from the monitor)."""
        self.model.set_spawn(x if x >= 0 else None, y if y >= 0 else None, theta)

    def _on_params(self, params):
        new = {p.name: p.value for p in params}
        if 'body_color' in new:
            try:
                self.body_rgb = hex_to_rgb(new['body_color'])
            except (ValueError, AttributeError) as e:
                return SetParametersResult(successful=False, reason=str(e))
        for name in ('pixel_size', 'pixels_per_meter', 'device_path'):
            if name in new:
                return SetParametersResult(
                    successful=False, reason=f'{name} is read at startup only')
        if {'spawn_x', 'spawn_y', 'spawn_theta'} & new.keys():
            get = self.get_parameter
            with self.lock:
                self._apply_spawn(new.get('spawn_x', get('spawn_x').value),
                                  new.get('spawn_y', get('spawn_y').value),
                                  new.get('spawn_theta', get('spawn_theta').value))
            self.get_logger().info('Spawn point changed; call /companion/reset to go there')
        return SetParametersResult(successful=True)

    # ---- the go-to action (ROS thread) ---------------------------------------

    def _on_goto_goal(self, goal):
        """Accept or reject a goal *before* it starts running."""
        with self.lock:
            m = self.model
            inside = m.contains(goal.x, goal.y)
            r, w, h = m.radius, m.width, m.height
        if not inside:
            self.get_logger().warn(
                f'Rejected go-to ({goal.x:.2f}, {goal.y:.2f}): outside the world '
                f'(x in [{r:.2f}, {w - r:.2f}], y in [{r:.2f}, {h - r:.2f}])')
            return GoalResponse.REJECT
        if goal.speed < 0:
            self.get_logger().warn('Rejected go-to: speed must be >= 0')
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _stop_goto(self, reason):
        """Take control away from the running goal (call with the lock held)."""
        self._goto = None
        self._goto_stop_reason = reason

    def stop_all_goals(self):
        with self.lock:
            self._stop_goto('shutting down')

    def _execute_goto(self, goal_handle):
        """Runs for as long as the walk takes: a small control loop."""
        goal = goal_handle.request
        speed = goal.speed if goal.speed > 0 else GOTO_DEFAULT_SPEED
        with self.lock:
            if self._goto is not None:
                self._stop_goto('replaced by a new goal')
            self._goto = goal_handle
            m = self.model
            last = (m.x, m.y)
        self.get_logger().info(
            f'Going to ({goal.x:.2f}, {goal.y:.2f}) at {speed:g} m/s')

        start, traveled = time.monotonic(), 0.0
        feedback = GoTo.Feedback()
        while True:
            with self.lock:
                if self._goto is not goal_handle:
                    outcome, reason = 'aborted', self._goto_stop_reason
                elif goal_handle.is_cancel_requested:
                    outcome, reason = 'canceled', 'cancel requested'
                    self._goto = None
                    m.set_velocity(0.0, 0.0, time.monotonic())
                else:
                    outcome = None
                    dist = m.steer_to(goal.x, goal.y, speed, time.monotonic())
                    traveled += math.hypot(m.x - last[0], m.y - last[1])
                    last = (m.x, m.y)
                    if dist < GOTO_TOLERANCE:
                        outcome, reason = 'succeeded', 'arrived'
                        self._goto = None
                x, y = m.x, m.y
            if outcome:
                break
            feedback.distance_remaining = dist
            goal_handle.publish_feedback(feedback)
            time.sleep(1.0 / GOTO_HZ)

        result = GoTo.Result(x=x, y=y, distance_traveled=traveled,
                             elapsed_time=time.monotonic() - start)
        {'succeeded': goal_handle.succeed,
         'canceled': goal_handle.canceled,
         'aborted': goal_handle.abort}[outcome]()
        self.get_logger().info(
            f'Go-to {outcome} ({reason}) at ({x:.2f}, {y:.2f}) after '
            f'{traveled:.2f} m in {result.elapsed_time:.1f} s')
        return result

    # ---- called once per frame by the GUI (GTK thread, lock held) ------------

    def update(self, dt: float, now: float):
        if self.model.step(dt, now):
            self.get_logger().warn('Ouch! Hit the wall', throttle_duration_sec=1.0)
        msg = Pose2D(x=self.model.x, y=self.model.y, theta=self.model.theta)
        self.pose_pub.publish(msg)


class CompanionOverlay:
    """The warrior on top of the whole desktop.

    The trick: instead of one transparent full-screen surface (expensive to
    repaint), use a small transparent layer-shell surface and move it around
    the screen by changing its margins from the top-left corner. While dash
    effects are alive the surface grows to cover them, then shrinks back.
    """

    SURFACE_W, SURFACE_H = 360, 220

    def __init__(self, app, node):
        self.node = node
        gi.require_version('Gtk4LayerShell', '1.0')
        import cairo
        from gi.repository import Gdk
        from gi.repository import Gtk4LayerShell as LayerShell
        self.LayerShell = LayerShell

        if not LayerShell.is_supported():
            node.get_logger().fatal(
                'This compositor does not support wlr-layer-shell '
                '(works on Hyprland, Sway, KDE; not on GNOME).')
            app.quit()
            return

        display = Gdk.Display.get_default()
        monitor = display.get_monitors().get_item(0)
        geo = monitor.get_geometry()
        self.screen_w, self.screen_h = geo.width, geo.height

        self.px = node.get_parameter('pixel_size').value
        self.ppm = node.get_parameter('pixels_per_meter').value
        with node.lock:
            m = node.model
            m.radius = sprites.FRAME_HEIGHT / 2 * self.px / self.ppm
            m.resize(self.screen_w / self.ppm, self.screen_h / self.ppm)
            m.reset()       # back to the spawn point, now that we know the size
            m.beam_in(time.monotonic())

        # Transparent background for our window only.
        css = Gtk.CssProvider()
        css.load_from_string('window.companion-overlay { background: none; }')
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.area = Gtk.DrawingArea()
        self.area.set_content_width(self.SURFACE_W)
        self.area.set_content_height(self.SURFACE_H)
        self.area.set_draw_func(self._draw)

        self.window = win = Gtk.Window(application=app, title='Companion')
        win.add_css_class('companion-overlay')
        win.set_child(self.area)
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, 'ros-companion')
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        LayerShell.set_monitor(win, monitor)
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        LayerShell.set_exclusive_zone(win, -1)   # ignore bars: margins from screen edge
        LayerShell.set_anchor(win, LayerShell.Edge.LEFT, True)
        LayerShell.set_anchor(win, LayerShell.Edge.TOP, True)
        # Empty input region: clicks go through to the windows underneath.
        win.connect('map', lambda w: w.get_surface().set_input_region(cairo.Region()))
        self.margins = (None, None)
        self.size = (self.SURFACE_W, self.SURFACE_H)
        self.origin = (0, 0)
        self.after_update()
        win.present()

        self.last = time.monotonic()
        GLib.timeout_add(FRAME_MS, self._tick)
        node.log_spawn(f' ({self.screen_w}x{self.screen_h} px screen)')

    def _tick(self):
        """Once per frame: step the model, follow it around, redraw."""
        if not rclpy.ok():
            self.window.get_application().quit()
            return GLib.SOURCE_REMOVE
        now = time.monotonic()
        with self.node.lock:
            self.node.update(now - self.last, now)
            self.after_update()
        self.last = now
        self.area.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _to_screen(self, x, y):
        """World meters (y up) -> screen pixels (y down)."""
        return x * self.ppm, self.screen_h - y * self.ppm

    def after_update(self):
        m = self.node.model
        pts = [self._to_screen(m.x, m.y)]
        pts += [self._to_screen(*p) for p in m.effect_points(time.monotonic())]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        sw, sh = self.SURFACE_W, self.SURFACE_H
        # Room around every point: the companion sits slightly below the
        # surface's center so emotes and speech bubbles fit above it.
        left, right = min(xs) - sw / 2, max(xs) + sw / 2
        if m.speech:     # long bubbles reach past the default width
            right = max(right, pts[0][0] + bubble_width(m.speech, self.px) + 8)
        top, bottom = min(ys) - sh * 0.65, max(ys) + sh * 0.35
        w = int(min(max(right - left, sw), self.screen_w))
        h = int(min(max(bottom - top, sh), self.screen_h))
        left = int(min(max(left, 0), self.screen_w - w))      # stay on screen
        top = int(min(max(top, 0), self.screen_h - h))
        self.origin = (left, top)

        if (w, h) != self.size:
            self.area.set_content_width(w)
            self.area.set_content_height(h)
            self.size = (w, h)
        if (left, top) != self.margins:
            self.LayerShell.set_margin(self.window, self.LayerShell.Edge.LEFT, left)
            self.LayerShell.set_margin(self.window, self.LayerShell.Edge.TOP, top)
            self.margins = (left, top)

    def _draw(self, _area, cr, _width, _height):
        ox, oy = self.origin

        def to_surface(x, y):
            sx, sy = self._to_screen(x, y)
            return sx - ox, sy - oy

        with self.node.lock:
            draw_frame(cr, to_surface, self.ppm, self.px, self.node.model,
                       time.monotonic(), self.node.body_rgb)


def _run(args=None):
    rclpy.init(args=args if args is not None else sys.argv)
    node = CompanionNode()
    # ROS runs in its own thread; GTK keeps the main thread.
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    ros_thread = threading.Thread(target=executor.spin, daemon=True)
    ros_thread.start()

    app = Gtk.Application(application_id='org.ros.companion_sim',
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect('activate', lambda a: CompanionOverlay(a, node))
    # Ctrl+C in the terminal closes the window cleanly. Return SOURCE_CONTINUE
    # so the handler stays installed: `ros2 launch` may send a second SIGINT
    # while we shut down, and without a handler it would kill us mid-cleanup.
    def on_sigint():
        app.quit()
        return GLib.SOURCE_CONTINUE

    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, on_sigint)

    try:
        app.run(None)  # None: don't let GTK parse the --ros-args
    finally:
        node.stop_all_goals()          # let running go-to loops finish first
        executor.shutdown(timeout_sec=2.0)
        if node.device:
            node.device.close()
        node.destroy_node()
        rclpy.try_shutdown()
        ros_thread.join(timeout=2.0)


def main(args=None):
    # gtk4-layer-shell must be loaded before libwayland-client, which Python
    # can't guarantee on its own: restart ourselves once with LD_PRELOAD.
    preload = os.environ.get('LD_PRELOAD', '')
    if LAYER_SHELL_LIB not in preload:
        os.environ['LD_PRELOAD'] = ':'.join(filter(None, [LAYER_SHELL_LIB, preload]))
        os.execv(sys.executable, [sys.executable, *sys.argv])
    _run(args)


if __name__ == '__main__':
    main()
