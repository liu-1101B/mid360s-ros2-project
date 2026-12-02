#!/usr/bin/env python3
"""Write provenance records for a MID-360S mapping experiment."""
import json
import os
import platform
import tempfile
from pathlib import Path


def build_record():
    bag = Path(os.environ["MID360_META_BAG"])
    map_path = Path(os.environ["MID360_META_MAP"])
    started = int(os.environ["MID360_META_STARTED"])
    ended = int(os.environ["MID360_META_ENDED"])
    return {
        "schema_version": 1,
        "experiment": os.environ["MID360_META_TAG"],
        "started_unix": started,
        "ended_unix": ended,
        "duration_seconds": max(0, ended - started),
        "sensor": {
            "model": "Livox MID-360S",
            "ip": os.environ["MID360_META_LIDAR_IP"],
            "host_interface": os.environ["MID360_META_IFACE"],
            "topics": [
                os.environ["MID360_META_LIDAR_TOPIC"],
                os.environ["MID360_META_IMU_TOPIC"],
            ],
        },
        "software": {
            "ros_distro": os.environ["MID360_META_ROS_DISTRO"],
            "platform": platform.platform(),
        },
        "artifacts": {
            "bag_directory": str(bag),
            "bag_metadata_valid": os.environ["MID360_META_BAG_VALID"] == "1",
            "map_file": str(map_path),
            "map_exists": map_path.is_file(),
            "map_size_bytes": map_path.stat().st_size if map_path.is_file() else 0,
        },
    }


def atomic_json_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def main():
    bag = Path(os.environ["MID360_META_BAG"])
    map_path = Path(os.environ["MID360_META_MAP"])
    record = build_record()
    if bag.is_dir():
        atomic_json_write(bag / "experiment.json", record)
    atomic_json_write(Path(str(map_path) + ".metadata.json"), record)


if __name__ == "__main__":
    main()
