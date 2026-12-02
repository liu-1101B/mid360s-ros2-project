import tempfile
import unittest
from pathlib import Path

from mid360_dashboard.path_security import resolve_download_path


class DownloadPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.maps = self.root / "maps"
        self.bags = self.root / "bags"
        self.maps.mkdir()
        self.bags.mkdir()
        (self.maps / "route.pcd").write_bytes(b"pcd")
        (self.bags / "route_bag").mkdir()
        self.outside = self.root / "secret.txt"
        self.outside.write_text("private", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_allows_pcd_map(self):
        base, target = resolve_download_path("maps", "route.pcd", self.maps, self.bags)
        self.assertEqual(base, self.maps.resolve())
        self.assertEqual(target, (self.maps / "route.pcd").resolve())

    def test_allows_bag_directory(self):
        _, target = resolve_download_path("bags", "route_bag", self.maps, self.bags)
        self.assertTrue(target.is_dir())

    def test_rejects_parent_traversal(self):
        with self.assertRaises(PermissionError):
            resolve_download_path("maps", "../secret.txt", self.maps, self.bags)

    def test_rejects_symlink_escape(self):
        (self.maps / "escape.pcd").symlink_to(self.outside)
        with self.assertRaises(PermissionError):
            resolve_download_path("maps", "escape.pcd", self.maps, self.bags)

    def test_rejects_non_pcd_map(self):
        (self.maps / "notes.txt").write_text("not a map", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            resolve_download_path("maps", "notes.txt", self.maps, self.bags)

    def test_rejects_bag_file(self):
        (self.bags / "metadata.yaml").write_text("metadata", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            resolve_download_path("bags", "metadata.yaml", self.maps, self.bags)


if __name__ == "__main__":
    unittest.main()
