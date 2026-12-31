# src/pyside_hmi/runtime/_orbit_compat.py
"""pyside-orbit × PySide6 6.12.1 的局部兼容垫片（零修改 L1 源码）。

账实校准：本机 PySide6 6.12.1 的 Shiboken 拒绝在 ``QObject`` 子类上调用
``object.__setattr__``（报 ``can't apply this __setattr__ to X object``），
而 ``pyside-orbit`` 0.5.0 的 ``store/base.py`` / ``decorators.py`` / ``persist.py``
共 34 处使用该调用来做内部字段写入。

本模块仅在探测到该限制时，把 orbit store 三个模块内的 ``object`` 名字替换为
``_SafeObject``（其 ``__setattr__`` 对 QObject 委托 ``QObject.__setattr__``，
其余对象仍委托内置 ``object.__setattr__``）。不修改 pyside-orbit 任何文件、
不全局改写 ``builtins.object``、不改变 QML 与 store 的对外契约。

后续应在 pyside-orbit 侧统一改为 ``QObject.__setattr__``，届时本垫片自动失效。
"""
from __future__ import annotations

from PySide6.QtCore import QObject

_APPLIED = False


class _SafeObject:
    """仅在 ``object.__setattr__`` 被 Shiboken 拦截时使用的局部代理。"""

    @staticmethod
    def __setattr__(obj: object, name: str, value: object) -> None:
        if isinstance(obj, QObject):
            QObject.__setattr__(obj, name, value)
        else:
            object.__setattr__(obj, name, value)

    def __getattr__(self, name: str) -> object:
        return getattr(object, name)


def _is_blocked() -> bool:
    class _Probe(QObject):
        pass

    try:
        object.__setattr__(_Probe(), "_pyside_hmi_compat_probe", 1)
    except TypeError:
        return True
    return False


def ensure_orbit_compat() -> bool:
    """安装兼容垫片；返回是否实际启用。幂等。"""
    global _APPLIED
    if _APPLIED:
        return True
    if not _is_blocked():
        _APPLIED = True
        return False
    import pyside_orbit.store.base as _base
    import pyside_orbit.store.decorators as _decorators
    import pyside_orbit.store.persist as _persist

    for module in (_base, _decorators, _persist):
        module.object = _SafeObject  # type: ignore[attr-defined]
    _APPLIED = True
    return True
