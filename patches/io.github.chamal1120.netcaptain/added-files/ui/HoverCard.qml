import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "../Model.js" as Model

// Passive hover card showing live download/upload speeds, today/month totals,
// and active data limits without stealing focus or disrupting bar popouts.
PopupWindow {
  id: hoverRoot

  required property var panel
  required property Item anchorItem
  required property QtObject bar

  property bool open: false
  property int margin: Style.gapsOut
  property int padding: Style.space(12)

  readonly property color textColor: Commons.Color.popups.text
  readonly property color borderColor: Commons.Color.popups.border
  readonly property var borderSpec: Border.localOrSurfaceSpec("popups", "border", borderColor, Commons.Color.popups.border, Math.max(1, Style.space(2)))
  readonly property bool hasLimits: panel && panel.activeName !== "" && (panel.limit.daily > 0 || panel.limit.monthly > 0)

  visible: open || card.opacity > 0
  color: "transparent"
  mask: Region {}
  implicitWidth: Style.space(264)
  implicitHeight: Math.round(contentCol.implicitHeight + card.contentTopInset + card.contentBottomInset)

  anchor {
    id: popupAnchor
    window: anchorItem ? anchorItem.QsWindow.window : null
    adjustment: PopupAdjustment.Slide
    edges: Edges.Top | Edges.Left
    gravity: Edges.Bottom | Edges.Right
    rect.width: 1
    rect.height: 1

    onAnchoring: {
      if (!hoverRoot.anchorItem || !hoverRoot.bar) return

      var target = hoverRoot.anchorItem
      var popupWidth = hoverRoot.implicitWidth
      var popupHeight = hoverRoot.implicitHeight
      var localX = target.width / 2 - popupWidth / 2
      var localY = target.height + hoverRoot.margin

      if (hoverRoot.bar.position === "bottom") {
        localY = -popupHeight - hoverRoot.margin
      } else if (hoverRoot.bar.position === "left") {
        localX = target.width + hoverRoot.margin
        localY = target.height / 2 - popupHeight / 2
      } else if (hoverRoot.bar.position === "right") {
        localX = -popupWidth - hoverRoot.margin
        localY = target.height / 2 - popupHeight / 2
      }

      var window = target.QsWindow.window
      if (!window) return
      var point = window.contentItem.mapFromItem(target, localX, localY)

      if (hoverRoot.bar.position === "top" || hoverRoot.bar.position === "bottom") {
        point.x = Math.max(hoverRoot.margin, Math.min(point.x, window.width - popupWidth - hoverRoot.margin))
      } else {
        point.y = Math.max(hoverRoot.margin, Math.min(point.y, window.height - popupHeight - hoverRoot.margin))
      }

      popupAnchor.rect.x = Math.round(point.x)
      popupAnchor.rect.y = Math.round(point.y)
    }
  }

  BorderSurface {
    id: card
    anchors.fill: parent
    color: Commons.Color.popups.background
    borderSpec: hoverRoot.borderSpec
    padding: hoverRoot.padding
    radius: Style.cornerRadius

    property real shown: hoverRoot.open ? 1 : 0
    Behavior on shown {
      id: showing
      NumberAnimation {
        duration: Style.duration(showing.targetValue > 0 ? 180 : 120)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }
    opacity: shown
    scale: 0.96 + 0.04 * shown
    transformOrigin: !hoverRoot.bar || hoverRoot.bar.position === "top" ? Item.Top
      : hoverRoot.bar.position === "bottom" ? Item.Bottom
      : hoverRoot.bar.position === "left" ? Item.Left : Item.Right

    Item {
      anchors.fill: parent
      LayoutMirroring.enabled: Commons.I18n.rightToLeft
      LayoutMirroring.childrenInherit: true
      anchors.topMargin: card.contentTopInset
      anchors.rightMargin: card.contentRightInset
      anchors.bottomMargin: card.contentBottomInset
      anchors.leftMargin: card.contentLeftInset

      Column {
        id: contentCol
        width: parent.width
        spacing: Style.space(10)

        component Label: PlainText {
          owner: hoverRoot.panel
          color: hoverRoot.textColor
        }

        // Connection header
        Item {
          width: parent.width
          implicitHeight: Math.max(connIcon.implicitHeight, connName.implicitHeight)

          Label {
            id: connIcon
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: hoverRoot.panel.active ? Model.kindIcon(hoverRoot.panel.active.kind) : Model.BAR_ICON
            color: hoverRoot.panel.activeIface !== "" ? hoverRoot.panel.downloadColor : hoverRoot.textColor
            opacity: hoverRoot.panel.activeIface !== "" ? 1.0 : 0.6
            font.pixelSize: Style.font.title
          }

          Label {
            id: connName
            anchors.left: connIcon.right
            anchors.leftMargin: Style.space(8)
            anchors.right: ifaceBadge.visible ? ifaceBadge.left : parent.right
            anchors.rightMargin: ifaceBadge.visible ? Style.space(6) : 0
            anchors.verticalCenter: parent.verticalCenter
            text: hoverRoot.panel.activeName !== ""
              ? hoverRoot.panel.activeName
              : hoverRoot.panel.strings.t("hero.disconnected")
            font.pixelSize: Style.font.body
            font.bold: true
            elide: Text.ElideRight
          }

          Label {
            id: ifaceBadge
            visible: hoverRoot.panel.activeIface !== ""
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: hoverRoot.panel.activeIface
            opacity: 0.55
            font.pixelSize: Style.font.caption
          }
        }

        // Live download & upload speeds
        Row {
          visible: hoverRoot.panel.activeIface !== ""
          width: parent.width
          spacing: Style.space(12)

          Column {
            width: (parent.width - parent.spacing) / 2
            spacing: Style.space(2)

            Row {
              spacing: Style.space(4)
              Label {
                text: "↓"
                color: hoverRoot.panel.downloadColor
                font.pixelSize: Style.font.caption
                font.bold: true
              }
              Label {
                text: hoverRoot.panel.strings.t("hover.download").toUpperCase()
                opacity: 0.6
                font.pixelSize: Style.font.caption
                font.bold: true
                font.letterSpacing: 1.0
              }
            }

            Label {
              width: parent.width
              text: hoverRoot.panel.rate(hoverRoot.panel.currentRate.rx)
              font.pixelSize: Style.font.heading
              font.bold: true
              elide: Text.ElideRight
            }
          }

          Column {
            width: (parent.width - parent.spacing) / 2
            spacing: Style.space(2)

            Row {
              spacing: Style.space(4)
              Label {
                text: "↑"
                opacity: 0.7
                font.pixelSize: Style.font.caption
                font.bold: true
              }
              Label {
                text: hoverRoot.panel.strings.t("hover.upload").toUpperCase()
                opacity: 0.6
                font.pixelSize: Style.font.caption
                font.bold: true
                font.letterSpacing: 1.0
              }
            }

            Label {
              width: parent.width
              text: hoverRoot.panel.rate(hoverRoot.panel.currentRate.tx)
              font.pixelSize: Style.font.heading
              font.bold: true
              elide: Text.ElideRight
            }
          }
        }

        // Divider
        Rectangle {
          width: parent.width
          height: 1
          color: Qt.rgba(hoverRoot.textColor.r, hoverRoot.textColor.g, hoverRoot.textColor.b, 0.12)
        }

        // Today & month totals
        Row {
          width: parent.width
          spacing: Style.space(12)

          Column {
            width: (parent.width - parent.spacing) / 2
            spacing: Style.space(3)

            Label {
              text: hoverRoot.panel.strings.t("hover.today").toUpperCase()
              opacity: 0.55
              font.pixelSize: Style.font.caption
              font.bold: true
              font.letterSpacing: 1.0
            }

            Row {
              spacing: Style.space(4)
              Label {
                text: "↓"
                color: hoverRoot.panel.downloadColor
                font.pixelSize: Style.font.bodySmall
                font.bold: true
              }
              Label {
                text: hoverRoot.panel.bytes(hoverRoot.panel.todayActive.rx)
                font.pixelSize: Style.font.bodySmall
                font.weight: Font.Medium
              }
            }

            Row {
              spacing: Style.space(4)
              Label {
                text: "↑"
                opacity: 0.55
                font.pixelSize: Style.font.bodySmall
              }
              Label {
                text: hoverRoot.panel.bytes(hoverRoot.panel.todayActive.tx)
                opacity: 0.8
                font.pixelSize: Style.font.bodySmall
              }
            }
          }

          Column {
            width: (parent.width - parent.spacing) / 2
            spacing: Style.space(3)

            Label {
              text: hoverRoot.panel.strings.t(hoverRoot.panel.onCycle ? "hover.cycle" : "hover.month").toUpperCase()
              opacity: 0.55
              font.pixelSize: Style.font.caption
              font.bold: true
              font.letterSpacing: 1.0
            }

            Row {
              spacing: Style.space(4)
              Label {
                text: "↓"
                color: hoverRoot.panel.downloadColor
                font.pixelSize: Style.font.bodySmall
                font.bold: true
              }
              Label {
                text: hoverRoot.panel.bytes(hoverRoot.panel.monthActive.rx)
                font.pixelSize: Style.font.bodySmall
                font.weight: Font.Medium
              }
            }

            Row {
              spacing: Style.space(4)
              Label {
                text: "↑"
                opacity: 0.55
                font.pixelSize: Style.font.bodySmall
              }
              Label {
                text: hoverRoot.panel.bytes(hoverRoot.panel.monthActive.tx)
                opacity: 0.8
                font.pixelSize: Style.font.bodySmall
              }
            }
          }
        }

        // Optional daily / monthly data limits
        Rectangle {
          visible: hoverRoot.hasLimits
          width: parent.width
          height: 1
          color: Qt.rgba(hoverRoot.textColor.r, hoverRoot.textColor.g, hoverRoot.textColor.b, 0.12)
        }

        Column {
          visible: hoverRoot.hasLimits
          width: parent.width
          spacing: Style.space(8)

          LimitRow {
            visible: hoverRoot.panel.limit.daily > 0
            panel: hoverRoot.panel
            label: hoverRoot.panel.strings.t("limits.today")
            used: hoverRoot.panel.limitToday.rx + hoverRoot.panel.limitToday.tx
            limitBytes: hoverRoot.panel.limit.daily
          }

          LimitRow {
            visible: hoverRoot.panel.limit.monthly > 0
            panel: hoverRoot.panel
            label: hoverRoot.panel.strings.t("limits.month")
            used: hoverRoot.panel.limitMonthUsed
            limitBytes: hoverRoot.panel.limit.monthly
          }
        }
      }
    }
  }
}
