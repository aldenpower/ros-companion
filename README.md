# ros-companion

<p align="center">
  <img src="docs/companion.gif" width="480"
       alt="A pixel-art warrior beams down in a column of light, swings its sword, dashes back and forth with afterimages and sparks, and walks back to its spot">
</p>

A pixel-art warrior companion that lives on your Wayland desktop and teaches ROS.

## Run it (Docker, Wayland host)

```bash
./docker/run.sh                # builds the image the first time, opens a shell
colcon build --symlink-install    # builds companion_interfaces, then companion_sim
source install/setup.bash

ros2 run companion_sim companion_node   # on your whole desktop
```
The overlay needs a compositor with `wlr-layer-shell` (Hyprland, Sway, KDE;
not GNOME).

## Quick tour

With a companion running, `ros2 run companion_sim demo` plays a ~1 minute
guided tour of every feature, narrated in the speech bubble:

1. reset (service)
2. walking and circles (`cmd_vel` topic)
3. pose readout
4. moods
5. color changes (parameters)
6. slow swings, then a 12 calls/s combo (`attack` service)
7. go-to goals: succeeded, canceled, rejected, replaced (action)
8. dash and the dash cooldown (custom service)
9. leaps with ground breaks, and the leap cooldown (custom service)
10. back home

## Lessons

| Concept     | Try it |
|-------------|--------|
| Topics (pub) | `ros2 run teleop_twist_keyboard teleop_twist_keyboard --ros-args -r cmd_vel:=/companion/cmd_vel` |
| Topics (pub) | `ros2 topic pub --rate 1 /companion/cmd_vel geometry_msgs/msg/Twist "{linear: {x: 2.0}, angular: {z: 1.8}}"` (walk in a circle) |
| Topics (sub) | `ros2 topic echo /companion/pose` |
| Strings     | `ros2 topic pub --once /companion/say std_msgs/msg/String "{data: 'Hello ROS!'}"` |
| Moods       | `ros2 topic pub --once /companion/mood std_msgs/msg/String "{data: sleepy}"` (happy, sad, sleepy, surprised) |
| Services    | `ros2 service call /companion/attack std_srvs/srv/Trigger` (the response says `Hyah!`) |
| Call rate   | `ros2 service call -r 2 /companion/attack std_srvs/srv/Trigger`, then `-r 10`: the faster you call, the faster it swings, and the response reports the measured rate and swing time |
| Services    | `ros2 service call /companion/reset std_srvs/srv/Empty` (back to the spawn point) |
| Custom services | `ros2 service call /companion/dash companion_interfaces/srv/Dash "{distance: 0.0}"` (dash along the heading; see below) |
| Custom services | `ros2 service call /companion/leap companion_interfaces/srv/Leap "{x: 8.0, y: 5.5}"` (leap there and break the ground; see below) |
| Spawn point | `ros2 run companion_sim companion_node --ros-args -p spawn_x:=4.0 -p spawn_y:=2.0 -p spawn_theta:=1.57` (meters; negative = center) |
| Actions     | `ros2 action send_goal --feedback /companion/goto companion_interfaces/action/GoTo "{x: 20.0, y: 12.0, speed: 4.0}"` |
| Cancel a goal | press Ctrl+C on the `send_goal` above while it walks: status `CANCELED` |
| Preemption  | send a second goal while one is running: the first ends `ABORTED`; so does publishing `cmd_vel` |
| Goal rejection | `... GoTo "{x: 100.0, y: 5.0}"`: rejected, the node logs the world's limits |
| Custom interfaces | `ros2 interface show companion_interfaces/action/GoTo` |
| Parameters  | `ros2 param set /companion body_color '#ff9f43'` (tunic color) |
| Startup parameters | `ros2 run companion_sim companion_node --ros-args -p pixel_size:=6 -p pixels_per_meter:=80` |
| Introspection | `ros2 node info /companion`, `rqt_graph` |

## The dash service

`/companion/dash` ([Dash.srv](companion_interfaces/srv/Dash.srv)) bursts
forward along the current heading: 4 m by default, or the request's
`distance`. The dash takes 0.22 s with an ease-out, leaves fading
afterimages, speed lines and dust behind it, and lands with a shockwave and
a fan of sparks.

The response is a small lesson in service design: a request can be refused,
and the reply explains why.

## The leap service

`/companion/leap` ([Leap.srv](companion_interfaces/srv/Leap.srv)) is a go-to
through the air. Give it a point and the warrior:
1. crouches for 0.1 s,
2. jumps in an arc, with the sword raised and afterimages along the path (its
   shadow stays on the ground),
3. drives the sword down in a plunging strike just before touchdown,
4. breaks the ground where it lands. Cracks shoot out glowing hot, then cool
   and fade; chunks of rock fly out and bounce; dust and sparks burst out;
   a shockwave rolls across the ground.

```bash
ros2 service call /companion/leap companion_interfaces/srv/Leap "{x: 8.0, y: 5.5}"
```
## The go-to action

`/companion/goto` ([GoTo.action](companion_interfaces/action/GoTo.action))
walks to `(x, y)` in the same frame as `/companion/pose`. The goal is
`x, y, speed` (`speed: 0` = 3 m/s), feedback is `distance_remaining` at
30 Hz, and the result is where it stopped, the distance walked and the time
taken.

## The sword joint

The sword is not an animation: it is a revolute joint, driven like a hobby
servo. You give it a target angle, and it moves there as fast as its limits
allow, braking so it stops on the target. Its position therefore lags the
command, as it would on real hardware.

| | |
|---|---|
| Angle | 0 = pointing up (guard); positive = swung forward and down |
| Limits | −1.0 rad (raised behind the head) to +1.9 rad (down in front); targets outside are refused |
| Max velocity / acceleration | 60 rad/s, 1500 rad/s² |
| Per-move speed | a move can ask for a lower top speed, like a servo's "profile velocity" |

A swing from `/companion/attack` is a short program for this joint:
- an odd call winds up behind the head, then cuts down in front;
- an even call cuts back up;
- when the calls stop, the sword returns calmly to guard.

## The device port: the sword as hardware

The warrior on screen is the hardware, and it has a connector. At startup
the node opens a pseudo-terminal and links it at `/tmp/companion_tty` (the
`device_path` parameter; an empty string turns the port off). To anything
that opens it, it looks like a USB serial adapter with a microcontroller
behind it, like `/dev/ttyUSB0`. The code that talks to it is the code you
would write for a real board.

Talk to it by hand first (`socat` comes with the package's dependencies):

```bash
socat - /tmp/companion_tty,rawer
p                 # ok companion-sword 1
s 1.5             # ok       (the sword swings forward)
r                 # r 1.5000 0.0000
s 0 2             # ok       (back up, slowly: at most 2 rad/s)
s 3               # err limit -1.000 1.900
```

The protocol is plain text lines. Each request gets one reply ending in
`\n`; `\r` and `\r\n` are accepted too.

| Request | Reply | Meaning |
|---|---|---|
| `p` | `ok companion-sword 1` | ping: who are you, which protocol version |
| `r` | `r <position> <velocity>` | joint state, in rad and rad/s |
| `s <rad>` | `ok` | move to an angle |
| `s <rad> <rad/s>` | `ok` | move there at most this fast |
| (bad input) | `err <reason>` | `limit`, `bad number`, `unknown command`, `line too long`... |
