import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root
  moduleName: "jestin.weather"
  ipcTarget: ""
  manageIpc: false

  property var anchorItem: null
  property bool openedFromHotkey: false
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  readonly property color uiForeground: root.bar ? root.bar.foreground : Commons.Color.foreground
  readonly property string uiFontFamily: root.bar ? root.bar.fontFamily : Style.font.family

  // Delegated state from BarWidget (single source of truth).
  readonly property var savedLocations: hostWidget ? hostWidget.savedLocations : []
  readonly property int activeLocationIndex: hostWidget ? hostWidget.activeLocationIndex : 0
  readonly property var activeLocation: hostWidget ? hostWidget.activeLocation : null
  readonly property bool activeIsHome: hostWidget ? hostWidget.activeIsHome : false
  readonly property var current: hostWidget ? hostWidget.current : null
  readonly property var forecastDays: hostWidget ? hostWidget.forecastDays : []
  readonly property string label: hostWidget ? hostWidget.label : ""
  readonly property string reportLocation: hostWidget ? hostWidget.reportLocation : ""
  readonly property string reportTempNum: hostWidget ? hostWidget.reportTempNum : ""
  readonly property string tempUnit: hostWidget ? hostWidget.tempUnit : "°C"
  readonly property string reportFeels: hostWidget ? hostWidget.reportFeels : ""
  readonly property string reportWind: hostWidget ? hostWidget.reportWind : ""
  readonly property string reportHumidity: hostWidget ? hostWidget.reportHumidity : ""

  property bool addingLocation: false
  property bool savingLocation: false
  property var locationSuggestions: []
  property int suggestionIndex: 0

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function open() {
    openedFromHotkey = false
    root.controller.show()
    if (hostWidget) hostWidget.refreshIfStale()
  }

  function openFromHotkey() {
    openedFromHotkey = true
    root.controller.show()
    if (hostWidget) hostWidget.refreshIfStale()
  }

  function close() {
    if (root.addingLocation) root.cancelAddingLocation()
    root.controller.hide()
  }

  function toggle() {
    if (root.opened) root.close()
    else root.openFromHotkey()
  }

  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  function locationInput() {
    return panel.loadedContent ? panel.loadedContent.locationField : null
  }

  function startAddingLocation() {
    addingLocation = true
    savingLocation = false
    locationSuggestions = []
    suggestionIndex = 0
    Qt.callLater(function() {
      var locationField = root.locationInput()
      if (!locationField) return
      locationField.text = ""
      locationField.forceActiveFocus()
    })
  }

  function cancelAddingLocation() {
    addingLocation = false
    savingLocation = false
    locationSuggestions = []
    Qt.callLater(function() { if (panel.loadedContent) panel.loadedContent.forceActiveFocus() })
  }

  function commitLocation() {
    var locationField = root.locationInput()
    if (!locationField || !hostWidget) return
    var location = hostWidget.locationCommit(locationField.text, locationSuggestions, suggestionIndex)
    if (location.name === "") {
      cancelAddingLocation()
      return
    }
    if (location.needsLookup && location.latitude !== null && location.longitude !== null) {
      savingLocation = true
      if (searchLoader.item) searchLoader.item.lookupCoordinatesAndAdd(location.latitude, location.longitude)
      return
    }
    addAndSelectLocation(location)
  }

  function pickSuggestion(suggestion) {
    if (!suggestion || !hostWidget) return
    if (suggestion.isCoordinateQuery && suggestion.latitude !== null && suggestion.longitude !== null) {
      savingLocation = true
      if (searchLoader.item) searchLoader.item.lookupCoordinatesAndAdd(suggestion.latitude, suggestion.longitude)
      return
    }
    addAndSelectLocation(suggestion)
  }

  function addAndSelectLocation(candidate) {
    if (hostWidget) hostWidget.addAndSelectLocation(candidate)
    cancelAddingLocation()
  }

  // Lazy search/geocoding helper: only instantiated while addingLocation is true.
  Loader {
    id: searchLoader
    active: root.addingLocation
    sourceComponent: Item {
      id: searchItem
      property string pendingQuery: ""
      property string activeQuery: ""

      function scheduleSearch() { debounce.restart() }

      function requestSearch() {
        if (!root.hostWidget) return
        var field = root.locationInput()
        var query = field ? field.text.trim() : ""
        if (query.length < 2) {
          root.locationSuggestions = []
          return
        }
        var coords = root.hostWidget.parseCoordinates(query)
        if (coords) {
          root.locationSuggestions = [{
            name: coords.dms,
            description: strings.t("locations.lookupCoords").arg(coords.latitude + ", " + coords.longitude),
            latitude: coords.latitude,
            longitude: coords.longitude,
            isCoordinateQuery: true
          }]
          root.suggestionIndex = 0
          pendingQuery = query
          if (!searchProc.running) startCoordReverse(coords.latitude, coords.longitude, query)
          return
        }
        pendingQuery = query
        if (!searchProc.running) startOpenMeteoSearch()
      }

      function startOpenMeteoSearch() {
        activeQuery = pendingQuery
        searchProc.mode = "open-meteo"
        searchProc.command = ["curl", "-fsS", "--max-time", "5", "-A", root.hostWidget.userAgent,
          "https://geocoding-api.open-meteo.com/v1/search?name=" + encodeURIComponent(activeQuery) + "&count=5&language=en&format=json"]
        searchProc.running = true
      }

      function startNominatimSearch(query) {
        activeQuery = query
        searchProc.mode = "nominatim"
        searchProc.command = ["curl", "-fsS", "--max-time", "5", "-A", root.hostWidget.userAgent,
          "https://nominatim.openstreetmap.org/search?q=" + encodeURIComponent(query) + "&format=jsonv2&addressdetails=1&limit=5"]
        searchProc.running = true
      }

      function startCoordReverse(lat, lon, query) {
        activeQuery = query
        searchProc.mode = "coord-suggest"
        searchProc.targetLat = lat
        searchProc.targetLon = lon
        searchProc.command = ["curl", "-fsS", "--max-time", "5", "-A", root.hostWidget.userAgent,
          "https://nominatim.openstreetmap.org/reverse?lat=" + encodeURIComponent(String(lat)) + "&lon=" + encodeURIComponent(String(lon)) + "&format=jsonv2&zoom=18"]
        searchProc.running = true
      }

      function lookupCoordinatesAndAdd(lat, lon) {
        if (searchProc.running) searchProc.running = false
        searchProc.mode = "coord-add"
        searchProc.targetLat = lat
        searchProc.targetLon = lon
        searchProc.command = ["curl", "-fsS", "--max-time", "6", "-A", root.hostWidget.userAgent,
          "https://nominatim.openstreetmap.org/reverse?lat=" + encodeURIComponent(String(lat)) + "&lon=" + encodeURIComponent(String(lon)) + "&format=jsonv2&zoom=18"]
        searchProc.running = true
      }

      Timer {
        id: debounce
        interval: 300
        onTriggered: searchItem.requestSearch()
      }

      Process {
        id: searchProc
        property string mode: ""
        property real targetLat: 0
        property real targetLon: 0
        stdout: StdioCollector {
          waitForEnd: true
          onStreamFinished: {
            if (!root.hostWidget) return
            var m = searchProc.mode
            if (m === "coord-add") {
              root.savingLocation = false
              var added = root.hostWidget.parseNominatimPlace(text, searchProc.targetLat, searchProc.targetLon)
              root.addAndSelectLocation(added || {
                name: root.hostWidget.formatDms(searchProc.targetLat, searchProc.targetLon),
                latitude: searchProc.targetLat,
                longitude: searchProc.targetLon
              })
              return
            }
            if (!root.addingLocation) {
              root.locationSuggestions = []
              return
            }
            if (m === "coord-suggest") {
              var place = root.hostWidget.parseNominatimPlace(text, searchProc.targetLat, searchProc.targetLon)
              if (place) {
                root.locationSuggestions = [place]
                root.suggestionIndex = 0
              }
              return
            }
            if (m === "open-meteo") {
              var results = root.hostWidget.parseGeocodingResults(text)
              if (results.length > 0) {
                root.locationSuggestions = results
                root.suggestionIndex = 0
              } else {
                searchItem.startNominatimSearch(searchItem.activeQuery)
                return
              }
              if (searchItem.pendingQuery !== searchItem.activeQuery)
                Qt.callLater(searchItem.startOpenMeteoSearch)
              return
            }
            if (m === "nominatim") {
              root.locationSuggestions = root.hostWidget.parseNominatimSearchResults(text)
              root.suggestionIndex = 0
            }
          }
        }
      }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(480))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keyCatcher
      property alias locationField: locationField
      implicitHeight: weatherColumn.implicitHeight
      anchors.fill: parent
      blocked: root.addingLocation
      onReturnRequested: root.startAddingLocation()
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
      onMoveRequested: function(dx, dy) {
        if (dx !== 0 && root.hostWidget) root.hostWidget.cycleLocation(dx)
      }
      onTextKey: function(text, modifiers) {
        if (text === "a" || text === "+") root.startAddingLocation()
        else if (text === "r" && root.hostWidget) root.hostWidget.refresh()
        else if (text === "h" && root.hostWidget) root.hostWidget.cycleLocation(-1)
        else if (text === "l" && root.hostWidget) root.hostWidget.cycleLocation(1)
      }

      Flickable {
        id: weatherScroll
        anchors.fill: parent
        contentWidth: width
        contentHeight: weatherColumn.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height

        Column {
          id: weatherColumn
          width: weatherScroll.width
          spacing: Style.space(12)

          // ---- Saved locations switcher + action bar.
          Row {
            width: parent.width
            spacing: Style.space(8)

            Flow {
              id: locationsFlow
              width: parent.width - locationHeaderActions.width - Style.space(8)
              spacing: Style.space(6)

              Repeater {
                model: root.savedLocations

                BorderSurface {
                  required property var modelData
                  required property int index
                  readonly property bool isActive: index === root.activeLocationIndex
                  readonly property string pillTemp: root.hostWidget ? root.hostWidget.cachedTempFor(modelData) : ""

                  implicitWidth: pillRow.implicitWidth + Style.space(16)
                  implicitHeight: pillRow.implicitHeight + Style.space(8)
                  radius: Style.cornerRadius
                  color: isActive
                    ? Style.hoverFillFor(root.uiForeground, Commons.Color.accent)
                    : (pillMouse.containsMouse ? Style.hoverFillFor(root.uiForeground, root.uiForeground) : "transparent")
                  borderSpec: isActive
                    ? Border.controlSpec("focus", root.uiForeground, Commons.Color.accent)
                    : Border.controlSpec("normal", root.uiForeground, Commons.Color.accent)

                  Row {
                    id: pillRow
                    anchors.centerIn: parent
                    spacing: Style.space(5)

                    Text {
                      textFormat: Text.PlainText
                      text: modelData.isHome ? "󰋜" : ""
                      color: isActive ? Commons.Color.accent : Qt.darker(root.uiForeground, 1.4)
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.bodySmall
                      anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                      textFormat: Text.PlainText
                      text: modelData.name
                      color: root.uiForeground
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.bodySmall
                      font.bold: isActive
                      anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                      visible: pillTemp !== ""
                      textFormat: Text.PlainText
                      text: pillTemp
                      color: Qt.darker(root.uiForeground, 1.4)
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.caption
                      anchors.verticalCenter: parent.verticalCenter
                    }
                  }

                  MouseArea {
                    id: pillMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: if (root.hostWidget) root.hostWidget.selectLocation(index)
                  }
                }
              }
            }

            Row {
              id: locationHeaderActions
              spacing: Style.space(2)
              anchors.top: parent.top

              PanelActionButton {
                iconText: "󰐕"
                tooltipText: strings.t("locations.add")
                foreground: root.uiForeground
                fontFamily: root.uiFontFamily
                onClicked: root.addingLocation ? root.cancelAddingLocation() : root.startAddingLocation()
              }

              PanelActionButton {
                visible: root.activeLocation !== null && !root.activeIsHome
                iconText: "󰋜"
                tooltipText: strings.t("locations.setHome")
                foreground: root.uiForeground
                fontFamily: root.uiFontFamily
                onClicked: if (root.hostWidget) root.hostWidget.setActiveAsHome()
              }

              PanelActionButton {
                iconText: "󰑐"
                tooltipText: strings.t("locations.refresh")
                foreground: root.uiForeground
                fontFamily: root.uiFontFamily
                onClicked: if (root.hostWidget) root.hostWidget.refresh()
              }

              PanelActionButton {
                visible: root.savedLocations.length > 1 && !root.activeIsHome
                iconText: "✕"
                fontSize: Style.font.bodySmall
                tooltipText: strings.t("locations.remove")
                foreground: root.uiForeground
                hoverColor: root.bar ? root.bar.urgent : Commons.Color.urgent
                fontFamily: root.uiFontFamily
                onClicked: if (root.hostWidget) root.hostWidget.removeActiveLocation()
              }
            }
          }

          // ---- Inline add-location search (city name or coordinates).
          Column {
            visible: root.addingLocation
            width: parent.width
            spacing: Style.space(6)

            TextField {
              id: locationField
              width: parent.width
              trailingPadding: locationEditActions.width + Style.space(8)
              enabled: !root.savingLocation
              placeholderText: strings.t("locations.searchPlaceholder")
              foreground: root.uiForeground
              font.family: root.uiFontFamily

              onTextChanged: if (root.addingLocation && !root.savingLocation && searchLoader.item) searchLoader.item.scheduleSearch()

              Keys.onPressed: function(event) {
                if (event.key === Qt.Key_Escape) {
                  root.cancelAddingLocation()
                  event.accepted = true
                } else if (event.key === Qt.Key_Down) {
                  if (root.suggestionIndex < root.locationSuggestions.length - 1) root.suggestionIndex++
                  event.accepted = true
                } else if (event.key === Qt.Key_Up) {
                  if (root.suggestionIndex > 0) root.suggestionIndex--
                  event.accepted = true
                } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                  root.commitLocation()
                  event.accepted = true
                }
              }

              Row {
                id: locationEditActions
                visible: !root.savingLocation
                anchors.right: parent.right
                anchors.rightMargin: Style.space(4)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(2)

                PanelActionButton {
                  iconText: "✕"
                  fontSize: Style.font.bodySmall
                  tooltipText: strings.t("locations.cancel")
                  foreground: root.uiForeground
                  fontFamily: root.uiFontFamily
                  onClicked: root.cancelAddingLocation()
                }
              }

              Text {
                visible: root.savingLocation
                textFormat: Text.PlainText
                anchors.centerIn: locationEditActions
                text: "󰦖"
                font.family: root.uiFontFamily
                color: Qt.darker(root.uiForeground, 1.4)
                font.pixelSize: Style.font.bodySmall

                RotationAnimator on rotation {
                  running: root.savingLocation && !Style.reduceMotion
                  from: 0; to: 360
                  duration: Style.duration(800)
                  loops: Animation.Infinite
                }
              }
            }

            Column {
              visible: root.addingLocation && !root.savingLocation && root.locationSuggestions.length > 0
              width: parent.width
              spacing: 0

              Repeater {
                model: root.locationSuggestions

                Rectangle {
                  required property var modelData
                  required property int index
                  width: parent.width
                  height: suggestionRow.implicitHeight + Style.space(12)
                  radius: Style.cornerRadius
                  color: index === root.suggestionIndex ? Style.hoverFillFor(root.uiForeground, Commons.Color.accent) : "transparent"

                  Row {
                    id: suggestionRow
                    anchors.left: parent.left
                    anchors.leftMargin: Style.space(12)
                    anchors.right: parent.right
                    anchors.rightMargin: Style.space(12)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Style.space(8)

                    Text {
                      textFormat: Text.PlainText
                      text: modelData.name || ""
                      color: index === root.suggestionIndex ? Style.hoverStateColor(root.uiForeground, Commons.Color.accent) : root.uiForeground
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.body
                    }
                    Text {
                      textFormat: Text.PlainText
                      visible: text !== ""
                      text: modelData.description || ""
                      elide: Text.ElideRight
                      width: Math.max(0, suggestionRow.width - Style.space(140))
                      color: Qt.darker(root.uiForeground, 1.5)
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.bodySmall
                      anchors.verticalCenter: parent.verticalCenter
                    }
                  }

                  MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onPositionChanged: root.suggestionIndex = index
                    onClicked: root.pickSuggestion(modelData)
                  }
                }
              }
            }
          }

          PanelSeparator {
            foreground: root.uiForeground
          }

          // ---- Hero row: big icon + temp on the left; location and stats stacked on the right.
          Item {
            width: parent.width
            height: Math.max(heroLeft.height, heroRight.height)

            Row {
              id: heroLeft
              anchors.left: parent.left
              anchors.leftMargin: Style.space(12)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(16)

              Text {
                id: heroIcon
                textFormat: Text.PlainText
                anchors.verticalCenter: parent.verticalCenter
                anchors.verticalCenterOffset: 5
                text: root.label || "—"
                color: root.uiForeground
                font.family: root.uiFontFamily
                font.pixelSize: 64
              }

              Row {
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(2)
                LayoutMirroring.enabled: false

                Text {
                  id: tempBig
                  textFormat: Text.PlainText
                  text: root.reportTempNum || "—"
                  color: root.uiForeground
                  font.family: root.uiFontFamily
                  font.pixelSize: 56
                  font.bold: true
                }
                Text {
                  textFormat: Text.PlainText
                  text: root.current ? root.tempUnit : ""
                  color: root.uiForeground
                  font.family: root.uiFontFamily
                  font.pixelSize: Style.font.display
                  anchors.top: tempBig.top
                  anchors.topMargin: Style.space(10)
                }
              }
            }

            Column {
              id: heroRight
              width: Math.max(Style.space(200), weatherStats.implicitWidth)
              anchors.right: parent.right
              anchors.rightMargin: Style.space(16)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(10)

              Row {
                visible: root.reportLocation !== ""
                spacing: Style.space(6)

                Text {
                  textFormat: Text.PlainText
                  text: root.activeIsHome ? "󰋜" : ""
                  color: root.activeIsHome ? Commons.Color.accent : Qt.darker(root.uiForeground, 1.4)
                  font.family: root.uiFontFamily
                  font.pixelSize: Style.font.body
                  anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                  textFormat: Text.PlainText
                  text: (root.reportLocation || "").toUpperCase()
                  color: root.uiForeground
                  font.family: root.uiFontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                  font.letterSpacing: 1
                  anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle {
                  visible: root.activeIsHome
                  width: homeBadgeText.implicitWidth + Style.space(10)
                  height: homeBadgeText.implicitHeight + Style.space(4)
                  radius: Style.cornerRadius
                  color: Style.hoverFillFor(root.uiForeground, Commons.Color.accent)
                  anchors.verticalCenter: parent.verticalCenter

                  Text {
                    id: homeBadgeText
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    text: strings.t("locations.homeBadge").toUpperCase()
                    color: Commons.Color.accent
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.caption
                    font.bold: true
                  }
                }
              }

              Row {
                id: weatherStats
                visible: !!root.current
                spacing: Style.space(32)

                Column {
                  spacing: Style.space(4)
                  Text {
                    text: strings.t("stats.feels").toUpperCase()
                    textFormat: Text.PlainText
                    color: Qt.darker(root.uiForeground, 1.5)
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.bodySmall
                    font.letterSpacing: 1
                  }
                  Text {
                    textFormat: Text.PlainText
                    text: root.reportFeels
                    color: root.uiForeground
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.title
                  }
                }

                Column {
                  spacing: Style.space(4)
                  Text {
                    text: strings.t("stats.wind").toUpperCase()
                    textFormat: Text.PlainText
                    color: Qt.darker(root.uiForeground, 1.5)
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.bodySmall
                    font.letterSpacing: 1
                  }
                  Text {
                    textFormat: Text.PlainText
                    text: root.reportWind
                    color: root.uiForeground
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.title
                  }
                }

                Column {
                  spacing: Style.space(4)
                  Text {
                    text: strings.t("stats.humid").toUpperCase()
                    textFormat: Text.PlainText
                    color: Qt.darker(root.uiForeground, 1.5)
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.bodySmall
                    font.letterSpacing: 1
                  }
                  Text {
                    textFormat: Text.PlainText
                    text: root.reportHumidity
                    color: root.uiForeground
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.title
                  }
                }
              }
            }
          }

          Text {
            visible: !root.current
            text: strings.t("status.fetching")
            textFormat: Text.PlainText
            color: Qt.darker(root.uiForeground, 1.5)
            font.family: root.uiFontFamily
            font.pixelSize: Style.font.bodySmall
            font.italic: true
          }

          // ---- Divider between current conditions and forecast.
          PanelSeparator {
            visible: root.forecastDays.length > 0
            foreground: root.uiForeground
          }

          // ---- Forecast row: each cell has the day icon left of a day-name + hi/lo column.
          Item {
            visible: root.forecastDays.length > 0
            width: parent.width
            height: forecastRow.height

            Row {
              id: forecastRow
              anchors.horizontalCenter: parent.horizontalCenter
              spacing: Style.space(44)

              Repeater {
                model: root.forecastDays

                Row {
                  required property var modelData
                  required property int index
                  spacing: Style.space(10)

                  Text {
                    textFormat: Text.PlainText
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.hostWidget ? root.hostWidget.dayIcon(modelData) : ""
                    color: root.uiForeground
                    font.family: root.uiFontFamily
                    font.pixelSize: Style.font.display
                  }

                  Column {
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Style.space(2)

                    Text {
                      textFormat: Text.PlainText
                      text: root.hostWidget ? root.hostWidget.dayName(modelData.date).toUpperCase() : ""
                      color: Qt.darker(root.uiForeground, 1.4)
                      font.family: root.uiFontFamily
                      font.pixelSize: Style.font.caption
                      font.letterSpacing: 1
                    }

                    Row {
                      spacing: Style.space(6)

                      Text {
                        textFormat: Text.PlainText
                        text: root.hostWidget ? root.hostWidget.bareTempForDay(modelData, "max") : ""
                        color: root.uiForeground
                        font.family: root.uiFontFamily
                        font.pixelSize: Style.font.body
                      }
                      Text {
                        textFormat: Text.PlainText
                        text: root.hostWidget ? root.hostWidget.bareTempForDay(modelData, "min") : ""
                        color: Qt.darker(root.uiForeground, 1.5)
                        font.family: root.uiFontFamily
                        font.pixelSize: Style.font.body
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
}
