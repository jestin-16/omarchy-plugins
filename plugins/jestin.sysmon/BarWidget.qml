import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "jestin.sysmon"

  property int cpuPercent: 0
  property int ramPercent: 0
  property int swapPercent: 0
  property real usedGb: 0
  property real totalGb: 0
  property real freeGb: 0
  property real swapUsedGb: 0
  property real swapTotalGb: 0
  property string loadAvgText: ""
  property string uptimeText: ""

  property real prevCpuIdle: 0
  property real prevCpuTotal: 0
  property bool hasCpuSample: false
  property bool hoverOpen: false
  property bool hoverMounted: false

  readonly property string barMode: setting("barMode", "RAM") === "Both" ? "Both" : "RAM"
  readonly property bool stackedMode: !root.vertical && root.barMode === "Both"
  readonly property bool barHoverEligible: button.tooltipHovered && (!root.bar || !root.bar.activePopout)

  readonly property bool cpuHigh: cpuPercent >= 80
  readonly property bool ramHigh: ramPercent >= 85
  readonly property bool swapHigh: swapPercent >= 80
  readonly property string cpuTextValue: Commons.I18n.formatNumber(cpuPercent) + "%"
  readonly property string ramTextValue: Commons.I18n.formatNumber(ramPercent) + "%"
  readonly property string swapTextValue: Commons.I18n.formatNumber(swapPercent) + "%"

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function sampleNow() {
    meminfoFile.reload()
    if (root.hoverOpen || root.stackedMode || root.vertical) {
      statFile.reload()
    }
    if (root.hoverOpen) {
      loadavgFile.reload()
      uptimeFile.reload()
    }
  }

  function toggleBarMode() {
    var next = root.barMode === "RAM" ? "Both" : "RAM"
    var entry = { id: root.moduleName }
    for (var key in root.settings) if (key !== "id") entry[key] = root.settings[key]
    entry.barMode = next
    root.settings = entry
    if (root.bar && root.bar.shell && typeof root.bar.shell.updateEntryInline === "function")
      root.bar.shell.updateEntryInline(root.moduleName, entry)
  }

  function parseStat(raw) {
    var firstLine = String(raw || "").split("\n")[0] || ""
    var parts = firstLine.trim().split(/\s+/)
    if (parts.length < 5 || parts[0] !== "cpu") return

    var user = Number(parts[1]) || 0
    var nice = Number(parts[2]) || 0
    var sys = Number(parts[3]) || 0
    var idle = Number(parts[4]) || 0
    var iowait = Number(parts[5]) || 0
    var irq = Number(parts[6]) || 0
    var softirq = Number(parts[7]) || 0
    var steal = Number(parts[8]) || 0

    var idleAll = idle + iowait
    var total = user + nice + sys + idle + iowait + irq + softirq + steal
    if (!isFinite(idleAll) || !isFinite(total) || total <= 0) return

    if (hasCpuSample && total > prevCpuTotal) {
      var dIdle = idleAll - prevCpuIdle
      var dTotal = total - prevCpuTotal
      cpuPercent = Math.max(0, Math.min(100, Math.round(((dTotal - dIdle) / dTotal) * 100)))
    } else if (!hasCpuSample) {
      initialCpuTimer.restart()
    }

    prevCpuIdle = idleAll
    prevCpuTotal = total
    hasCpuSample = true
  }

  function parseMeminfo(raw) {
    var total = 0
    var avail = -1
    var free = 0
    var buffers = 0
    var cached = 0
    var swapTotal = 0
    var swapFree = 0
    var lines = String(raw || "").split("\n")
    var needDetails = root.hoverOpen

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i]
      if (line.indexOf("MemTotal:") === 0) total = parseInt(line.substring(9), 10) || 0
      else if (line.indexOf("MemAvailable:") === 0) avail = parseInt(line.substring(13), 10) || 0
      else if (!needDetails && total > 0 && avail >= 0) break
      else if (line.indexOf("MemFree:") === 0) free = parseInt(line.substring(8), 10) || 0
      else if (line.indexOf("Buffers:") === 0) buffers = parseInt(line.substring(8), 10) || 0
      else if (line.indexOf("Cached:") === 0) cached = parseInt(line.substring(7), 10) || 0
      else if (line.indexOf("SwapTotal:") === 0) swapTotal = parseInt(line.substring(10), 10) || 0
      else if (line.indexOf("SwapFree:") === 0) swapFree = parseInt(line.substring(9), 10) || 0
    }

    if (total <= 0) return
    if (avail < 0 || isNaN(avail)) avail = free + buffers + cached

    var used = Math.max(0, total - avail)
    ramPercent = Math.max(0, Math.min(100, Math.round((used / total) * 100)))

    if (needDetails) {
      usedGb = used / 1048576
      totalGb = total / 1048576
      freeGb = Math.max(0, totalGb - usedGb)
      var swapUsed = Math.max(0, swapTotal - swapFree)
      swapUsedGb = swapUsed / 1048576
      swapTotalGb = swapTotal / 1048576
      swapPercent = swapTotal > 0 ? Math.max(0, Math.min(100, Math.round((swapUsed / swapTotal) * 100))) : 0
    }
  }

  function parseLoadavg(raw) {
    var parts = String(raw || "").trim().split(/\s+/)
    if (parts.length < 3) return
    var l1 = Number(parts[0])
    var l5 = Number(parts[1])
    var l15 = Number(parts[2])
    if (!isFinite(l1) || !isFinite(l5) || !isFinite(l15)) return
    loadAvgText = Commons.I18n.formatNumber(l1, 2)
      + " · " + Commons.I18n.formatNumber(l5, 2)
      + " · " + Commons.I18n.formatNumber(l15, 2)
  }

  function parseUptime(raw) {
    var secs = Math.floor(Number(String(raw || "").trim().split(/\s+/)[0]) || 0)
    if (!isFinite(secs) || secs <= 0) {
      uptimeText = ""
      return
    }
    var days = Math.floor(secs / 86400)
    var hours = Math.floor((secs % 86400) / 3600)
    var mins = Math.floor((secs % 3600) / 60)
    if (days > 0) uptimeText = "Up " + days + "d " + hours + "h"
    else if (hours > 0) uptimeText = "Up " + hours + "h " + mins + "m"
    else uptimeText = "Up " + Math.max(1, mins) + "m"
  }

  onBarHoverEligibleChanged: {
    if (barHoverEligible) {
      hoverDelayTimer.restart()
    } else {
      hoverDelayTimer.stop()
      hoverOpen = false
    }
  }

  onHoverOpenChanged: {
    if (hoverOpen) {
      unmountHoverTimer.stop()
      hoverMounted = true
      sampleNow()
    } else {
      unmountHoverTimer.restart()
    }
  }

  FileView {
    id: statFile
    path: "/proc/stat"
    preload: false
    blockLoading: true
    watchChanges: false
    printErrors: false
    onLoaded: root.parseStat(text())
  }

  FileView {
    id: meminfoFile
    path: "/proc/meminfo"
    blockLoading: true
    watchChanges: false
    printErrors: false
    onLoaded: root.parseMeminfo(text())
  }

  FileView {
    id: loadavgFile
    path: "/proc/loadavg"
    preload: false
    blockLoading: true
    watchChanges: false
    printErrors: false
    onLoaded: root.parseLoadavg(text())
  }

  FileView {
    id: uptimeFile
    path: "/proc/uptime"
    preload: false
    blockLoading: true
    watchChanges: false
    printErrors: false
    onLoaded: root.parseUptime(text())
  }

  Timer {
    id: sampleTimer
    interval: root.hoverOpen ? 1000 : 5000
    running: root.visible
    repeat: true
    triggeredOnStart: true
    onTriggered: root.sampleNow()
  }

  Timer {
    id: initialCpuTimer
    interval: 400
    running: false
    repeat: false
    onTriggered: if (root.visible && (root.hoverOpen || root.stackedMode || root.vertical)) statFile.reload()
  }

  Timer {
    id: hoverDelayTimer
    interval: 160
    repeat: false
    onTriggered: {
      if (root.barHoverEligible) root.hoverOpen = true
    }
  }

  Timer {
    id: unmountHoverTimer
    interval: 180
    repeat: false
    onTriggered: {
      if (!root.hoverOpen) {
        root.hoverMounted = false
        root.hasCpuSample = false
      }
    }
  }

  FontMetrics {
    id: ramMetrics
    font: ramVal.font
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    labelVisible: false
    hasVisualContent: true
    fontSize: Style.bar.iconFont
    horizontalMargin: 6
    fixedWidth: {
      if (root.vertical) return -1
      var contentW = root.stackedMode && stackedLoader.item ? stackedLoader.item.width : ramMeter.width
      return Math.round(contentW + scaledHorizontalMargin * 2)
    }
    fixedHeight: root.vertical ? Style.bar.iconSlot * 2 : -1
    tooltipText: ""
    onPressed: function(b) {
      hoverDelayTimer.stop()
      root.hoverOpen = false
      if (b === Qt.RightButton) root.toggleBarMode()
      else if (root.bar) root.bar.run("omarchy-launch-or-focus-tui btop")
    }

    Rectangle {
      visible: !root.vertical
      anchors.centerIn: parent
      width: Math.round((root.stackedMode && stackedLoader.item ? stackedLoader.item.width : ramMeter.width) + Style.space(10))
      height: Math.min(button.height - Style.space(4), Math.max(Style.space(18), Math.round(button.barSize * 0.78)))
      radius: Math.round(height / 2)
      color: button.foreground
      opacity: button.tooltipHovered ? 0.09 : 0
      Behavior on opacity {
        NumberAnimation { duration: Style.duration(120) }
      }
    }

    // Compact single-line RAM label + percentage at one uniform smaller size and color
    Row {
      id: ramMeter
      visible: !root.vertical && !root.stackedMode
      anchors.centerIn: parent
      anchors.horizontalCenterOffset: -1
      spacing: Style.space(4)
      scale: button.pressScale

      readonly property int barFontSize: Math.max(9, Math.round(Style.bar.iconFont * 0.85))
      readonly property real figureOffsetY: (ramMetrics.descent - ramMetrics.ascent + ramMetrics.tightBoundingRect("0").height) / 2 + 1
      readonly property color labelColor: root.ramHigh ? button.activeColor : button.foreground

      Text {
        id: ramLabel
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: ramMeter.figureOffsetY
        textFormat: Text.PlainText
        text: "RAM"
        color: ramMeter.labelColor
        font.family: button.fontFamily
        font.pixelSize: ramMeter.barFontSize
        renderType: Text.NativeRendering
      }

      Text {
        id: ramVal
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: ramMeter.figureOffsetY
        textFormat: Text.PlainText
        text: root.ramTextValue
        color: ramMeter.labelColor
        font.family: button.fontFamily
        font.pixelSize: ramMeter.barFontSize
        renderType: Text.NativeRendering
      }
    }

    // Lazy-loaded only when stacked ("Both") or vertical mode is used
    Loader {
      id: stackedLoader
      active: root.stackedMode || root.vertical
      anchors.centerIn: parent
      sourceComponent: Component {
        Item {
          width: root.vertical ? button.width : stackedChip.width
          height: root.vertical ? button.height : stackedChip.height

          readonly property int chipFontSize: Math.max(8, Math.round(button.fontSize * 0.75))

          FontMetrics {
            id: chipMetrics
            font.family: button.fontFamily
            font.pixelSize: chipFontSize
            font.weight: Font.Medium
          }

          Column {
            id: stackedChip
            visible: root.stackedMode
            anchors.centerIn: parent
            width: Math.max(
              Math.ceil(chipMetrics.advanceWidth("R 99%")),
              cpuRow.naturalWidth,
              ramRow.naturalWidth
            )
            spacing: 0
            scale: button.pressScale

            readonly property int rowHeight: chipFontSize + Style.space(1)

            component StatRow: Item {
              id: rowItem
              required property string tag
              required property string value
              required property bool high

              readonly property real naturalWidth: tagLabel.implicitWidth + Style.space(3) + valueLabel.implicitWidth
              readonly property color valueColor: rowItem.high ? button.activeColor : button.foreground

              width: parent.width
              height: stackedChip.rowHeight

              Text {
                id: tagLabel
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: rowItem.tag
                color: rowItem.high ? button.activeColor : Commons.Color.accent
                opacity: rowItem.high ? 1.0 : 0.85
                font.family: button.fontFamily
                font.pixelSize: chipFontSize
                font.weight: Font.Medium
                renderType: Text.NativeRendering
              }

              Text {
                id: valueLabel
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: rowItem.value
                color: rowItem.valueColor
                opacity: rowItem.high ? 1.0 : 0.95
                font.family: button.fontFamily
                font.pixelSize: chipFontSize
                font.weight: Font.Medium
                renderType: Text.NativeRendering
              }
            }

            StatRow { tag: "C"; value: root.cpuTextValue; high: root.cpuHigh }
            StatRow { tag: "R"; value: root.ramTextValue; high: root.ramHigh }
          }

          Text {
            visible: root.vertical
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: root.barMode === "Both"
              ? (root.cpuTextValue + "\n" + root.ramTextValue)
              : ("R\n" + root.ramTextValue)
            horizontalAlignment: Text.AlignHCenter
            color: (root.ramHigh || (root.barMode === "Both" && root.cpuHigh)) ? button.activeColor : button.foreground
            font.family: button.fontFamily
            font.pixelSize: chipFontSize
            font.weight: Font.Medium
            renderType: Text.NativeRendering
            scale: button.pressScale
          }
        }
      }
    }
  }

  Loader {
    id: hoverLoader
    active: root.hoverMounted
    source: Qt.resolvedUrl("HoverPopup.qml")
    onLoaded: {
      if (item) {
        item.owner = root
        item.anchorButton = button
      }
    }
  }
}
