# src/pyside_hmi/main.py
"""pyside-hmi 多端自适应启动器：自动识别运行平台并交给 QML 自适应布局。"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from pyside_nova import init_nova

try:
    from .utils.platform import detect_platform, layout_columns
except ImportError:  # 直接以脚本方式运行 main.py 时回退到绝对导入
    from pyside_hmi.utils.platform import detect_platform, layout_columns


def main() -> int:
    app = QGuiApplication(sys.argv)

    # 自动识别当前运行平台：android / ios / tablet / desktop
    platform_name = detect_platform()
    initial_columns = layout_columns(1024)  # 与 qml/main.qml 初始宽度一致

    engine = QQmlApplicationEngine()
    # 注册 Nova.Services / Nova.Controls 的 QML 导入路径与组件库 qrc 资源
    init_nova(engine)
    ctx = engine.rootContext()
    ctx.setContextProperty("novaPlatform", platform_name)
    ctx.setContextProperty("novaInitialColumns", initial_columns)

    qml_file = Path(__file__).parent / "qml" / "main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_file)))
    if not engine.rootObjects():
        return -1
    # 同步注入 root 属性：QML 侧静态可解析，零 qmllint unqualified 告警
    win = engine.rootObjects()[0]
    win.setProperty("novaPlatform", platform_name)
    win.setProperty("novaInitialColumns", initial_columns)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
