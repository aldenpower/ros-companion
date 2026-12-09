"""The companion node: a pixel-art warrior that lives on your Wayland desktop.

"""

import os
import signal
import sys
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk

from companion_interfaces.srv import Dash

import rclpy
from geometry_msgs.msg import Pose2D, Twist
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from std_msgs.msg import String

from . import sprites
from .drawing import (bubble_width, draw_companion, draw_effects, hex_to_rgb)
from .model import Companion

from std_srvs.srv import Trigger

FRAME_MS = 16
GOTO_HZ = 30.0
GOTO_DEFAULT_SPEED = 3.0
LAYER_SHELL_LIB = 'libgtk4-layer-shell.so.0'

class CompanionNode(Node):

    def __init__(self):
        super().__init__('companion_overlay')
        self.lock = threading.Lock()
        self.model = Companion()
        self._goto = None              # goal handle currently in control

        self.declare_parameter('body_color', '#7ec8e3')

        self.create_subscription(Twist, '/companion/cmd_vel', self._on_cmd_vel, 10)

        self.create_service(Trigger, '/companion/attack', self._on_attack)
        self.create_service(Dash, '/companion/dash', self._on_dash)

        self.pose_pub = self.create_publisher(Pose2D, '/companion/pose', 10)
        self.declare_parameter('pixel_size', 4)
        self.declare_parameter('pixels_per_meter', 50.0)
        self.body_rgb = hex_to_rgb(self.get_parameter('body_color').value)

    def log_spawn(self, extra=''):
        m = self.model
        self.get_logger().info(
            f'Companion spawned at x={m.x:.2f} y={m.y:.2f} '
            f'theta={m.theta:.2f} in a {m.width:.1f} x {m.height:.1f} m world{extra}')
    def _on_cmd_vel(self, msg: Twist):
        with self.lock:
            if self._goto is not None:
                self._stop_goto('cmd_vel took over')
            self.model.set_velocity(msg.linear.x, msg.angular.z, time.monotonic())

    def _on_attack(self, request, response):
        with self.lock:
            m = self.model
            m.attack(time.monotonic())
            combo, rate, swing = m.combo, m.attack_rate, m.attack_time
        response.success = True
        if combo == 1:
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
    def update(self, dt: float, now: float):
        if self.model.step(dt, now):
            self.get_logger().warn('Ouch! Hit the wall', throttle_duration_sec=1.0)
        msg = Pose2D(x=self.model.x, y=self.model.y, theta=self.model.theta)
        self.pose_pub.publish(msg)


class FrameLoop:
    """Shared per-frame logic: step the model, then redraw."""

    def __init__(self, node: CompanionNode):
        self.node = node
        self.last = time.monotonic()
        GLib.timeout_add(FRAME_MS, self._tick)

    def _tick(self):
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

    def after_update(self):
        pass


class CompanionOverlay(FrameLoop):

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
            m.reset()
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

        super().__init__(node)
        node.log_spawn(f' ({self.screen_w}x{self.screen_h} px screen)')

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

    def _to_screen(self, x, y):
        """World meters (y up) -> screen pixels (y down)."""
        return x * self.ppm, self.screen_h - y * self.ppm

    def _draw(self, _area, cr, _width, _height):
        ox, oy = self.origin

        def to_surface(x, y):
            sx, sy = self._to_screen(x, y)
            return sx - ox, sy - oy

        with self.node.lock:
            m, now, rgb = self.node.model, time.monotonic(), self.node.body_rgb
            draw_effects(cr, to_surface, self.ppm, self.px, m, now, rgb, 'back')
            draw_companion(cr, *to_surface(m.x, m.y), self.px, m, now, rgb)
            draw_effects(cr, to_surface, self.ppm, self.px, m, now, rgb, 'front')


def main(args=None):
    rclpy.init(args=args if args is not None else sys.argv)
    node = CompanionNode()

    executor = MultiThreadedExecutor()
    executor.add_node(node)

    def ros_spin():
        node.get_logger().info('ROS executor starting')

        try:
            executor.spin()
        except Exception as e:
            node.get_logger().error(f'ROS executor failed: {e}')
            raise

    # ROS spins in a background daemon thread so the main thread stays free.
    ros_thread = threading.Thread(target=ros_spin, daemon=True)
    ros_thread.start()

    view = CompanionOverlay
    app = Gtk.Application(application_id='org.ros.companion_sim',
                          flags=Gio.ApplicationFlags.NON_UNIQUE)

    app.connect('activate', lambda a: view(a, node))
    def on_sigint():
        app.quit()
        return GLib.SOURCE_CONTINUE

    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, on_sigint)
    try:
        app.run(None)  # None: don't let GTK parse the --ros-args
    finally:
        executor.shutdown(timeout_sec=2.0)
        node.destroy_node()
        rclpy.try_shutdown()
        ros_thread.join(timeout=2.0)


def main_overlay(args=None):
    preload = os.environ.get('LD_PRELOAD', '')
    if LAYER_SHELL_LIB not in preload:
        os.environ['LD_PRELOAD'] = ':'.join(filter(None, [LAYER_SHELL_LIB, preload]))
        os.execv(sys.executable, [sys.executable, *sys.argv])
    main(args)


if __name__ == '__main__':
    main()
