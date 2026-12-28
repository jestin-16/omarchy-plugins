// Extracts and validates YouTube Music URLs and video IDs from MPRIS metadata.
var VIDEO_ID_PATTERN = /^[A-Za-z0-9_-]{6,32}$/

function isYouTubeMusicUrl(url) {
  if (typeof url !== "string" || url.length === 0 || url.length > 4096) return false
  if (/[\x00-\x1f\x7f\\]/.test(url)) return false
  return /^https?:\/\/music\.youtube\.com(?:\/|\?|#|$)/i.test(url)
}

function extractVideoId(url) {
  if (!isYouTubeMusicUrl(url)) return ""

  var match = /^https?:\/\/music\.youtube\.com\/watch\?([^#]*)/i.exec(url)
  if (!match) return ""

  var pairs = match[1].split("&")
  for (var i = 0; i < pairs.length; i++) {
    var part = pairs[i]
    if (part.indexOf("v=") === 0) {
      var candidate = part.slice(2)
      return VIDEO_ID_PATTERN.test(candidate) ? candidate : ""
    }
  }
  return ""
}

function playerUrl(player) {
  if (!player || !player.metadata) return ""
  var url = player.metadata["xesam:url"]
  return typeof url === "string" ? url : ""
}

function isYouTubeMusicPlayer(player) {
  return isYouTubeMusicUrl(playerUrl(player))
}

function videoIdForPlayer(player) {
  return extractVideoId(playerUrl(player))
}

if (typeof module !== "undefined")
  module.exports = { isYouTubeMusicUrl, extractVideoId, playerUrl, isYouTubeMusicPlayer, videoIdForPlayer }
