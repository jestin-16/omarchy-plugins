import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui

PopupWindow {
  id: hoverPopup

  property var owner: null
  property var anchorButton: null
  property bool ready: false

  readonly property color textColor: Commons.Color.popups.text
  readonly property color borderColor: Commons.Color.popups.border
  readonly property var borderSpec: Border.localOrSurfaceSpec("popups", "border", borderColor, Commons.Color.popups.border, Math.max(1, Style.space(2)))
  readonly property int margin: Style.gapsOut
  readonly property bool isOpen: ready && owner ? owner.hoverOpen : false

  Component.onCompleted: Qt.callLater(function() { ready = true })

  visible: isOpen || hoverCard.opacity > 0
  color: "transparent"
  mask: Region {}
  implicitWidth: Style.space(244)
  implicitHeight: Math.round(hoverCol.implicitHeight + hoverCard.contentTopInset + hoverCard.contentBottomInset)

  anchor {
    id: hoverAnchor
    window: anchorButton ? anchorButton.QsWindow.window : null
    adjustment: PopupAdjustment.Slide
    edges: Edges.Top | Edges.Left
    gravity: Edges.Bottom | Edges.Right
    rect.width: 1
    rect.height: 1

    onAnchoring: {
      if (!owner || !owner.bar || !anchorButton) return
      var popupWidth = hoverPopup.implicitWidth
      var popupHeight = hoverPopup.implicitHeight
      var localX = anchorButton.width / 2 - popupWidth / 2
      var localY = anchorButton.height + hoverPopup.margin

      if (owner.bar.position === "bottom") {
        localY = -popupHeight - hoverPopup.margin
      } else if (owner.bar.position === "left") {
        localX = anchorButton.width + hoverPopup.margin
        localY = anchorButton.height / 2 - popupHeight / 2
      } else if (owner.bar.position === "right") {
        localX = -popupWidth - hoverPopup.margin
        localY = anchorButton.height / 2 - popupHeight / 2
      }

      var win = anchorButton.QsWindow.window
      if (!win) return
      var point = win.contentItem.mapFromItem(anchorButton, localX, localY)

      if (owner.bar.position === "top" || owner.bar.position === "bottom") {
        point.x = Math.max(hoverPopup.margin, Math.min(point.x, win.width - popupWidth - hoverPopup.margin))
      } else {
        point.y = Math.max(hoverPopup.margin, Math.min(point.y, win.height - popupHeight - hoverPopup.margin))
      }

      hoverAnchor.rect.x = Math.round(point.x)
      hoverAnchor.rect.y = Math.round(point.y)
    }
  }

  BorderSurface {
    id: hoverCard
    anchors.fill: parent
    color: Commons.Color.popups.background
    borderSpec: hoverPopup.borderSpec
    padding: Style.space(12)
    radius: Style.cornerRadius

    property real shown: hoverPopup.isOpen ? 1 : 0
    Behavior on shown {
      id: hoverShowing
      NumberAnimation {
        duration: Style.duration(hoverShowing.targetValue > 0 ? 180 : 120)
        easing.type: Easing.Bezier
        easing.bezierCurve: Style.easeOut
      }
    }
    opacity: shown
    scale: 0.96 + 0.04 * shown
    transformOrigin: !owner || !owner.bar || owner.bar.position === "top" ? Item.Top
      : owner.bar.position === "bottom" ? Item.Bottom
      : owner.bar.position === "left" ? Item.Left : Item.Right

    Item {
      anchors.fill: parent
      LayoutMirroring.enabled: Commons.I18n.rightToLeft
      LayoutMirroring.childrenInherit: true
      anchors.topMargin: hoverCard.contentTopInset
      anchors.rightMargin: hoverCard.contentRightInset
      anchors.bottomMargin: hoverCard.contentBottomInset
      anchors.leftMargin: hoverCard.contentLeftInset

      Column {
        id: hoverCol
        width: parent.width
        spacing: Style.space(10)

        component HoverText: Text {
          textFormat: Text.PlainText
          color: hoverPopup.textColor
          font.family: anchorButton ? anchorButton.fontFamily : Style.font.family
        }

        component MetricBlock: Column {
          id: block
          required property string title
          required property string percentText
          required property real ratio
          required property bool high
          required property color accentColor
          property string leftDetail: ""
          property string rightDetail: ""
          property int barHeight: Style.space(5)

          width: parent.width
          spacing: Style.space(5)

          Item {
            width: parent.width
            implicitHeight: Math.max(titleRow.implicitHeight, pctLabel.implicitHeight)

            Row {
              id: titleRow
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(6)

              Rectangle {
                width: Style.space(7)
                height: width
                radius: width / 2
                anchors.verticalCenter: parent.verticalCenter
                color: block.high ? Commons.Color.urgent : block.accentColor
              }

              HoverText {
                text: block.title
                font.pixelSize: Style.font.bodySmall
                font.weight: Font.Medium
              }
            }

            HoverText {
              id: pctLabel
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              text: block.percentText
              color: block.high ? Commons.Color.urgent : hoverPopup.textColor
              font.pixelSize: Style.font.body
              font.bold: true
            }
          }

          Rectangle {
            width: parent.width
            height: block.barHeight
            radius: height / 2
            color: Qt.rgba(hoverPopup.textColor.r, hoverPopup.textColor.g, hoverPopup.textColor.b, 0.12)

            Rectangle {
              height: parent.height
              radius: parent.radius
              color: block.high ? Commons.Color.urgent : block.accentColor
              width: block.ratio > 0 ? Math.max(parent.height, parent.width * Math.min(1, block.ratio)) : 0
              Behavior on width {
                NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic }
              }
            }
          }

          Item {
            visible: block.leftDetail !== "" || block.rightDetail !== ""
            width: parent.width
            implicitHeight: Math.max(leftDet.implicitHeight, rightDet.implicitHeight)

            HoverText {
              id: leftDet
              anchors.left: parent.left
              text: block.leftDetail
              opacity: 0.65
              font.pixelSize: Style.font.caption
            }

            HoverText {
              id: rightDet
              anchors.right: parent.right
              text: block.rightDetail
              opacity: 0.55
              font.pixelSize: Style.font.caption
            }
          }
        }

        Item {
          width: parent.width
          implicitHeight: Math.max(headerTitle.implicitHeight, uptimeLabel.implicitHeight)

          HoverText {
            id: headerTitle
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "SYSTEM"
            opacity: 0.55
            font.pixelSize: Style.font.caption
            font.bold: true
            font.letterSpacing: 1.1
          }

          HoverText {
            id: uptimeLabel
            visible: owner && owner.uptimeText !== ""
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: owner ? owner.uptimeText : ""
            opacity: 0.55
            font.pixelSize: Style.font.caption
          }
        }

        MetricBlock {
          title: "CPU"
          percentText: owner ? owner.cpuTextValue : "0%"
          ratio: owner ? (owner.cpuPercent / 100) : 0
          high: owner ? owner.cpuHigh : false
          accentColor: Commons.Color.accent
          leftDetail: owner && owner.loadAvgText !== "" ? "Load" : ""
          rightDetail: owner ? owner.loadAvgText : ""
        }

        MetricBlock {
          title: "RAM"
          percentText: owner ? owner.ramTextValue : "0%"
          ratio: owner ? (owner.ramPercent / 100) : 0
          high: owner ? owner.ramHigh : false
          accentColor: Commons.Color.accent
          leftDetail: owner && owner.totalGb > 0
            ? Commons.I18n.formatNumber(owner.usedGb, 1) + " / " + Commons.I18n.formatNumber(owner.totalGb, 1) + " GiB"
            : ""
          rightDetail: owner && owner.totalGb > 0
            ? Commons.I18n.formatNumber(owner.freeGb, 1) + " GiB free"
            : ""
        }

        Rectangle {
          visible: owner && owner.swapTotalGb > 0
          width: parent.width
          height: 1
          color: Qt.rgba(hoverPopup.textColor.r, hoverPopup.textColor.g, hoverPopup.textColor.b, 0.10)
        }

        MetricBlock {
          visible: owner && owner.swapTotalGb > 0
          title: "Swap"
          percentText: owner ? owner.swapTextValue : "0%"
          ratio: owner ? (owner.swapPercent / 100) : 0
          high: owner ? owner.swapHigh : false
          accentColor: Qt.rgba(hoverPopup.textColor.r, hoverPopup.textColor.g, hoverPopup.textColor.b, 0.55)
          barHeight: Style.space(4)
          leftDetail: owner
            ? Commons.I18n.formatNumber(owner.swapUsedGb, 1) + " / " + Commons.I18n.formatNumber(owner.swapTotalGb, 1) + " GiB"
            : ""
          rightDetail: ""
        }
      }
    }
  }
}
