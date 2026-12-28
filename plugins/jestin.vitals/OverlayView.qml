import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: view
  property var panel: null

  function focusInput() {
    keyCatcher.forceActiveFocus()
  }

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  component ProgressMetric: ColumnLayout {
    property string titleText: ""
    property string valueText: ""
    property string detailText: ""
    property real ratio: 0
    property color fillColor: Commons.Color.accent

    Layout.fillWidth: true
    spacing: Style.space(4)

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)

      Text {
        textFormat: Text.PlainText
        text: titleText
        color: Commons.Color.popups.text
        opacity: 0.78
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.weight: Font.Medium
      }

      Text {
        visible: detailText !== ""
        textFormat: Text.PlainText
        text: detailText
        color: Commons.Color.popups.text
        opacity: 0.52
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        Layout.fillWidth: true
        elide: Text.ElideRight
      }

      Item { visible: detailText === ""; Layout.fillWidth: true }

      Text {
        textFormat: Text.PlainText
        text: valueText
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.weight: Font.DemiBold
      }
    }

    Rectangle {
      Layout.fillWidth: true
      height: Style.space(5)
      radius: height / 2
      color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.10)

      Rectangle {
        width: Math.max(height, Math.round(parent.width * Math.max(0, Math.min(1, ratio))))
        height: parent.height
        radius: parent.radius
        color: fillColor
        Behavior on width { NumberAnimation { duration: Style.duration(160); easing.type: Easing.OutCubic } }
      }
    }
  }

  component SmallIconButton: Rectangle {
    property string glyph: ""
    property color tint: Commons.Color.popups.text
    property bool disabled: false
    signal triggered()

    implicitWidth: Style.space(24)
    implicitHeight: Style.space(24)
    radius: Style.space(6)
    color: Qt.rgba(tint.r, tint.g, tint.b, iconHover.hovered && !disabled ? 0.18 : 0.08)
    opacity: disabled ? 0.45 : 1.0

    Text {
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: glyph
      color: tint
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }

    HoverHandler { id: iconHover }
    TapHandler { enabled: !disabled; onTapped: triggered() }
  }

  component StatPill: Rectangle {
    property string k: ""
    property string v: ""
    property color vc: Commons.Color.popups.text

    Layout.fillWidth: true
    implicitHeight: statCol.implicitHeight + Style.space(10)
    radius: Style.space(7)
    color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.05)

    ColumnLayout {
      id: statCol
      anchors.fill: parent
      anchors.margins: Style.space(6)
      spacing: Style.space(2)

      Text {
        textFormat: Text.PlainText
        text: k
        color: Commons.Color.popups.text
        opacity: 0.55
        font.family: Style.font.family
        font.pixelSize: Style.font.caption - 1
      }

      Text {
        Layout.fillWidth: true
        elide: Text.ElideRight
        textFormat: Text.PlainText
        text: v
        color: vc
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        font.weight: Font.DemiBold
      }
    }
  }

  OverlayWindow {
    id: overlayWindow
    shown: view.panel ? view.panel.opened : false
    WlrLayershell.namespace: "omarchy-vitals"

    Rectangle {
      anchors.fill: parent
      color: Qt.rgba(0, 0, 0, 0.35)

      MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        onClicked: if (view.panel) view.panel.dismiss()
      }
    }

    Item {
      id: viewport
      anchors.fill: parent

      BorderSurface {
        id: card
        anchors.centerIn: parent

        readonly property real maxBodyHeight: Math.min(Style.space(620), Math.max(Style.space(260), viewport.height - Style.space(64)))
        readonly property real innerWidth: Math.min(Style.space(420), Math.max(Style.space(280), viewport.width - Style.space(48)))
        readonly property real innerHeight: Math.min(maxBodyHeight, bodyColumn.implicitHeight)

        width: innerWidth + contentLeftInset + contentRightInset
        height: innerHeight + contentTopInset + contentBottomInset
        color: Commons.Color.popups.background
        borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))
        padding: Style.spacing.popupPadding
        radius: Style.cornerRadius
        clip: true

        MouseArea {
          anchors.fill: parent
          acceptedButtons: Qt.AllButtons
        }

        PanelKeyCatcher {
          id: keyCatcher
          anchors.fill: parent
          anchors.topMargin: card.contentTopInset
          anchors.rightMargin: card.contentRightInset
          anchors.bottomMargin: card.contentBottomInset
          anchors.leftMargin: card.contentLeftInset
          onCloseRequested: if (view.panel) view.panel.dismiss()
          onTextKey: function(t) {
            if (!view.panel) return
            if (t === "r" || t === "R") { view.panel.sampleFast(); view.panel.scanDevNow() }
            else if (t === "1") view.panel.runCoolingAction("quiet")
            else if (t === "2") view.panel.runCoolingAction("balanced")
            else if (t === "3") view.panel.runCoolingAction("dynamic")
            else if (t === "4") view.panel.runCoolingAction("boost")
          }

          Flickable {
            anchors.fill: parent
            contentWidth: width
            contentHeight: bodyColumn.implicitHeight
            clip: true

            ColumnLayout {
              id: bodyColumn
              width: parent.width
              spacing: Style.space(12)

              // ---- SYSTEM SECTION ----
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(8)

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("section.system")
                  color: Commons.Color.popups.text
                  opacity: 0.60
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  font.letterSpacing: 1.0
                  Layout.fillWidth: true
                }

                Text {
                  visible: view.panel && view.panel.uptimeText !== ""
                  textFormat: Text.PlainText
                  text: view.panel ? view.panel.uptimeText : ""
                  color: Commons.Color.popups.text
                  opacity: 0.55
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                }

                Rectangle {
                  implicitWidth: btopLbl.implicitWidth + Style.space(12)
                  implicitHeight: Style.space(22)
                  radius: Style.space(6)
                  color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, btopHover.hovered ? 0.14 : 0.08)

                  Text {
                    id: btopLbl
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: strings.t("system.btop")
                    color: Commons.Color.popups.text
                    opacity: 0.85
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                  }

                  HoverHandler { id: btopHover }
                  TapHandler { onTapped: if (view.panel) view.panel.launchBtop() }
                }
              }

              ProgressMetric {
                titleText: strings.t("system.cpu")
                detailText: (view.panel && view.panel.loadAvgText !== "") ? strings.t("system.load").arg(view.panel.loadAvgText) : ""
                valueText: Commons.I18n.formatNumber(view.panel ? view.panel.cpuPercent : 0) + "%"
                ratio: (view.panel ? view.panel.cpuPercent : 0) / 100
                fillColor: (view.panel && view.panel.cpuPercent >= 80) ? Commons.Color.urgent : Commons.Color.accent
              }

              ProgressMetric {
                titleText: strings.t("system.ram")
                detailText: view.panel && view.panel.totalGb > 0
                  ? (Commons.I18n.formatNumber(view.panel.usedGb, 1) + "/" + Commons.I18n.formatNumber(view.panel.totalGb, 1) + " GiB · " + strings.t("system.free").arg(Commons.I18n.formatNumber(view.panel.freeGb, 1)))
                  : ""
                valueText: Commons.I18n.formatNumber(view.panel ? view.panel.ramPercent : 0) + "%"
                ratio: (view.panel ? view.panel.ramPercent : 0) / 100
                fillColor: view.panel ? (view.panel.ramHigh ? Commons.Color.urgent : (view.panel.ramWarn ? Commons.Color.warning : Commons.Color.accent)) : Commons.Color.accent
              }

              ProgressMetric {
                visible: view.panel && view.panel.swapTotalGb > 0 && view.panel.swapUsedGb > 0.05
                titleText: strings.t("system.swap")
                detailText: view.panel ? (Commons.I18n.formatNumber(view.panel.swapUsedGb, 1) + "/" + Commons.I18n.formatNumber(view.panel.swapTotalGb, 1) + " GiB") : ""
                valueText: Commons.I18n.formatNumber(view.panel ? view.panel.swapPercent : 0) + "%"
                ratio: (view.panel ? view.panel.swapPercent : 0) / 100
                fillColor: (view.panel && view.panel.swapPercent >= 80) ? Commons.Color.urgent : Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.50)
              }

              Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.10)
              }

              // ---- MSI COOLING SECTION ----
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("section.cooling")
                  color: Commons.Color.popups.text
                  opacity: 0.60
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  font.letterSpacing: 1.0
                  Layout.fillWidth: true
                }

                Rectangle {
                  visible: view.panel && view.panel.hasCooling && !view.panel.coolingStale
                  radius: Style.space(5)
                  color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.08)
                  implicitWidth: pwrTxt.implicitWidth + Style.space(10)
                  implicitHeight: pwrTxt.implicitHeight + Style.space(4)

                  Text {
                    id: pwrTxt
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: view.panel && view.panel.onAc
                      ? strings.t("power.ac")
                      : strings.t("power.battery").arg(Commons.I18n.formatNumber(view.panel ? view.panel.batteryPct : 0))
                    color: Commons.Color.popups.text
                    opacity: 0.78
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption - 1
                  }
                }

                Rectangle {
                  visible: view.panel && view.panel.hasCooling && !view.panel.coolingStale
                  radius: Style.space(5)
                  color: view.panel && view.panel.coolUrgent
                    ? Qt.rgba(Commons.Color.urgent.r, Commons.Color.urgent.g, Commons.Color.urgent.b, 0.18)
                    : (view.panel && view.panel.coolWarm
                      ? Qt.rgba(Commons.Color.warning.r, Commons.Color.warning.g, Commons.Color.warning.b, 0.18)
                      : Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.16))
                  implicitWidth: tierTxt.implicitWidth + Style.space(10)
                  implicitHeight: tierTxt.implicitHeight + Style.space(4)

                  Text {
                    id: tierTxt
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: view.panel ? strings.t("tier." + view.panel.coolingTier) : ""
                    color: view.panel && view.panel.coolUrgent ? Commons.Color.urgent : (view.panel && view.panel.coolWarm ? Commons.Color.warning : Commons.Color.accent)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption - 1
                    font.weight: Font.DemiBold
                  }
                }
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Repeater {
                  model: ["quiet", "balanced", "dynamic", "boost"]

                  delegate: Rectangle {
                    required property string modelData
                    readonly property bool selected: view.panel && view.panel.hasCooling && view.panel.coolingMode === modelData
                    readonly property bool pending: view.panel && view.panel.coolingSwitching && view.panel.pendingCoolingMode === modelData

                    Layout.fillWidth: true
                    implicitHeight: Style.space(28)
                    radius: Style.space(6)
                    color: selected
                      ? (modelData === "boost"
                        ? Qt.rgba(Commons.Color.urgent.r, Commons.Color.urgent.g, Commons.Color.urgent.b, 0.22)
                        : Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.20))
                      : Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, modeHover.hovered ? 0.12 : 0.06)
                    border.width: selected ? 1 : 0
                    border.color: modelData === "boost" ? Commons.Color.urgent : Commons.Color.accent

                    Text {
                      anchors.centerIn: parent
                      textFormat: Text.PlainText
                      text: strings.t("mode." + modelData)
                      color: selected ? (modelData === "boost" ? Commons.Color.urgent : Commons.Color.accent) : Commons.Color.popups.text
                      opacity: pending ? 0.50 : (selected ? 1.0 : 0.85)
                      font.family: Style.font.family
                      font.pixelSize: Style.font.caption
                      font.weight: selected ? Font.DemiBold : Font.Medium
                    }

                    HoverHandler { id: modeHover }
                    TapHandler { onTapped: if (view.panel) view.panel.runCoolingAction(modelData) }
                  }
                }
              }

              Text {
                visible: !view.panel || !view.panel.hasCooling
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: strings.t("cooling.offline")
                color: Commons.Color.warning
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
              }

              GridLayout {
                visible: view.panel && view.panel.hasCooling
                Layout.fillWidth: true
                columns: 3
                columnSpacing: Style.space(6)
                rowSpacing: Style.space(6)

                StatPill {
                  k: strings.t("cooling.cpu")
                  v: view.panel ? (Commons.I18n.formatNumber(Math.round(view.panel.cpuTemperature)) + "°C" + (view.panel.cpuFreqMhz > 0 ? " · " + Commons.I18n.formatNumber(view.panel.cpuFreqMhz) : "")) : ""
                  vc: view.panel && view.panel.cpuTemperature >= 82 ? Commons.Color.urgent : (view.panel && view.panel.cpuTemperature >= 70 ? Commons.Color.warning : Commons.Color.popups.text)
                }

                StatPill {
                  k: strings.t("cooling.gpu")
                  v: view.panel && view.panel.hasGpuTemp ? (Commons.I18n.formatNumber(Math.round(view.panel.gpuTemperature)) + "°C") : strings.t("cooling.gpuSuspended")
                  vc: view.panel && view.panel.hasGpuTemp ? Commons.Color.popups.text : Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.55)
                }

                StatPill {
                  k: strings.t("cooling.soak")
                  v: view.panel ? (Commons.I18n.formatNumber(view.panel.soakTemperature, 1) + "°C" + (view.panel.chassisLimit ? " · " + strings.t("cooling.chassisCap") : "")) : ""
                  vc: view.panel && view.panel.chassisLimit ? Commons.Color.warning : Commons.Color.popups.text
                }

                StatPill {
                  k: strings.t("cooling.fan")
                  v: view.panel ? (Commons.I18n.formatNumber(Math.round(view.panel.rpm)) + " RPM" + (view.panel.ecFan >= 0 ? " · " + Commons.I18n.formatNumber(view.panel.ecFan) + "%" : "")) : ""
                }

                StatPill {
                  k: strings.t("cooling.power")
                  v: view.panel ? (Commons.I18n.formatNumber(view.panel.pkgPowerW, 1) + "W" + (view.panel.raplPl1 > 0 ? " / " + Commons.I18n.formatNumber(view.panel.raplPl1) + "W" : "")) : ""
                }

                StatPill {
                  k: "Stage"
                  v: view.panel ? (view.panel.coolingStage !== "" ? view.panel.coolingStage : view.panel.coolModeLabel) : ""
                }
              }

              Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.10)
              }

              // ---- DEV STACK SECTION ----
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("section.devstack")
                  color: Commons.Color.popups.text
                  opacity: 0.60
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  font.letterSpacing: 1.0
                  Layout.fillWidth: true
                }

                Text {
                  visible: view.panel && view.panel.scanningDev
                  textFormat: Text.PlainText
                  text: strings.t("dev.scanning")
                  color: Commons.Color.popups.text
                  opacity: 0.55
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption - 1
                }

                SmallIconButton {
                  glyph: "󰑐"
                  onTriggered: if (view.panel) { view.panel.sampleFast(); view.panel.scanDevNow() }
                }
              }

              Text {
                visible: view.panel && view.panel.containers.length === 0 && view.panel.ports.length === 0
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: view.panel && !view.panel.dockerAvailable ? (strings.t("dev.idle") + " · " + strings.t("dev.dockerOffline")) : strings.t("dev.idle")
                color: Commons.Color.popups.text
                opacity: 0.58
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
              }

              ColumnLayout {
                visible: view.panel && view.panel.containers.length > 0
                Layout.fillWidth: true
                spacing: Style.space(4)

                Repeater {
                  model: view.panel ? view.panel.containers : []

                  delegate: Rectangle {
                    required property var modelData
                    readonly property string cname: view.panel ? view.panel.sanitizeText(modelData.name, 64) : ""
                    readonly property string cstatus: view.panel ? view.panel.sanitizeText(modelData.status, 48) : ""
                    readonly property string cports: view.panel ? view.panel.sanitizeText(modelData.portsText, 48) : ""
                    readonly property bool running: modelData.running === true
                    readonly property int httpPort: Math.floor(Number(modelData.httpPort) || 0)
                    readonly property bool busy: view.panel && view.panel.busyContainer === cname

                    Layout.fillWidth: true
                    implicitHeight: cRow.implicitHeight + Style.space(8)
                    radius: Style.space(7)
                    color: Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.05)

                    RowLayout {
                      id: cRow
                      anchors.fill: parent
                      anchors.margins: Style.space(5)
                      spacing: Style.space(7)

                      Rectangle {
                        width: Style.space(6)
                        height: Style.space(6)
                        radius: width / 2
                        color: running ? Commons.Color.accent : Qt.rgba(Commons.Color.popups.text.r, Commons.Color.popups.text.g, Commons.Color.popups.text.b, 0.35)
                      }

                      ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0

                        Text {
                          Layout.fillWidth: true
                          elide: Text.ElideRight
                          textFormat: Text.PlainText
                          text: cname
                          color: Commons.Color.popups.text
                          font.family: Style.font.family
                          font.pixelSize: Style.font.caption
                          font.weight: Font.Medium
                        }

                        Text {
                          Layout.fillWidth: true
                          elide: Text.ElideRight
                          textFormat: Text.PlainText
                          text: cports !== "" ? (cstatus + " · " + cports) : cstatus
                          color: Commons.Color.popups.text
                          opacity: 0.58
                          font.family: Style.font.family
                          font.pixelSize: Style.font.caption - 1
                        }
                      }

                      SmallIconButton {
                        visible: running && httpPort > 0
                        glyph: "󰏌"
                        tint: Commons.Color.accent
                        disabled: busy
                        onTriggered: if (view.panel) view.panel.openPort(httpPort)
                      }

                      SmallIconButton {
                        visible: running
                        glyph: "󰜉"
                        disabled: busy
                        onTriggered: if (view.panel) view.panel.controlContainer("restart", cname)
                      }

                      SmallIconButton {
                        glyph: running ? "󰓛" : "󰐊"
                        tint: running ? Commons.Color.warning : Commons.Color.accent
                        disabled: busy
                        onTriggered: if (view.panel) view.panel.controlContainer(running ? "stop" : "start", cname)
                      }
                    }
                  }
                }
              }

              Flow {
                visible: view.panel && view.panel.ports.length > 0
                Layout.fillWidth: true
                spacing: Style.space(5)

                Repeater {
                  model: view.panel ? view.panel.ports : []

                  delegate: Rectangle {
                    required property var modelData
                    readonly property int pnum: Math.floor(Number(modelData.port) || 0)
                    readonly property string pname: view.panel ? view.panel.sanitizeText(modelData.process, 24) : ""
                    readonly property bool isWeb: modelData.web === true

                    implicitWidth: pRow.implicitWidth + Style.space(12)
                    implicitHeight: Style.space(24)
                    radius: Style.space(6)
                    color: Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, pHover.hovered && isWeb ? 0.20 : 0.10)

                    Row {
                      id: pRow
                      anchors.centerIn: parent
                      spacing: Style.space(5)

                      Text {
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.PlainText
                        text: ":" + String(pnum) + " " + pname
                        color: Commons.Color.accent
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                        font.weight: Font.Medium
                      }

                      Text {
                        visible: isWeb
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.PlainText
                        text: "󰏌"
                        color: Commons.Color.accent
                        font.family: Style.font.family
                        font.pixelSize: Style.font.caption
                      }
                    }

                    HoverHandler { id: pHover }
                    TapHandler { enabled: isWeb; onTapped: if (view.panel) view.panel.openPort(pnum) }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
