# ⚠️ 本地镜像 · 非打包事实源
# 本文件由 nova-forge scaffold 生成，仅作本地参考 / 版本控制。
# 执行 nova-forge apk 时，WSL 引擎会在构建区重新生成同名 spec 并覆盖，
# 图标路径也会被解析为构建区绝对路径；改本文件不会影响打包结果。
# 要持久修改打包参数，请改 nova-forge 的 templates/tmpl_apk_spec.py
# 与 templates/tmpl_wsl_build.py（两者共用同一份常量）。
#
[app]
title = pyside-hmi
package.name = pyside_hmi
package.domain = com.nova
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,qml,json,ttf,svg,db
source.exclude_patterns = data/strokes_ui.json
version = 0.2.0
android.permissions = INTERNET,CAMERA
requirements = python3==3.12.9,hostpython3==3.12.9,shiboken6,pyside6,pypinyin
icon.filename = assets/app_icon.png

[buildozer]
log_level = 1
warn_on_root = 0
