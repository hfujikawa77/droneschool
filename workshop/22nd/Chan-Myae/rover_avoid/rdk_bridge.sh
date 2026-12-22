#!/bin/bash
# Stereo obstacle bridge on the RDK with the GS130W calibration.
#   ./bridge.sh check          show what the camera sees (no MAVLink)
#   ./bridge.sh run            send obstacles to the autopilot (Control Center router, UDP 14553)
#   ./bridge.sh start          same as run, in the background (log: bridge_run.log)
#   ./bridge.sh stop           stop the background bridge (the camera keeps running; ./stereo.sh stop for that)
cd "$(dirname "$0")"
if [ "$1" = stop ]; then
  pkill -u "$USER" -f "^python3 -u stereo_obstacle_bridge.py" && echo "bridge stopped" || echo "bridge was not running"; exit 0
fi
if [ "$1" = start ]; then
  setsid nohup "$0" run > bridge_run.log 2>&1 < /dev/null &
  echo "bridge starting in the background; log: ~/stereo_test/bridge_run.log"; exit 0
fi
if systemctl --user is-active --quiet rdk-video.service; then
  echo "The Video Stream is using the camera. Stop it in the Control Center (Video Streams) first."; exit 1
fi
source /opt/tros/humble/setup.bash
export ROS_LOG_DIR=$HOME/stereo_test/roslog
if ! pgrep -f "rclcpp_components/component_container|lib/mipi_cam" >/dev/null; then echo "Starting the camera (about 35 s)..."; ./stereo.sh start; sleep 35; fi
case "$1" in
  check) exec python3 -u stereo_obstacle_bridge.py --source ros2 --calib gs130w_calib.json --check ;;
  run)   exec python3 -u stereo_obstacle_bridge.py --source ros2 --calib gs130w_calib.json --connect udpout:127.0.0.1:14553 ;;
  *)     echo "usage: ./bridge.sh check | run | start | stop"; exit 1 ;;
esac
