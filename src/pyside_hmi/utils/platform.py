# src/pyside_hmi/utils/platform.py
"""运行平台自动识别与自适应布局断点判据（单一事实源）。

设计约束
--------
* 纯标准库也能导入：Qt 导入全部包在 try/except 中，无 PySide6 时安全降级
  为 ``"desktop"``，保证工具脚本 / 单元测试在任意环境不崩。
* 与 ``qml/main.qml`` 的 ``NovaScreen`` 使用同一判据：
  - ``is_compact(width)``：``width < 720`` 为紧凑屏；
  - ``layout_columns(width)``：``< 720 → 1``，``>= 720 → 2``，``>= 1200 → 3``；
  - 物理屏幕对角线 >= 7 英寸且短边 >= 600dp 判为 ``"tablet"``。
"""
from __future__ import annotations

import os
import sys

COMPACT_WIDTH = 720
WIDE_WIDTH = 1200
TABLET_MIN_INCHES = 7.0
TABLET_MIN_SHORT_DP = 600

# 典型 iOS 运行环境的环境变量标记（darwin 内核 + 以下任一变量）
_IOS_ENV_KEYS = (
    "XCODE_VERSION_ACTUAL",
    "IPHONEOS_DEPLOYMENT_TARGET",
    "IOS_DEVICE",
    "PYTHONIOS",
)


def is_compact(width: float) -> bool:
    """紧凑宽度判据：< 720 → True（与 QML NovaScreen.compact 一致）。"""
    return width < COMPACT_WIDTH


def layout_columns(width: float) -> int:
    """按可用宽度返回栏数：< 720 → 1，>= 720 → 2，>= 1200 → 3。"""
    if width >= WIDE_WIDTH:
        return 3
    if width >= COMPACT_WIDTH:
        return 2
    return 1


def detect_platform() -> str:
    """自动识别运行平台，返回 ``android`` / ``ios`` / ``tablet`` / ``desktop``。

    优先按系统平台与环境变量判定；随后尝试读取 Qt 主屏幕的物理尺寸，
    任一环节缺依赖或异常均安全降级为 ``"desktop"``。
    """
    if sys.platform == "android":
        return "android"
    if sys.platform == "ios" or (
        sys.platform == "darwin" and any(os.environ.get(k) for k in _IOS_ENV_KEYS)
    ):
        return "ios"

    try:
        from PySide6.QtGui import QGuiApplication
    except Exception:  # noqa: BLE001 - 无 PySide6 时安全降级
        return "desktop"

    try:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return "desktop"
        geometry = screen.geometry()
        dpr = float(screen.devicePixelRatio() or 1.0)
        dpi = float(screen.logicalDotsPerInch() or 96.0)
        if dpr <= 0 or dpi <= 0:
            return "desktop"
        # 像素 / DPR 归一为 dp，再按逻辑 DPI 折算物理英寸
        dp_w = float(geometry.width()) / dpr
        dp_h = float(geometry.height()) / dpr
        inch_w = dp_w / dpi
        inch_h = dp_h / dpi
        diagonal = (inch_w ** 2 + inch_h ** 2) ** 0.5
        short_dp = min(dp_w, dp_h)
        if diagonal >= TABLET_MIN_INCHES and short_dp >= TABLET_MIN_SHORT_DP:
            return "tablet"
    except Exception:  # noqa: BLE001 - 离屏/无显示服务器时安全降级
        return "desktop"
    return "desktop"


PLATFORM = detect_platform()
