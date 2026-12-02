#!/usr/bin/env python3
"""Render the Livox SDK device config from the centralized project settings."""
import argparse
import ipaddress
import json
import os
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--lidar-ip", required=True)
    parser.add_argument("--host-ip", required=True)
    args = parser.parse_args()

    # Fail early on malformed network settings instead of starting a driver
    # with an unusable SDK configuration.
    lidar_ip = str(ipaddress.IPv4Address(args.lidar_ip))
    host_ip = str(ipaddress.IPv4Address(args.host_ip))
    with args.source.open(encoding="utf-8") as stream:
        config = json.load(stream)

    try:
        host_info = config["Mid360s"]["host_net_info"]
        lidar_info = config["lidar_configs"]
        if not host_info or not lidar_info:
            raise ValueError("empty host_net_info or lidar_configs")
        host_info[0]["host_ip"] = host_ip
        lidar_info[0]["ip"] = lidar_ip
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"unexpected Livox config structure: {exc}") from exc

    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=args.output.name + ".", dir=args.output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp_name, args.output)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    print(f"Livox runtime config ready: {args.output}")


if __name__ == "__main__":
    main()
