# Third-party notices and license audit

This file records the license evidence currently present in the vendored source tree.
It is an inventory, not a legal conclusion about the combined repository.

## Components

| Component | Evidence in this checkout | Current assessment |
|---|---|---|
| Livox SDK2 | `m360src/Livox-SDK2-master/LICENSE.txt` identifies the MIT License | MIT notice is present |
| Livox ROS Driver2 | `m360src/livox_ros_driver2-master/LICENSE.txt` identifies the MIT License; `package_ROS2.xml` declares MIT | Consistent in the checked files |
| FAST-LIO ROS2 | `m360src/FAST_LIO-ROS2/LICENSE` contains GNU GPL version 2 text; `package.xml` declares BSD | **Conflict: unresolved** |
| ikd-Tree | `m360src/ikd-Tree-main/LICENSE` contains GNU GPL version 2 text | GPLv2 notice is present; confirm exact upstream revision and whether local copies/patches retain the same terms |

## Required follow-up

1. Do not change the FAST-LIO `package.xml` license field merely to make it match the LICENSE file. First identify the exact upstream repository/revision and inspect its licensing history and any local source changes.
2. Record upstream repository URLs and immutable commit IDs for every vendored component. Directory names ending in `-master` do not identify a reproducible revision.
3. Review nested `3rdparty` directories and all copied dependencies for their own notices.
4. Preserve each upstream LICENSE/NOTICE file and add attribution for local modifications without removing upstream copyright notices.
5. Only after the conflict and provenance review is complete should the repository-level distribution/licensing statement be decided.

## Known upstream project references

- Livox SDK2: https://github.com/Livox-SDK/Livox-SDK2
- Livox ROS Driver2: https://github.com/Livox-SDK/livox_ros_driver2
- FAST-LIO: https://github.com/hku-mars/FAST_LIO
- ikd-Tree: https://github.com/hku-mars/ikd-Tree

The vendored copies contain local build/configuration changes. Their exact upstream commit ancestry has not yet been established in this repository, so no upstream commit IDs are asserted here.
