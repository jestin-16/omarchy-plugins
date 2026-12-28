import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Standalone Hotspot management panel for Omarchy shell.
// Summoned via: omarchy-shell shell toggle jestin.hotspot
Item {
  id: root

  readonly property string moduleName: "jestin.hotspot"
  readonly property string helperPath: Qt.resolvedUrl("bin/hotspot-ctl").toString().replace(/^file:\/\//, "")

  property string omarchyPath: ""
  property var shell: null
  property var manifest: null

  property bool opened: false
  property bool loading: false
  property bool busy: false
  property bool desiredActive: false
  property bool active: false
  property bool profileExists: false
  property string iface: ""
  property string savedSsid: ""
  property string savedBand: "bg"
  property string activeChannel: ""
  property string activeWidth: ""
  property string ip4: ""
  property string upstreamDev: ""
  property string upstreamName: ""
  property var clients: []

  property string selectedBand: "bg"
  property bool formDirty: false
  property bool passwordRevealed: false
  property string errorText: ""
  property string infoText: ""
  property bool copiedRecently: false
  property string pendingAction: ""

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function safeIface(value) {
    var name = String(value || "").trim()
    return /^[A-Za-z0-9][A-Za-z0-9_.:-]*$/.test(name) ? name : ""
  }

  function formatBytes(bytes) {
    var value = Number(bytes) || 0
    if (value < 1024) return Commons.I18n.formatNumber(value) + " B"
    if (value < 1024 * 1024) return Commons.I18n.formatNumber(value / 1024, 1) + " KB"
    if (value < 1024 * 1024 * 1024) return Commons.I18n.formatNumber(value / (1024 * 1024), 1) + " MB"
    return Commons.I18n.formatNumber(value / (1024 * 1024 * 1024), 2) + " GB"
  }

  function open(payloadJson) {
    root.errorText = ""
    root.infoText = ""
    root.formDirty = false
    root.passwordRevealed = false
    passwordField.text = ""
    root.opened = true
    refreshStatus()
    pollTimer.restart()
    Qt.callLater(function() {
      if (root.opened) keyCatcher.forceActiveFocus()
    })
  }

  function close() {
    root.opened = false
    pollTimer.stop()
    copiedTimer.stop()
    root.copiedRecently = false
    root.pendingAction = ""
    root.passwordRevealed = false
    passwordField.text = ""
    root.errorText = ""
    root.infoText = ""
    if (secretProc.running) secretProc.running = false
  }

  function dismiss() {
    root.opened = false
    if (root.shell && typeof root.shell.hide === "function")
      root.shell.hide(root.moduleName)
    else
      close()
  }

  function toggle() {
    if (root.opened) dismiss()
    else open("")
  }

  function refreshStatus() {
    if (statusProc.running) return
    root.loading = !root.iface
    statusProc.command = [root.helperPath, "status"]
    statusProc.running = true
  }

  function applyStatusPayload(raw) {
    var data = null
    try {
      data = JSON.parse(String(raw || "{}"))
    } catch (e) {
      return
    }
    if (!data || typeof data !== "object") return

    root.iface = safeIface(data.iface)
    root.active = !!data.active
    if (!root.busy) root.desiredActive = root.active
    root.profileExists = !!data.profileExists
    root.savedSsid = String(data.ssid || "")
    root.savedBand = String(data.band || "bg") === "a" ? "a" : "bg"
    root.activeChannel = String(data.channel || "")
    root.activeWidth = String(data.width || "")
    root.ip4 = String(data.ip4 || "")
    root.upstreamDev = String(data.upstreamDev || "")
    root.upstreamName = String(data.upstreamName || "")
    root.clients = Array.isArray(data.clients) ? data.clients : []

    if (!root.formDirty) {
      ssidField.text = root.savedSsid
      root.selectedBand = root.savedBand
    }
  }

  function toggleHotspot() {
    if (root.busy || !root.iface) return
    root.errorText = ""
    root.infoText = ""

    if (root.active) {
      root.desiredActive = false
      runHelperAction("down", [root.helperPath, "down"])
      return
    }

    if (root.profileExists && !root.formDirty) {
      root.desiredActive = true
      runHelperAction("up", [root.helperPath, "up"])
      return
    }

    applySettings(true)
  }

  function applySettings(startingFromToggle) {
    if (root.busy || !root.iface) return
    var ssid = String(ssidField.text || "").trim()
    var pwd = String(passwordField.text || "")

    if (ssid.length < 1 || ssid.length > 32) {
      root.errorText = strings.t("error.ssidRequired")
      if (startingFromToggle) root.desiredActive = root.active
      return
    }

    if (!root.profileExists || pwd.length > 0) {
      if (pwd.length < 8 || pwd.length > 63) {
        root.errorText = strings.t("error.passwordLength")
        if (startingFromToggle) root.desiredActive = root.active
        return
      }
    }

    root.errorText = ""
    root.infoText = ""
    root.desiredActive = true
    runHelperAction("apply", [root.helperPath, "apply", ssid, pwd, root.selectedBand])
  }

  function runHelperAction(kind, cmd) {
    if (actionProc.running) return
    root.busy = true
    root.pendingAction = kind
    actionProc.command = cmd
    actionProc.running = true
  }

  function toggleRevealPassword() {
    if (root.passwordRevealed) {
      root.passwordRevealed = false
      return
    }
    if (passwordField.text.length > 0 || !root.profileExists) {
      root.passwordRevealed = true
      return
    }
    if (secretProc.running) return
    secretProc.purpose = "reveal"
    secretProc.command = [root.helperPath, "secret"]
    secretProc.running = true
  }

  function copyPassword() {
    var pwd = String(passwordField.text || "")
    if (pwd.length > 0) {
      copyToClipboard(pwd)
      return
    }
    if (!root.profileExists || secretProc.running) return
    secretProc.purpose = "copy"
    secretProc.command = [root.helperPath, "secret"]
    secretProc.running = true
  }

  function copyToClipboard(secret) {
    if (!secret) return
    Quickshell.execDetached(["wl-copy", "--", secret])
    root.copiedRecently = true
    copiedTimer.restart()
  }

  function openQrOverlay() {
    var validIface = safeIface(root.iface)
    if (!root.active || !validIface) return
    var payload = JSON.stringify({ iface: validIface, ssid: root.savedSsid })
    root.dismiss()
    Quickshell.execDetached(["omarchy-shell", "shell", "summon", "omarchy.wifiqr", payload])
  }

  Timer {
    id: pollTimer
    interval: 3000
    repeat: true
    running: false
    onTriggered: if (root.opened && !root.busy) root.refreshStatus()
  }

  Timer {
    id: copiedTimer
    interval: 1600
    repeat: false
    onTriggered: root.copiedRecently = false
  }

  Process {
    id: statusProc
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        if (root.opened) root.applyStatusPayload(text)
      }
    }
    onExited: root.loading = false
  }

  Process {
    id: actionProc
    property string stderrBuf: ""
    stderr: StdioCollector {
      waitForEnd: true
      onStreamFinished: actionProc.stderrBuf = String(text || "").trim()
    }
    onExited: function(exitCode) {
      var action = root.pendingAction
      root.busy = false
      root.pendingAction = ""
      if (exitCode !== 0) {
        root.errorText = actionProc.stderrBuf || "Action failed"
        root.desiredActive = root.active
      } else {
        root.errorText = ""
        if (action === "apply") {
          root.formDirty = false
          if (!root.passwordRevealed) passwordField.text = ""
        }
      }
      actionProc.stderrBuf = ""
      root.refreshStatus()
    }
  }

  Process {
    id: secretProc
    property string purpose: "reveal"
    property string secretBuf: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: secretProc.secretBuf = String(text || "").replace(/\r?\n$/, "")
    }
    onExited: function(exitCode) {
      if (!root.opened) {
        secretProc.secretBuf = ""
        return
      }
      if (exitCode === 0 && secretProc.secretBuf !== "") {
        if (secretProc.purpose === "reveal") {
          passwordField.text = secretProc.secretBuf
          root.passwordRevealed = true
        } else if (secretProc.purpose === "copy") {
          root.copyToClipboard(secretProc.secretBuf)
        }
      }
      secretProc.secretBuf = ""
    }
  }

  OverlayWindow {
    id: overlayWindow
    shown: root.opened
    WlrLayershell.namespace: "omarchy-hotspot"

    Rectangle {
      anchors.fill: parent
      color: Qt.rgba(0, 0, 0, 0.35)

      MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        onClicked: root.dismiss()
      }
    }

    Item {
      id: viewport
      anchors.fill: parent

      BorderSurface {
        id: card
        anchors.centerIn: parent

        readonly property real maxBodyHeight: Math.min(Style.space(580), Math.max(Style.space(260), viewport.height - Style.space(64)))
        readonly property real innerWidth: Math.min(Style.space(420), Math.max(Style.space(260), viewport.width - Style.space(48)))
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
          blocked: ssidField.activeFocus || passwordField.activeFocus
          onCloseRequested: root.dismiss()
          onActivateRequested: root.applySettings(false)
          onTextKey: function(t) {
            if (t === "r" || t === "R") root.refreshStatus()
          }

          Flickable {
            anchors.fill: parent
            contentWidth: width
            contentHeight: bodyColumn.implicitHeight
            clip: true

            ColumnLayout {
              id: bodyColumn
              width: parent.width
              spacing: Style.spacing.panelGap

              // ---------- Header ----------
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.spacing.md

                Text {
                  textFormat: Text.PlainText
                  text: "󰀃"
                  color: root.active ? Commons.Color.accent : Qt.darker(Commons.Color.popups.text, 1.4)
                  font.family: Style.font.family
                  font.pixelSize: Style.space(24)
                }

                ColumnLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(2)

                  Text {
                    textFormat: Text.PlainText
                    text: strings.t("title")
                    color: Commons.Color.popups.text
                    font.family: Style.font.family
                    font.pixelSize: Style.font.title
                    font.bold: true
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                  }

                  Text {
                    textFormat: Text.PlainText
                    text: {
                      if (!root.iface && !root.loading) return strings.t("status.unavailable")
                      if (root.busy && root.pendingAction === "down") return strings.t("status.stopping")
                      if (root.busy) return strings.t("status.starting")
                      if (root.active) {
                        var gateway = root.ip4 ? root.ip4.split("/")[0] : ""
                        var radio = root.activeChannel ? ("Ch " + root.activeChannel + (root.activeWidth ? " (" + root.activeWidth + ")" : "")) : ""
                        var parts = [strings.t("status.active")]
                        if (gateway) parts.push(gateway)
                        if (radio) parts.push(radio)
                        return parts.join(" · ")
                      }
                      return strings.t("status.off")
                    }
                    color: root.active ? Commons.Color.accent : Qt.darker(Commons.Color.popups.text, 1.4)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                  }
                }

                ToggleSwitch {
                  checked: root.desiredActive
                  busy: root.busy
                  enabled: root.iface !== ""
                  foreground: Commons.Color.popups.text
                  onToggled: root.toggleHotspot()
                }
              }

              // Upstream + adapter pill line
              Text {
                textFormat: Text.PlainText
                visible: root.iface !== ""
                text: {
                  var prefix = root.iface + " · "
                  if (root.upstreamName) return prefix + strings.t("meta.sharing").arg(root.upstreamName).arg(root.upstreamDev)
                  return prefix + strings.t("meta.noUpstream")
                }
                color: Qt.darker(Commons.Color.popups.text, 1.45)
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
                elide: Text.ElideRight
                Layout.fillWidth: true
              }

              PanelSeparator {
                Layout.fillWidth: true
                foreground: Commons.Color.popups.text
              }

              // ---------- Settings ----------
              PanelSectionHeader {
                text: strings.t("section.settings")
                foreground: Commons.Color.popups.text
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: Style.spacing.sm

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("field.ssid")
                  color: Qt.darker(Commons.Color.popups.text, 1.3)
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                }

                TextField {
                  id: ssidField
                  Layout.fillWidth: true
                  foreground: Commons.Color.popups.text
                  placeholderText: "Hotspot"
                  onTextEdited: root.formDirty = true
                  onAccepted: root.applySettings(false)
                }

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("field.password")
                  color: Qt.darker(Commons.Color.popups.text, 1.3)
                  font.family: Style.font.family
                  font.pixelSize: Style.font.caption
                  Layout.topMargin: Style.space(2)
                }

                Item {
                  Layout.fillWidth: true
                  implicitHeight: passwordField.implicitHeight

                  TextField {
                    id: passwordField
                    anchors.fill: parent
                    foreground: Commons.Color.popups.text
                    password: true
                    revealed: root.passwordRevealed
                    trailingPadding: eyeButton.width + Style.spacing.sm
                    placeholderText: root.profileExists ? "•••••••• (unchanged)" : "Minimum 8 characters"
                    onTextEdited: root.formDirty = true
                    onAccepted: root.applySettings(false)
                  }

                  PanelActionButton {
                    id: eyeButton
                    anchors.right: parent.right
                    anchors.rightMargin: Style.spacing.xs
                    anchors.verticalCenter: parent.verticalCenter
                    foreground: Commons.Color.popups.text
                    iconText: root.passwordRevealed ? "󰈉" : "󰈈"
                    tooltipText: root.passwordRevealed ? strings.t("action.hidePassword") : strings.t("action.showPassword")
                    onClicked: root.toggleRevealPassword()
                  }
                }

                RowLayout {
                  Layout.fillWidth: true
                  Layout.topMargin: Style.space(4)
                  spacing: Style.spacing.sm

                  Text {
                    textFormat: Text.PlainText
                    text: strings.t("field.band")
                    color: Qt.darker(Commons.Color.popups.text, 1.3)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                    Layout.fillWidth: true
                  }

                  Button {
                    text: strings.t("band.24")
                    bordered: true
                    selected: root.selectedBand === "bg"
                    foreground: Commons.Color.popups.text
                    verticalPadding: Style.spacing.xs
                    horizontalPadding: Style.spacing.md
                    onClicked: {
                      root.selectedBand = "bg"
                      root.formDirty = true
                    }
                  }

                  Button {
                    text: strings.t("band.5")
                    bordered: true
                    selected: root.selectedBand === "a"
                    foreground: Commons.Color.popups.text
                    verticalPadding: Style.spacing.xs
                    horizontalPadding: Style.spacing.md
                    onClicked: {
                      root.selectedBand = "a"
                      root.formDirty = true
                    }
                  }
                }
              }

              // Inline error / status
              Text {
                textFormat: Text.PlainText
                visible: root.errorText !== ""
                text: root.errorText
                color: Commons.Color.urgent
                font.family: Style.font.family
                font.pixelSize: Style.font.bodySmall
                wrapMode: Text.Wrap
                Layout.fillWidth: true
              }

              // ---------- Actions ----------
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.spacing.sm

                Button {
                  Layout.fillWidth: true
                  text: root.active ? strings.t("action.applyActive") : strings.t("action.apply")
                  iconText: "󰄬"
                  bordered: true
                  active: true
                  enabled: !root.busy && root.iface !== ""
                  foreground: Commons.Color.popups.text
                  onClicked: root.applySettings(false)
                }

                Button {
                  text: root.copiedRecently ? strings.t("action.copied") : strings.t("action.copyPassword")
                  iconText: root.copiedRecently ? "󰄬" : "󰆏"
                  bordered: true
                  enabled: root.profileExists || passwordField.text.length > 0
                  foreground: Commons.Color.popups.text
                  onClicked: root.copyPassword()
                }

                Button {
                  text: strings.t("action.qr")
                  iconText: "󰐲"
                  bordered: true
                  enabled: root.active && root.iface !== ""
                  foreground: Commons.Color.popups.text
                  onClicked: root.openQrOverlay()
                }
              }

              PanelSeparator {
                visible: root.active
                Layout.fillWidth: true
                foreground: Commons.Color.popups.text
              }

              // ---------- Connected devices ----------
              ColumnLayout {
                visible: root.active
                Layout.fillWidth: true
                spacing: Style.spacing.xs

                RowLayout {
                  Layout.fillWidth: true

                  PanelSectionHeader {
                    text: strings.t("section.clients")
                    foreground: Commons.Color.popups.text
                    Layout.fillWidth: true
                  }

                  Text {
                    textFormat: Text.PlainText
                    text: strings.tn("clients.count", root.clients.length).arg(Commons.I18n.formatNumber(root.clients.length))
                    color: Qt.darker(Commons.Color.popups.text, 1.45)
                    font.family: Style.font.family
                    font.pixelSize: Style.font.caption
                  }
                }

                Text {
                  textFormat: Text.PlainText
                  visible: root.clients.length === 0
                  text: strings.t("clients.empty")
                  color: Qt.darker(Commons.Color.popups.text, 1.5)
                  font.family: Style.font.family
                  font.pixelSize: Style.font.bodySmall
                  Layout.topMargin: Style.space(2)
                }

                Repeater {
                  model: root.clients

                  RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Style.spacing.sm

                    Text {
                      textFormat: Text.PlainText
                      text: modelData.ip ? String(modelData.ip) : String(modelData.mac || "")
                      color: Commons.Color.popups.text
                      font.family: Style.font.family
                      font.pixelSize: Style.font.bodySmall
                      elide: Text.ElideRight
                      Layout.fillWidth: true
                    }

                    Text {
                      textFormat: Text.PlainText
                      visible: !!modelData.ip
                      text: String(modelData.mac || "")
                      color: Qt.darker(Commons.Color.popups.text, 1.5)
                      font.family: Style.font.family
                      font.pixelSize: Style.font.caption
                    }

                    Text {
                      textFormat: Text.PlainText
                      text: "↓" + root.formatBytes(modelData.txBytes) + " ↑" + root.formatBytes(modelData.rxBytes)
                      color: Qt.darker(Commons.Color.popups.text, 1.4)
                      font.family: Style.font.family
                      font.pixelSize: Style.font.caption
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
}
