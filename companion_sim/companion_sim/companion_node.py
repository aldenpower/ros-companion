"""The companion node: a pixel-art warrior that lives on your Wayland desktop.

"""

import os
import signal
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk

import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from std_msgs.msg import String

LAYER_SHELL_LIB = 'libgtk4-layer-shell.so.0'

class CompanionNode(Node):

    def __init__(self):
        super().__init__('companion_node')
        self.lock = threading.Lock()
        self.last_command = 'idle'
        self.create_subscription(String, '/user_command', self._on_command, 10)

    def _on_command(self, msg: String) -> None:
        self.last_command = msg.data
        self.get_logger().info(f'Companion Node: {self.last_command}')


class CompanionOverlay():

    def __init__(self, app, node):
        self.node = node
        gi.require_version('Gtk4LayerShell', '1.0')

        from gi.repository import Gtk4LayerShell as LayerShell
        self.LayerShell = LayerShell

        if not LayerShell.is_supported():
            node.get_logger().fatal(
                'This compositor does not support wlr-layer-shell '
                '(works on Hyprland, Sway, KDE; not on GNOME).')
            app.quit()
            return

        self.window = win = Gtk.Window(application=app, title='Companion')
        LayerShell.init_for_window(self.window)

        win.present()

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
    # gtk4-layer-shell must be loaded before libwayland-client, which Python
    # can't guarantee on its own: restart ourselves once with LD_PRELOAD.
    preload = os.environ.get('LD_PRELOAD', '')
    if LAYER_SHELL_LIB not in preload:
        os.environ['LD_PRELOAD'] = ':'.join(filter(None, [LAYER_SHELL_LIB, preload]))
        os.execv(sys.executable, [sys.executable, *sys.argv])
    main(args)


if __name__ == '__main__':
    main()
