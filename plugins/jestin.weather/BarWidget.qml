import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Networking
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

BarWidget {
  id: root
  moduleName: "jestin.weather"

  readonly property string userAgent: "omarchy-shell (+https://github.com/omacom/omarchy)"
  readonly property int cacheTtlMs: 5 * 60 * 1000

  // ---- Weather & multi-location state (single source of truth; Panel loads lazily).
  property var current: null
  property var forecastDays: []
  property string label: ""
  property string snapshotCountry: ""
  property string snapshotAreaName: ""

  property var weatherCache: ({})
  property int cacheVersion: 0

  property int fetchRetries: 0
  property var configuredLocationState: ({ name: "", latitude: null, longitude: null, country: "" })
  property var detectedLocationState: ({ name: "", latitude: null, longitude: null, country: "" })
  property bool detectingLocation: false

  readonly property var savedLocations: Model.parseLocationsList(setting("locations", null), configuredLocationState)
  readonly property int activeLocationIndex: {
    var len = savedLocations.length
    if (len === 0) return 0
    var idx = parseInt(setting("activeIndex", 0), 10)
    if (isNaN(idx) || idx < 0 || idx >= len) return 0
    return idx
  }
  readonly property var activeLocation: savedLocations.length > 0 ? savedLocations[activeLocationIndex] : null
  readonly property string activeLocationId: activeLocation ? activeLocation.id : ""
  readonly property bool activeIsHome: activeLocation ? activeLocation.isHome === true : false
  readonly property bool autoLocation: !activeLocation && Model.isAutoLocation(configuredLocationState)

  readonly property var locationState: activeLocation
    ? activeLocation
    : Model.effectiveLocation(configuredLocationState, detectedLocationState)
  readonly property string locationQuery: Model.wttrLocationQuery(locationState.name, locationState.latitude, locationState.longitude)
  readonly property bool hasCoordinates: !isNaN(parseFloat(String(locationState.latitude))) && !isNaN(parseFloat(String(locationState.longitude)))

  readonly property string unitCountry: String(locationState.country || "") || snapshotCountry
  readonly property string unitLocale: Model.measurementLocale(Quickshell.env("LC_ALL"), Quickshell.env("LC_MEASUREMENT"), Quickshell.env("LANG") || Qt.locale().name)
  readonly property bool useImperial: Model.shouldUseImperial(setting("unit", ""), unitLocale, unitCountry)
  readonly property int refreshMinutes: Math.max(1, parseInt(setting("refreshMinutes", 15), 10) || 15)

  readonly property string reportLocation: (activeLocation && activeLocation.name)
    || configuredLocationState.name
    || (autoLocation ? detectedLocationState.name : "")
    || snapshotAreaName
  readonly property string reportTempNum:  current ? displayNumber(useImperial ? current.temp_F : current.temp_C) : ""
  readonly property string tempUnit:       "°" + (useImperial ? "F" : "C")
  readonly property string reportFeels:    current ? formatTemp(useImperial ? current.FeelsLikeF : current.FeelsLikeC) : ""
  readonly property string reportWind:     current ? (useImperial ? (displayNumber(current.windspeedMiles) + " mph") : (displayNumber(current.windspeedKmph) + " km/h")) : ""
  readonly property string reportHumidity: current ? (displayNumber(current.humidity) + "%") : ""

  // Lazy-loaded popup panel; unloaded 30s after close to save RAM.
  property bool panelWanted: false
  property string pendingOpenMode: ""

  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  onOpenedChanged: {
    if (opened) idleUnloadTimer.stop()
    else if (panelWanted) idleUnloadTimer.restart()
  }

  onAutoLocationChanged: if (autoLocation) detectLocation()
  onActiveLocationIdChanged: loadCachedOrRefresh()
  onLocationQueryChanged: {
    fetchRetries = 0
    retryTimer.stop()
    fetchProc.running = false
    Qt.callLater(refreshIfStale)
  }

  function displayNumber(value) {
    if (value === undefined || value === null || value === "") return ""
    return Commons.I18n.formatNumber(value)
  }

  function formatTemp(value) {
    return Model.formatTemp(value, useImperial, Commons.I18n.formatNumber)
  }

  function dayName(dateString) {
    var locale = Qt.locale(Commons.I18n.formatLocale)
    return Model.dayName(dateString, function(date) { return locale.standaloneDayName(date.getDay(), Locale.LongFormat) })
  }

  function bareTempForDay(day, kind) {
    return Model.bareTempForDay(day, kind, useImperial, Commons.I18n.formatNumber)
  }

  function dayIcon(day) {
    return Model.dayIcon(day)
  }

  function parseCoordinates(input) {
    return Model.parseCoordinates(input)
  }

  function formatDms(lat, lon) {
    return Model.formatDms(lat, lon)
  }

  function parseGeocodingResults(raw) {
    return Model.parseGeocodingResults(raw)
  }

  function parseNominatimSearchResults(raw) {
    return Model.parseNominatimSearchResults(raw)
  }

  function parseNominatimPlace(raw, lat, lon) {
    return Model.parseNominatimPlace(raw, lat, lon)
  }

  function locationCommit(text, suggestions, selectedIndex) {
    return Model.locationCommit(text, suggestions, selectedIndex)
  }

  function cachedTempFor(loc) {
    var _v = root.cacheVersion
    if (!loc || !loc.id || !weatherCache[loc.id] || !weatherCache[loc.id].current) return ""
    var cur = weatherCache[loc.id].current
    var val = root.useImperial ? cur.temp_F : cur.temp_C
    return val !== undefined && val !== null && val !== "" ? (displayNumber(val) + "°") : ""
  }

  function applySnapshot(snap) {
    if (!snap) {
      root.current = null
      root.forecastDays = []
      root.snapshotCountry = ""
      root.snapshotAreaName = ""
      return
    }
    root.current = snap.current || null
    root.forecastDays = snap.forecastDays || []
    if (snap.label) root.label = snap.label
    root.snapshotCountry = snap.country || ""
    root.snapshotAreaName = snap.areaName || ""
  }

  function updateCache(locId, snap) {
    if (!locId || !snap) return
    var next = Object.assign({}, weatherCache)
    next[locId] = snap
    weatherCache = next
    cacheVersion++
  }

  function pruneCache(list) {
    var keep = ({})
    for (var i = 0; i < list.length; i++) keep[list[i].id] = true
    var changed = false
    var next = ({})
    for (var k in weatherCache) {
      if (keep[k]) next[k] = weatherCache[k]
      else changed = true
    }
    if (changed) weatherCache = next
  }

  function loadCachedOrRefresh() {
    var id = root.activeLocationId
    applySnapshot(id ? weatherCache[id] : null)
    if (root.activeLocation) syncWeatherJson(root.activeLocation)
    refreshIfStale()
  }

  function persistSettings(values) {
    var entry = { id: root.moduleName }
    for (var existing in root.settings) if (existing !== "id") entry[existing] = root.settings[existing]
    for (var key in values) {
      if (values[key] === undefined) delete entry[key]
      else entry[key] = values[key]
    }
    root.settings = entry
    if (root.bar && root.bar.shell && typeof root.bar.shell.updateEntryInline === "function")
      root.bar.shell.updateEntryInline(root.moduleName, entry)
  }

  function saveLocations(list, nextActiveIndex) {
    var serialized = Model.serializeLocationsList(list)
    var idx = Math.max(0, Math.min(nextActiveIndex, Math.max(0, serialized.length - 1)))
    persistSettings({ locations: serialized, activeIndex: idx })
    pruneCache(serialized)
  }

  function selectLocation(index) {
    if (index < 0 || index >= root.savedLocations.length) return
    if (index === root.activeLocationIndex) return
    persistSettings({ activeIndex: index })
  }

  function cycleLocation(delta) {
    var len = root.savedLocations.length
    if (len <= 1) return
    selectLocation((root.activeLocationIndex + delta + len) % len)
  }

  function setActiveAsHome() {
    if (root.savedLocations.length === 0) return
    saveLocations(Model.setHomeLocation(root.savedLocations, root.activeLocationIndex), root.activeLocationIndex)
  }

  function removeActiveLocation() {
    if (root.savedLocations.length <= 1) return
    var res = Model.removeLocationAt(root.savedLocations, root.activeLocationIndex)
    saveLocations(res.list, res.activeIndex)
  }

  function addAndSelectLocation(candidate) {
    var res = Model.upsertLocation(root.savedLocations, candidate, root.savedLocations.length === 0)
    saveLocations(res.list, res.index)
    var added = res.list[res.index]
    if (added) syncWeatherJson(added)
  }

  function syncWeatherJson(loc) {
    if (!loc || !loc.name || actionProc.running) return
    var curName = configuredLocationState.name || ""
    var curLat = configuredLocationState.latitude
    var curLon = configuredLocationState.longitude
    if (curName === loc.name
        && ((loc.latitude === null && curLat === null)
            || (loc.latitude !== null && curLat !== null && Math.abs(loc.latitude - curLat) < 0.0001 && Math.abs(loc.longitude - curLon) < 0.0001))) {
      return
    }
    var args = ["omarchy-weather-location", "--set", loc.name]
    if (loc.latitude !== null && loc.latitude !== undefined && loc.longitude !== null && loc.longitude !== undefined)
      args.push(loc.latitude + "," + loc.longitude)
    if (loc.country)
      args = args.concat(["--country", loc.country])
    actionProc.command = args
    actionProc.running = true
  }

  function refreshIfStale() {
    var id = root.activeLocationId
    var cached = id ? weatherCache[id] : null
    if (cached && cached.current && (Date.now() - (cached.fetchedAt || 0)) < root.cacheTtlMs)
      return
    refresh()
  }

  function refresh() {
    fetchRetries = 0
    retryTimer.stop()
    if (detectingLocation && locationQuery === "") return
    if (hasCoordinates) {
      startOpenMeteo(locationState.latitude, locationState.longitude)
    } else {
      startWttr()
    }
  }

  function detectLocation() {
    if (fetchProc.running) return
    detectingLocation = true
    fetchProc.requestKind = "geo"
    fetchProc.requestId = ""
    fetchProc.requestQuery = ""
    fetchProc.command = ["curl", "-fsS", "--max-time", "4", "https://geo.omarchy.org/"]
    fetchProc.running = true
  }

  function startOpenMeteo(latVal, lonVal) {
    var lat = parseFloat(String(latVal))
    var lon = parseFloat(String(lonVal))
    if (isNaN(lat) || isNaN(lon)) return
    if (fetchProc.running) fetchProc.running = false
    fetchProc.requestKind = "open-meteo"
    fetchProc.requestId = root.activeLocationId
    fetchProc.requestQuery = root.locationQuery
    var url = "https://api.open-meteo.com/v1/forecast"
      + "?latitude=" + encodeURIComponent(String(lat))
      + "&longitude=" + encodeURIComponent(String(lon))
      + "&daily=weather_code,temperature_2m_max,temperature_2m_min"
      + "&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code,is_day"
      + "&forecast_days=4"
      + "&timezone=auto"
    fetchProc.command = ["curl", "-fsS", "--max-time", "5", "-A", root.userAgent, url]
    fetchProc.running = true
  }

  function startWttr() {
    if (fetchProc.running) fetchProc.running = false
    fetchProc.requestKind = "wttr"
    fetchProc.requestId = root.activeLocationId
    fetchProc.requestQuery = root.locationQuery
    fetchProc.command = ["curl", "-fsS", "--max-time", "10", "https://wttr.in/" + root.locationQuery + "?format=j1"]
    fetchProc.running = true
  }

  function scheduleRetry() {
    if (fetchRetries >= 3) return
    fetchRetries++
    retryTimer.restart()
  }

  // ---- Panel lifecycle (lazy-loaded on open).
  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("moduleName" in target) target.moduleName = root.moduleName
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  function ensurePanelAndRun(mode) {
    idleUnloadTimer.stop()
    if (panelLoader.item) {
      injectPanel()
      runPanelMode(mode)
      return
    }
    pendingOpenMode = mode
    panelWanted = true
  }

  function runPanelMode(mode) {
    var item = panelLoader.item
    if (!item) return
    if (mode === "open") item.open()
    else if (mode === "hotkey") item.openFromHotkey()
    else if (mode === "edit") { item.openFromHotkey(); item.startAddingLocation() }
    else if (mode === "toggle") item.toggle()
  }

  function open() { ensurePanelAndRun("hotkey") }
  function close() { if (panelLoader.item && panelLoader.item.close) panelLoader.item.close() }
  function togglePanel() {
    if (root.opened) close()
    else ensurePanelAndRun("hotkey")
  }
  function closeForPopoutSwitch() {
    if (panelLoader.item && panelLoader.item.closeForPopoutSwitch) panelLoader.item.closeForPopoutSwitch()
  }

  function sendStatusNotification() {
    if (root.current && root.reportLocation) {
      var locTitle = Model.neutralizeMarkup((root.activeIsHome ? "Home · " : "") + root.reportLocation)
      var parts = []
      if (root.reportTempNum) parts.push(root.reportTempNum + root.tempUnit)
      if (root.reportFeels) parts.push("Feels " + root.reportFeels)
      if (root.reportWind) parts.push("Wind " + root.reportWind)
      if (root.reportHumidity) parts.push("Humidity " + root.reportHumidity)
      actionProc.command = ["omarchy-notification-send", "-g", root.label || "", locTitle, Model.neutralizeMarkup(parts.join(" · "))]
      actionProc.running = true
      return
    }
    if (root.bar) root.bar.run("omarchy-notification-send \"$(omarchy-weather-status)\"")
  }

  visible: root.label !== ""
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onModuleNameChanged: injectPanel()
  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  // Only watch weather.json if no savedLocations exist in shell.json.
  Loader {
    active: root.savedLocations.length === 0
    sourceComponent: FileView {
      path: Quickshell.env("HOME") + "/.local/state/omarchy/settings/weather.json"
      watchChanges: true
      printErrors: false
      onFileChanged: reload()
      onLoaded: root.configuredLocationState = Model.parseLocationFile(text())
      onLoadFailed: root.configuredLocationState = Model.parseLocationFile("")
      Component.onCompleted: reload()
    }
  }

  // Single shared network fetch process (Open-Meteo, wttr fallback, or geo).
  Process {
    id: fetchProc
    property string requestKind: ""
    property string requestId: ""
    property string requestQuery: ""
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var kind = fetchProc.requestKind
        var raw = String(text || "").trim()
        if (kind === "geo") {
          root.detectingLocation = false
          if (!raw) {
            if (root.locationQuery === "") root.refresh()
            return
          }
          var detected = Model.parseLocationFile(raw)
          var q = Model.wttrLocationQuery(detected.name, detected.latitude, detected.longitude)
          if (q !== "" && q !== root.locationQuery) root.detectedLocationState = detected
          else if (root.locationQuery === "") root.refresh()
          return
        }

        if (!raw) {
          root.scheduleRetry()
          return
        }

        try {
          var parsed = JSON.parse(raw)
          var todayStr = Qt.formatDate(new Date(), "yyyy-MM-dd")
          var snap = kind === "open-meteo"
            ? Model.compactOpenMeteoSnapshot(parsed, todayStr, root.label)
            : Model.compactWttrSnapshot(parsed, todayStr, root.label)
          if (fetchProc.requestId) root.updateCache(fetchProc.requestId, snap)
          if (fetchProc.requestId === root.activeLocationId && fetchProc.requestQuery === root.locationQuery) {
            root.applySnapshot(snap)
            if (kind === "wttr" && !root.hasCoordinates && snap.areaLat !== null)
              root.startOpenMeteo(snap.areaLat, snap.areaLon)
          }
          root.fetchRetries = 0
        } catch (e) {
          root.scheduleRetry()
        }
      }
    }
  }

  Timer {
    id: retryTimer
    interval: 2500
    onTriggered: root.refresh()
  }

  // Single utility process for weather.json sync and right-click notifications.
  Process {
    id: actionProc
  }

  readonly property bool online: Networking.connectivity === NetworkConnectivity.Full
  onOnlineChanged: if (online) refreshTimer.restart()

  Timer {
    id: refreshTimer
    interval: root.refreshMinutes * 60 * 1000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      if (root.autoLocation) root.detectLocation()
      root.refresh()
    }
  }

  Timer {
    id: idleUnloadTimer
    interval: 30000
    onTriggered: {
      if (!root.opened) {
        root.panelWanted = false
        if (typeof gc === "function") gc()
      }
    }
  }

  ShellIpc {
    target: "omarchy.weather"

    function open(): void { root.ensurePanelAndRun("hotkey") }
    function close(): void { root.close() }
    function show(): void { root.ensurePanelAndRun("hotkey") }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function edit(): void { root.ensurePanelAndRun("edit") }
  }

  Loader {
    id: panelLoader
    active: root.panelWanted
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      if (root.pendingOpenMode !== "") {
        var mode = root.pendingOpenMode
        root.pendingOpenMode = ""
        Qt.callLater(function() { root.runPanelMode(mode) })
      }
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.label
    slotSize: Style.bar.statusSlot
    tooltipText: ""

    onPressed: function(b) {
      if (!root.bar) return
      if (b === Qt.RightButton) root.sendStatusNotification()
      else if (b === Qt.MiddleButton) root.refresh()
      else root.togglePanel()
    }
  }
}
