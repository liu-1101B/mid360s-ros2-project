"""Path validation for files exposed by the MID-360S Dashboard."""
from pathlib import Path


def resolve_download_path(kind, name, maps_dir, bags_dir):
    """Return (base, target) after enforcing directory and file-type boundaries.

    Raises PermissionError for traversal/escape attempts and FileNotFoundError
    for unsupported kinds, missing paths, or disallowed file types.
    """
    if kind not in {"maps", "bags"} or not name:
        raise FileNotFoundError("unsupported download target")
    base = (Path(maps_dir) if kind == "maps" else Path(bags_dir)).resolve()
    target = (base / name).resolve()
    if target == base or not target.is_relative_to(base):
        raise PermissionError("download path escapes its allowed directory")
    if kind == "maps":
        if not target.is_file() or target.suffix.lower() != ".pcd":
            raise FileNotFoundError("only PCD map files may be downloaded")
    elif not target.is_dir():
        raise FileNotFoundError("bag downloads must target a bag directory")
    return base, target
