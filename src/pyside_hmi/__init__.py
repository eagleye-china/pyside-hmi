# -*- coding: utf-8 -*-
from pathlib import Path
import sys

# 优先从本地的 pyproject.toml 读取版本号（开发模式）
if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

try:
    # 假设当前文件在 src/项目名/__init__.py，往上找 3 层就是项目根目录
    _pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    with open(_pyproject_path, "rb") as f:
        _data = tomllib.load(f)
        __version__ = _data["project"]["version"]
except Exception:  # noqa: BLE001
    # 如果读不到，再尝试从已安装的包元数据读取（生产模式）
    from importlib.metadata import version, PackageNotFoundError
    try:
        __version__ = version("pyside-hmi")
    except PackageNotFoundError:
        __version__ = "0.1.0"

QML_ROOT = (Path(__file__).resolve().parent / "qml").as_posix()

__all__ = ["__version__", "QML_ROOT", "init_hmi"]


def init_hmi(engine) -> object:
    """向 ``QQmlEngine`` 注册 Nova 基座与 ``Nova.HMI.*`` 模块。

    内部调用 ``init_nova(engine)``，因此调用方无需再单独初始化 pyside-nova。
    返回传入的 engine，便于链式使用；保持 0.1.0 既有入口不变。
    """
    from pyside_nova import init_nova

    init_nova(engine)
    engine.addImportPath(QML_ROOT)
    engine.addImportPath("qrc:/nova_hmi")
    try:
        from .qml import resources_rc  # noqa: F401
    except ImportError:
        pass
    return engine
