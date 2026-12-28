import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons

// On-demand System Vitals panel (zero polling and unloaded UI when closed).
// Summoned via: omarchy-shell shell toggle jestin.vitals
Item {
  id: root

  readonly property string moduleName: "jestin.vitals"
  readonly property string scanBin: Qt.resolvedUrl("bin/vitals-devscan").toString().replace(/^file:\/\//, "")
  readonly property string ctlBin: Qt.resolvedUrl("bin/vitals-ctl").toString().replace(/^file:\/\//, "")
  readonly property string coolingBin: {
    var home = Quickshell.env("HOME")
    return home ? home + "/.local/bin/msi-cooling" : "msi-cooling"
  }

  property string omarchyPath: ""
  property var shell: null
  property var manifest: null

  property bool opened: false
  property bool mounted: false

  // System metrics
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

  // MSI Cooling metrics
  property bool hasCooling: false
  property bool coolingStale: false
  property bool coolingSwitching: false
  property string pendingCoolingMode: ""
  property string coolingMode: "dynamic"
  property string coolingTier: "cool"
  property string coolingStage: ""
  property bool chassisLimit: false
  property bool fanPlateau: false
  property bool onAc: true
  property int batteryPct: 0
  property bool noTurbo: false
  property real temperature: 0
  property real cpuTemperature: 0
  property bool hasGpuTemp: false
  property real gpuTemperature: 0
  property real soakTemperature: 0
  property real rpm: 0
  property int ecFan: -1
  property int cpuFreqMhz: 0
  property real pkgPowerW: 0
  property int raplPl1: 0
  property int raplPl2: 0

  // Dev stack metrics
  property bool dockerAvailable: false
  property int runningContainers: 0
  property var containers: []
  property var ports: []
  property string busyContainer: ""
  property bool scanningDev: false
  property string scanBuffer: ""

  readonly property bool ramHigh: ramPercent >= 85
  readonly property bool ramWarn: ramPercent >= 70 && !ramHigh
  readonly property bool coolUrgent: hasCooling && !coolingStale && (coolingMode === "boost" || coolingTier === "hot" || coolingTier === "emergency" || temperature >= 82)
  readonly property bool coolWarm: hasCooling && !coolingStale && !coolUrgent && (coolingTier === "warm" || chassisLimit || temperature >= 68)

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  readonly property string coolModeLabel: {
    if (!hasCooling || coolingStale) return strings.t("mode.unknown")
    if (coolingMode === "quiet" || coolingMode === "balanced" || coolingMode === "dynamic" || coolingMode === "boost")
      return strings.t("mode." + coolingMode)
    return coolingMode
  }

  function open(payloadJson) {
    unmountTimer.stop()
    root.mounted = true
    root.opened = true
    sampleFast()
    scanDevNow()
    pollTimer.restart()
  }

  function close() {
    root.opened = false
    pollTimer.stop()
    initialCpuTimer.stop()
    coolingRefreshTimer.stop()
    unmountTimer.restart()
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

  function sanitizeText(value, maxLen) {
    var clean = String(value || "").replace(/[\u0000-\u001F\u007F]/g, " ").trim()
    return (maxLen > 0 && clean.length > maxLen) ? clean.slice(0, maxLen) : clean
  }

  function safeContainerName(value) {
    var s = sanitizeText(value, 128)
    return /^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(s) ? s : ""
  }

  function sampleFast() {
    meminfoFile.reload()
    statFile.reload()
    loadavgFile.reload()
    uptimeFile.reload()
    coolingFile.reload()
  }

  function parseMeminfo(raw) {
    var total = 0, avail = -1, free = 0, buffers = 0, cached = 0, swapTotal = 0, swapFree = 0
    var lines = String(raw || "").split("\n")
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i]
      if (line.indexOf("MemTotal:") === 0) total = parseInt(line.substring(9), 10) || 0
      else if (line.indexOf("MemAvailable:") === 0) avail = parseInt(line.substring(13), 10) || 0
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
    usedGb = used / 1048576
    totalGb = total / 1048576
    freeGb = Math.max(0, totalGb - usedGb)
    var swapUsed = Math.max(0, swapTotal - swapFree)
    swapUsedGb = swapUsed / 1048576
    swapTotalGb = swapTotal / 1048576
    swapPercent = swapTotal > 0 ? Math.max(0, Math.min(100, Math.round((swapUsed / swapTotal) * 100))) : 0
  }

  function parseStat(raw) {
    var first = String(raw || "").split("\n")[0] || ""
    var parts = first.trim().split(/\s+/)
    if (parts.length < 5 || parts[0] !== "cpu") return
    var user = Number(parts[1]) || 0, nice = Number(parts[2]) || 0, sys = Number(parts[3]) || 0
    var idle = Number(parts[4]) || 0, iowait = Number(parts[5]) || 0
    var irq = Number(parts[6]) || 0, softirq = Number(parts[7]) || 0, steal = Number(parts[8]) || 0
    var idleAll = idle + iowait
    var total = user + nice + sys + idle + iowait + irq + softirq + steal
    if (!isFinite(total) || total <= 0) return
    if (hasCpuSample && total > prevCpuTotal) {
      var dTotal = total - prevCpuTotal
      cpuPercent = Math.max(0, Math.min(100, Math.round(((dTotal - (idleAll - prevCpuIdle)) / dTotal) * 100)))
    } else if (!hasCpuSample) {
      initialCpuTimer.restart()
    }
    prevCpuIdle = idleAll
    prevCpuTotal = total
    hasCpuSample = true
  }

  function parseLoadavg(raw) {
    var parts = String(raw || "").trim().split(/\s+/)
    if (parts.length < 3) return
    var l1 = Number(parts[0]), l5 = Number(parts[1])
    if (!isFinite(l1) || !isFinite(l5)) return
    loadAvgText = Commons.I18n.formatNumber(l1, 2) + " · " + Commons.I18n.formatNumber(l5, 2)
  }

  function parseUptime(raw) {
    var secs = Math.floor(Number(String(raw || "").trim().split(/\s+/)[0]) || 0)
    if (!isFinite(secs) || secs <= 0) { uptimeText = ""; return }
    var d = Math.floor(secs / 86400), h = Math.floor((secs % 86400) / 3600), m = Math.floor((secs % 3600) / 60)
    uptimeText = d > 0 ? ("Up " + d + "d " + h + "h") : (h > 0 ? ("Up " + h + "h " + m + "m") : ("Up " + Math.max(1, m) + "m"))
  }

  function parseCooling(raw) {
    var txt = String(raw || "").trim()
    if (!txt) { hasCooling = false; return }
    try {
      var d = JSON.parse(txt)
      if (!d || typeof d !== "object") { hasCooling = false; return }
      var updated = Number(d.updated) || 0
      coolingStale = updated > 0 && ((Date.now() / 1000) - updated) > 25
      var m = sanitizeText(d.mode, 24).toLowerCase()
      coolingMode = (m === "quiet" || m === "balanced" || m === "dynamic" || m === "boost") ? m : "dynamic"
      var t = sanitizeText(d.tier, 24).toLowerCase()
      coolingTier = (t === "cool" || t === "warm" || t === "hot" || t === "emergency") ? t : "cool"
      coolingStage = sanitizeText(d.stage, 96)
      chassisLimit = d.chassis_limit === true
      fanPlateau = d.fan_plateau === true
      onAc = d.on_ac !== false
      batteryPct = Math.max(0, Math.min(100, Math.round(Number(d.battery_pct) || 0)))
      noTurbo = d.no_turbo === true
      temperature = Number(d.temperature) || 0
      cpuTemperature = Number(d.cpu_temperature !== null && d.cpu_temperature !== undefined ? d.cpu_temperature : d.temperature) || 0
      hasGpuTemp = d.gpu_temperature !== null && d.gpu_temperature !== undefined && isFinite(Number(d.gpu_temperature))
      gpuTemperature = hasGpuTemp ? Number(d.gpu_temperature) : 0
      soakTemperature = Number(d.soak_temperature) || 0
      rpm = Number(d.rpm) || 0
      ecFan = (d.ec_fan !== null && d.ec_fan !== undefined) ? Math.round(Number(d.ec_fan)) : -1
      cpuFreqMhz = Math.round(Number(d.cpu_freq_mhz) || 0)
      pkgPowerW = Number(d.pkg_power_w) || 0
      if (Array.isArray(d.rapl_w) && d.rapl_w.length >= 2) {
        raplPl1 = Math.round(Number(d.rapl_w[0]) || 0)
        raplPl2 = Math.round(Number(d.rapl_w[1]) || 0)
      } else { raplPl1 = 0; raplPl2 = 0 }
      hasCooling = true
    } catch (e) { hasCooling = false }
  }

  function scanDevNow() {
    if (scanProcess.running) return
    scanningDev = true
    scanBuffer = ""
    scanProcess.command = [root.scanBin]
    scanProcess.running = true
  }

  function runCoolingAction(action) {
    if (["quiet", "balanced", "dynamic", "boost", "cycle"].indexOf(action) === -1) return
    if (coolingProcess.running) return
    coolingSwitching = true
    pendingCoolingMode = action === "cycle" ? "" : action
    coolingProcess.command = [root.coolingBin, action]
    coolingProcess.running = true
  }

  function controlContainer(action, name) {
    var safe = safeContainerName(name)
    if (!safe || (action !== "start" && action !== "stop" && action !== "restart") || ctlProcess.running) return
    busyContainer = safe
    ctlProcess.command = [root.ctlBin, action, safe]
    ctlProcess.running = true
  }

  function openPort(portNum) {
    var p = Math.floor(Number(portNum) || 0)
    if (p < 1 || p > 65535) return
    Quickshell.execDetached(["xdg-open", "http://localhost:" + String(p)])
  }

  function launchBtop() {
    dismiss()
    Quickshell.execDetached(["omarchy-launch-or-focus-tui", "btop"])
  }

  FileView { id: meminfoFile; path: "/proc/meminfo"; preload: false; blockLoading: true; watchChanges: false; printErrors: false; onLoaded: root.parseMeminfo(text()) }
  FileView { id: statFile; path: "/proc/stat"; preload: false; blockLoading: true; watchChanges: false; printErrors: false; onLoaded: root.parseStat(text()) }
  FileView { id: loadavgFile; path: "/proc/loadavg"; preload: false; blockLoading: true; watchChanges: false; printErrors: false; onLoaded: root.parseLoadavg(text()) }
  FileView { id: uptimeFile; path: "/proc/uptime"; preload: false; blockLoading: true; watchChanges: false; printErrors: false; onLoaded: root.parseUptime(text()) }
  FileView { id: coolingFile; path: "/run/msi-cooling/status.json"; preload: false; blockLoading: true; watchChanges: false; printErrors: false; onLoaded: root.parseCooling(text()); onLoadFailed: root.hasCooling = false }

  Process {
    id: scanProcess
    running: false
    stdout: SplitParser {
      splitMarker: ""
      onRead: function(chunk) { root.scanBuffer += chunk }
    }
    onExited: function(exitCode) {
      root.scanningDev = false
      if (exitCode === 0 && root.scanBuffer.trim() !== "") {
        try {
          var d = JSON.parse(root.scanBuffer.trim())
          if (d && typeof d === "object") {
            root.dockerAvailable = d.dockerAvailable === true
            root.runningContainers = Math.max(0, Math.floor(Number(d.runningContainers) || 0))
            root.containers = Array.isArray(d.containers) ? d.containers.slice(0, 10) : []
            root.ports = Array.isArray(d.ports) ? d.ports.slice(0, 10) : []
          }
        } catch (e) {}
      }
      root.scanBuffer = ""
    }
  }

  Process {
    id: coolingProcess
    running: false
    onExited: function() {
      root.coolingSwitching = false
      root.pendingCoolingMode = ""
      coolingRefreshTimer.restart()
    }
  }

  Process {
    id: ctlProcess
    running: false
    onExited: function() {
      root.busyContainer = ""
      root.scanDevNow()
    }
  }

  Timer {
    id: pollTimer
    interval: 1500
    running: false
    repeat: true
    onTriggered: if (root.opened) root.sampleFast()
  }

  Timer {
    id: initialCpuTimer
    interval: 350
    repeat: false
    onTriggered: if (root.opened) statFile.reload()
  }

  Timer {
    id: coolingRefreshTimer
    interval: 450
    repeat: false
    onTriggered: if (root.opened) coolingFile.reload()
  }

  Timer {
    id: unmountTimer
    interval: 260
    repeat: false
    onTriggered: {
      if (!root.opened) {
        root.mounted = false
        root.containers = []
        root.ports = []
        root.hasCpuSample = false
      }
    }
  }

  Loader {
    id: overlayLoader
    active: root.mounted
    source: Qt.resolvedUrl("OverlayView.qml")
    onLoaded: {
      if (item) {
        item.panel = root
        Qt.callLater(function() {
          if (root.opened && item) item.focusInput()
        })
      }
    }
  }
}
