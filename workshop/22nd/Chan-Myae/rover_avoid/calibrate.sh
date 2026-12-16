#!/bin/bash
# GS130W depth calibration in one command:  ./calibrate.sh [box face width in cm, default 8 = RDK X5 box]
cd "$(dirname "$0")"
WIDTH=${1:-8}
if systemctl --user is-active --quiet rdk-video.service; then
  echo "The Video Stream is using the camera."
  read -p "Stop it now? [y/N] " a
  [ "$a" = y ] || exit 1
  systemctl --user stop rdk-video.service
fi
source /opt/tros/humble/setup.bash
export ROS_LOG_DIR=$HOME/stereo_test/roslog
if ! pgrep -f "rclcpp_components/component_container|lib/mipi_cam" >/dev/null; then
  echo "Starting the camera (about 35 s)..."
  ./stereo.sh start; sleep 35
fi
[ -f calib_samples.json ] && mv calib_samples.json "calib_samples.$(date +%H%M%S).bak.json"
cat <<MSG

=== How to calibrate ===
 * Measure with the tape from the camera LENS FACE to the FRONT of the box, the same way every time.
 * Box in the middle of the picture, the ${WIDTH} cm face toward the camera.
 * Distances: 30, 50, 75, 100, 150 cm (30 cm is the closest the camera can measure).
 * Type the distance, press Enter, move the box, repeat. Type  undo  to delete a wrong point.
 * When finished, press Enter on an empty line.
 Live camera view: http://192.168.1.59:8000

MSG
python3 calibrate_depth.py --box-width-cm "$WIDTH"
echo
echo "Done. Results saved in ~/stereo_test/calib_samples.json - tell Claude, it can read them."
echo "To stop the camera:  ./stereo.sh stop"
