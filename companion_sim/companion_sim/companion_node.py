"""The companion node: a pixel-art warrior that lives on your Wayland desktop.

"""

import sys
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.executors import MultiThreadedExecutor
from std_msgs.msg import String


class CompanionNode(Node):

    def __init__(self):
        super().__init__('companion')
        self.last_command = 'idle'
        self.create_subscription(String, '/user_command', self._on_command, 10)

    def _on_command(self, msg: String) -> None:
        self.last_command = msg.data



def main(args=None):
    rclpy.init(args=args if args is not None else sys.argv)
    node = CompanionNode()

    executor = MultiThreadedExecutor()
    executor.add_node(node)

    # ROS spins in a background daemon thread so the main thread stays free.
    ros_thread = threading.Thread(target=executor.spin, daemon=True)
    ros_thread.start()

    try:
        while rclpy.ok():
            print(node.last_command)
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        executor.shutdown(timeout_sec=2.0)
        node.destroy_node()
        rclpy.try_shutdown()
        ros_thread.join(timeout=2.0)


if __name__ == '__main__':
    main()
