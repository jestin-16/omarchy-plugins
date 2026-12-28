import QtQuick
import Quickshell.Io
import "YouTubeMusic.js" as YouTubeMusic

Item {
  id: root

  property bool isYouTubeMusic: false
  property string videoId: ""
  property string trackTitle: ""
  property string trackArtist: ""
  property string trackAlbum: ""
  property bool playing: false
  property bool active: false

  readonly property int maxCacheEntries: 16
  readonly property int staleCacheMs: 20000
  readonly property string trackKey: {
    if (videoId !== "") return "id:" + videoId
    if (!isYouTubeMusic || trackTitle === "") return ""
    return "meta:" + trackTitle + "\u001f" + trackArtist + "\u001f" + trackAlbum
  }
  readonly property bool available: isYouTubeMusic && (videoId !== "" || trackTitle !== "")

  property string currentResolvedVideoId: ""
  property bool statusKnown: false
  property bool liked: false
  property bool checking: false
  property bool mutating: false
  readonly property bool busy: mutating
  property string errorCode: ""
  property var likedCache: ({})

  property int requestSeq: 0
  property int activeSeq: 0
  property string activeTrackKey: ""
  property string activeAction: ""
  property bool discarded: false

  signal actionCompleted(bool ok, bool isLiked, string errorCode)

  function _helperPath() {
    return decodeURIComponent(Qt.resolvedUrl("yt_music_like.py").toString().substring(7))
  }

  function _putBounded(mapObj, key, value) {
    if (!key) return mapObj
    var next = Object.assign({}, mapObj)
    if (next[key] !== undefined) delete next[key]
    var keys = Object.keys(next)
    while (keys.length >= maxCacheEntries) {
      delete next[keys[0]]
      keys.shift()
    }
    next[key] = value
    return next
  }

  function _cachedEntry() {
    if (videoId && likedCache["id:" + videoId]) return likedCache["id:" + videoId]
    if (trackKey && likedCache[trackKey]) return likedCache[trackKey]
    return null
  }

  function _cacheFresh(entry) {
    return !!(entry && (Date.now() - entry.ts) <= staleCacheMs)
  }

  function _syncCachedState() {
    var entry = _cachedEntry()
    if (entry) {
      liked = !!entry.liked
      statusKnown = true
    } else {
      liked = false
      statusKnown = false
    }
  }

  function _cancelStatusRequest() {
    prefetchTimer.stop()
    if (runner.running && activeAction === "status") {
      discarded = true
      checking = false
      runner.signal(9)
    }
  }

  function _launch(action) {
    if (!available || !trackKey) return
    var vid = videoId || currentResolvedVideoId
    var cmd
    if (vid && YouTubeMusic.VIDEO_ID_PATTERN.test(vid)) {
      cmd = ["/usr/bin/python3", "-I", _helperPath(), action, vid]
    } else if (trackTitle !== "") {
      cmd = ["/usr/bin/python3", "-I", _helperPath(), action + "-by-meta", trackTitle, trackArtist, trackAlbum]
    } else {
      return
    }

    if (runner.running) {
      if (action === "status" && activeAction === "status" && activeTrackKey === trackKey && !discarded)
        return
      discarded = true
      runner.signal(9)
    }
    requestSeq += 1
    activeSeq = requestSeq
    activeTrackKey = trackKey
    activeAction = action
    discarded = false
    checking = (action === "status")
    mutating = (action === "like" || action === "unlike")
    runner.command = cmd
    runner.running = true
    deadline.restart()
  }

  function toggleLike() {
    if (!available || mutating) return
    prefetchTimer.stop()
    errorCode = ""
    _launch(liked ? "unlike" : "like")
  }

  onTrackKeyChanged: {
    _cancelStatusRequest()
    currentResolvedVideoId = ""
    errorCode = ""
    _syncCachedState()
    if (!available || mutating) return
    if (active) {
      var entry = _cachedEntry()
      if (!_cacheFresh(entry)) _launch("status")
    } else if (playing && !statusKnown) {
      prefetchTimer.restart()
    }
  }

  onPlayingChanged: {
    if (playing && available && !active && !statusKnown && !checking && !mutating)
      prefetchTimer.restart()
  }

  onActiveChanged: {
    if (active) {
      prefetchTimer.stop()
      _syncCachedState()
      if (available && !mutating) {
        var entry = _cachedEntry()
        if (!_cacheFresh(entry)) _launch("status")
      }
    } else {
      _cancelStatusRequest()
    }
  }

  Timer {
    id: prefetchTimer
    interval: 450
    repeat: false
    onTriggered: {
      if (root.available && !root.mutating && !runner.running && !root.statusKnown)
        root._launch("status")
    }
  }

  Timer {
    id: deadline
    interval: 15000
    repeat: false
    onTriggered: {
      root.discarded = true
      var wasMutating = root.mutating
      root.checking = false
      root.mutating = false
      if (runner.running) runner.signal(9)
      if (wasMutating) {
        root.errorCode = "timeout"
        root.actionCompleted(false, root.liked, root.errorCode)
      }
    }
  }

  Process {
    id: runner
    stdout: StdioCollector {
      id: collector
      onStreamFinished: {
        if (root.discarded || root.activeSeq !== root.requestSeq) return
        var parsed = null
        try {
          if (text && text.length <= 65536) parsed = JSON.parse(text)
        } catch (e) {
          parsed = null
        }
        if (!parsed || typeof parsed !== "object") {
          if (root.activeAction !== "status") {
            root.errorCode = "request_failed"
            root.actionCompleted(false, root.liked, root.errorCode)
          }
          return
        }

        if (parsed.ok === true) {
          var nextLiked = !!parsed.liked
          var resolvedVid = typeof parsed.videoId === "string" ? parsed.videoId : ""
          var entry = { liked: nextLiked, ts: Date.now() }
          var nextCache = root.likedCache
          if (resolvedVid) nextCache = root._putBounded(nextCache, "id:" + resolvedVid, entry)
          if (root.activeTrackKey) nextCache = root._putBounded(nextCache, root.activeTrackKey, entry)
          root.likedCache = nextCache

          if (root.activeTrackKey === root.trackKey) {
            if (resolvedVid) root.currentResolvedVideoId = resolvedVid
            root.liked = nextLiked
            root.statusKnown = true
            root.errorCode = ""
          }
          if (root.activeAction === "like" || root.activeAction === "unlike")
            root.actionCompleted(true, nextLiked, "")
        } else {
          var err = typeof parsed.error === "string" ? parsed.error : "request_failed"
          if (root.activeTrackKey === root.trackKey) root.errorCode = err
          if (root.activeAction === "like" || root.activeAction === "unlike")
            root.actionCompleted(false, root.liked, err)
        }
      }
    }

    onExited: function(exitCode, exitStatus) {
      deadline.stop()
      var wasMutating = root.mutating
      var wasCancelled = root.discarded
      root.checking = false
      root.mutating = false
      if (exitCode !== 0 && !wasCancelled && wasMutating && !collector.text) {
        root.errorCode = "request_failed"
        root.actionCompleted(false, root.liked, root.errorCode)
      }
      if (!runner.running && root.active && root.available && root.activeTrackKey !== root.trackKey)
        root._launch("status")
    }
  }
}
