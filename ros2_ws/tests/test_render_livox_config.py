import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


RENDERER = Path(__file__).resolve().parents[1] / "render_livox_config.py"


class LivoxConfigRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.json"
        self.output = self.root / "runtime.json"
        self.source.write_text(json.dumps({
            "Mid360s": {
                "host_net_info": [{"host_ip": "192.168.1.50", "cmd_data_port": 56101}],
            },
            "lidar_configs": [{"ip": "192.168.1.157", "pcl_data_type": 1}],
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_renderer(self, lidar_ip="192.168.1.157", host_ip="192.168.1.50"):
        return subprocess.run(
            [sys.executable, str(RENDERER), "--source", str(self.source),
             "--output", str(self.output), "--lidar-ip", lidar_ip,
             "--host-ip", host_ip],
            capture_output=True, text=True, check=False,
        )

    def test_overrides_both_network_addresses(self):
        result = self.run_renderer("192.168.8.20", "192.168.8.10")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(config["Mid360s"]["host_net_info"][0]["host_ip"], "192.168.8.10")
        self.assertEqual(config["lidar_configs"][0]["ip"], "192.168.8.20")
        self.assertEqual(config["lidar_configs"][0]["pcl_data_type"], 1)

    def test_rejects_invalid_ip_without_output(self):
        result = self.run_renderer("not-an-ip", "192.168.1.50")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
