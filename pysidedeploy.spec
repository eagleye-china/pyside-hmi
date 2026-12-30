# ⚠️ 本地镜像 · 非打包事实源
# 本文件由 nova-forge scaffold 生成，仅作本地参考 / 版本控制。
# 执行 nova-forge apk 时，WSL 引擎会在构建区重新生成同名 spec 并覆盖，
# 图标路径也会被解析为构建区绝对路径；改本文件不会影响打包结果。
# 要持久修改打包参数，请改 nova-forge 的 templates/tmpl_apk_spec.py
# 与 templates/tmpl_wsl_build.py（两者共用同一份常量）。
#
[app]
title = pyside-hmi
input_file = main.py
project_dir = .
source.dir = .
version = 0.2.0
requirements = python3==3.12.9,hostpython3==3.12.9,shiboken6,pyside6,pypinyin,setuptools,Cython,wheel
icon = assets/app_icon.png

[qt]

[android]
archs = arm64-v8a
api = 33
minapi = 26
allow_backup = True

[buildozer]
log_level = 1
warn_on_root = 0
arch = arm64-v8a
mode = debug
