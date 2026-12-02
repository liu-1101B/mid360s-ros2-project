#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
HELPER="${PROJECT_ROOT}/ros2_ws/lib/project_env.sh"
TMP_ROOT="$(mktemp -d)"
trap 'rm -rf "${TMP_ROOT}"' EXIT
mkdir -p "${TMP_ROOT}/config"
cat > "${TMP_ROOT}/config/system.env" <<'EOF'
LIDAR_IP=192.168.4.20
LIDAR_HOST_IP=192.168.4.10
DISK_MIN_FREE_GB=9
EOF
cat > "${TMP_ROOT}/config/system.local.env" <<'EOF'
LIDAR_IP=192.168.5.20
EOF

MID360_PROJECT_ROOT="${TMP_ROOT}" bash -c '
  set -euo pipefail
  source "$1"
  [[ "$ROS_WS" == "$MID360_PROJECT_ROOT/ros2_ws" ]]
  [[ "$ROS_INSTALL_SETUP" == "$MID360_PROJECT_ROOT/ros2_ws/install/setup.bash" ]]
  [[ "$LIDAR_IP" == "192.168.5.20" ]]
  [[ "$LIDAR_HOST_IP" == "192.168.4.10" ]]
  [[ "$DISK_MIN_FREE_GB" == "9" ]]
' _ "${HELPER}"

echo "project_env path and override checks passed"
