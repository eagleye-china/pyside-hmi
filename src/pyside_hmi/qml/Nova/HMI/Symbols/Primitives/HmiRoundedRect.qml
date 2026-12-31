// L1 基础图元：圆角矩形（委托 HmiRect，radius 默认 8）
import QtQuick
import Nova.Services
import Nova.HMI.Symbols 1.0 as Hmi

Hmi.HmiRect {
    id: root
    radius: 8
    fill: NovaTheme.surface
    stroke: NovaTheme.outline
    borderWidth: 1
}
