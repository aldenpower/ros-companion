cmake_minimum_required(VERSION 3.8)
project(companion_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)

# Generates Python (and C/C++) code for our custom interfaces.
rosidl_generate_interfaces(${PROJECT_NAME}
  "action/GoTo.action"
  "srv/Dash.srv"
  "srv/Leap.srv"
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
