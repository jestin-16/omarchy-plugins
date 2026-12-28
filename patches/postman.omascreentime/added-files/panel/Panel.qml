import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "../overlay" as Time

// Standalone overlay host for Omascreentime when hidden from the bar.
// Summoned via: omarchy-shell shell toggle postman.omascreentime
Item {
  id: root

  readonly property string moduleName: "postman.omascreentime"

  property string omarchyPath: ""
  property var shell: null
  property var manifest: null

  property bool opened: false
  property var settings: ({})

  function shellConfigPath() {
    var xdg = Quickshell.env("XDG_CONFIG_HOME")
    var base = xdg ? xdg : ((Quickshell.env("HOME") || "/home") + "/.config")
    return base + "/omarchy/shell.json"
  }

  function setting(key, fallback) {
    if (root.settings && root.settings[key] !== undefined)
      return root.settings[key]
    var defaults = root.manifest && root.manifest.barWidget && root.manifest.barWidget.defaults
    if (defaults && defaults[key] !== undefined)
      return defaults[key]
    return fallback
  }

  function applyStatus(ev) {
    // Bar chip status is owned by BarWidget when mounted; standalone panel has no chip.
  }

  function setGoalMin(mins) {
    var next = Math.max(0, Number(mins) || 0)
    var entry = { id: root.moduleName }
    for (var key in root.settings) if (key !== "id") entry[key] = root.settings[key]
    entry.dailyGoalMin = next
    root.settings = entry
    if (root.shell && typeof root.shell.updateEntryInline === "function")
      root.shell.updateEntryInline(root.moduleName, entry)
    if (explorer && typeof explorer.applyGoalMin === "function")
      explorer.applyGoalMin(next)
  }

  function open(payloadJson) {
    shellConfigFile.reload()
    root.opened = true
    Qt.callLater(function() {
      if (root.opened) keyCatcher.forceActiveFocus()
    })
  }

  function close() {
    root.opened = false
  }

  function dismiss() {
    root.opened = false
    if (root.shell && typeof root.shell.hide === "function")
      root.shell.hide(root.moduleName)
  }

  function toggle() {
    if (root.opened) dismiss()
    else open("")
  }

  FileView {
    id: shellConfigFile
    path: root.shellConfigPath()
    watchChanges: root.opened
    printErrors: false
    onFileChanged: reload()
    onLoaded: {
      try {
        var parsed = JSON.parse(text() || "{}")
        var list = Array.isArray(parsed && parsed.plugins) ? parsed.plugins : []
        for (var i = 0; i < list.length; i++) {
          if (list[i] && String(list[i].id || "") === root.moduleName) {
            root.settings = list[i]
            return
          }
        }
        root.settings = ({})
      } catch (e) {
      }
    }
  }

  OverlayWindow {
    id: overlayWindow
    shown: root.opened
    WlrLayershell.namespace: "omarchy-screentime"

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
        readonly property real maxBodyHeight: Math.min(Style.space(560), Math.max(Style.space(220), viewport.height - Style.space(64)))
        readonly property real innerWidth: Math.min(Style.space(420), Math.max(Style.space(240), viewport.width - Style.space(48)))
        readonly property real innerHeight: Math.min(maxBodyHeight, Math.max(Style.space(200), explorer.contentHeight))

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
          blocked: explorer.pickerOpen
          onMoveRequested: function(dx, dy) {
            if (dy !== 0) explorer.scrollBy(-dy * Style.space(24))
          }
          onActivateRequested: explorer.setTab("goals")
          onCloseRequested: root.dismiss()
          onTextKey: function(t) {
            if (t === "1") explorer.setTab("today")
            else if (t === "2") explorer.setTab("week")
            else if (t === "3" || t === "p" || t === "P") explorer.setTab("goals")
            else if (t === "r" || t === "R") explorer.refreshView()
            else if (t === "g") explorer.scrollHome()
            else if (t === "G") explorer.scrollEnd()
            else if (t === "j") explorer.moveSelection(1)
            else if (t === "k") explorer.moveSelection(-1)
          }

          Time.Overlay {
            id: explorer
            anchors.fill: parent
            opened: root.opened
            panelOwner: root
            manifest: root.manifest
          }
        }
      }
    }
  }
}
