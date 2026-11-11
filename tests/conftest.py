import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "libs" / "common", ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import os  # noqa: E402

import pytest  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: cần hệ thống đang chạy (docker compose up -d); "
                                       "bật bằng RWAV_INTEGRATION=1")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("RWAV_INTEGRATION") == "1":
        return
    skip = pytest.mark.skip(reason="test tích hợp: đặt RWAV_INTEGRATION=1 khi docker compose đang chạy")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
