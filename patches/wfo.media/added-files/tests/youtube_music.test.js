const assert = require("node:assert/strict")
const { test } = require("node:test")
const { isYouTubeMusicUrl, extractVideoId, playerUrl, isYouTubeMusicPlayer, videoIdForPlayer } = require("../YouTubeMusic.js")

test("detects music.youtube.com URLs even when SPA path has no ?v=", () => {
  assert.equal(isYouTubeMusicUrl("https://music.youtube.com/"), true)
  assert.equal(isYouTubeMusicUrl("https://music.youtube.com/playlist?list=LM"), true)
  assert.equal(isYouTubeMusicUrl("https://music.youtube.com/watch?v=WKZO-CWeOVA"), true)
  assert.equal(isYouTubeMusicUrl("https://www.youtube.com/watch?v=WKZO-CWeOVA"), false)
  assert.equal(isYouTubeMusicUrl("https://music.youtube.com.evil.example/"), false)
  assert.equal(isYouTubeMusicPlayer({ metadata: { "xesam:url": "https://music.youtube.com/" } }), true)
})

test("extracts video ID from music.youtube.com watch URLs", () => {
  assert.equal(
    extractVideoId("https://music.youtube.com/watch?v=WKZO-CWeOVA&list=RDAMVMIJnjYpgSfjQ"),
    "WKZO-CWeOVA"
  )
  assert.equal(
    extractVideoId("https://music.youtube.com/watch?list=PL123&v=AOz9V0NhJe8#t=10"),
    "AOz9V0NhJe8"
  )
  assert.equal(
    extractVideoId("HTTPS://MUSIC.YOUTUBE.COM/watch?v=abc_123-XYZ"),
    "abc_123-XYZ"
  )
})

test("ignores non-yt-music URLs and malformed inputs", () => {
  for (const url of [
    "",
    null,
    undefined,
    42,
    "https://www.youtube.com/watch?v=WKZO-CWeOVA",
    "https://youtu.be/WKZO-CWeOVA",
    "https://music.youtube.com/playlist?list=LM",
    "https://music.youtube.com/watch?v=bad!id",
    "https://music.youtube.com/watch?v=short",
    "https://music.youtube.com/watch?v=WKZO-CWeOVA\n",
    "https://music.youtube.com.evil.example/watch?v=WKZO-CWeOVA",
  ]) {
    assert.equal(extractVideoId(url), "", String(url))
  }
})

test("reads xesam:url safely from MPRIS player metadata", () => {
  assert.equal(playerUrl(null), "")
  assert.equal(playerUrl({}), "")
  assert.equal(playerUrl({ metadata: { "xesam:url": 123 } }), "")
  assert.equal(
    videoIdForPlayer({ metadata: { "xesam:url": "https://music.youtube.com/watch?v=WKZO-CWeOVA" } }),
    "WKZO-CWeOVA"
  )
  assert.equal(
    videoIdForPlayer({ metadata: { "xesam:url": "https://open.spotify.com/track/123" } }),
    ""
  )
})
