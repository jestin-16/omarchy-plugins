// An ISO 3166-1 alpha-2 code, upper-cased.
function countryCode(value) {
  var code = String(value || "").replace(/^\s+|\s+$/g, "").toUpperCase()
  return /^[A-Z]{2}$/.test(code) ? code : ""
}

function cleanPlainText(value, maxLen) {
  var text = String(value === undefined || value === null ? "" : value)
    .replace(/[\u0000-\u001F\u007F]/g, " ")
    .replace(/\s+/g, " ")
    .replace(/^\s+|\s+$/g, "")
  var cap = typeof maxLen === "number" && maxLen > 0 ? maxLen : 120
  if (text.length > cap) text = text.slice(0, cap - 1).replace(/\s+$/, "") + "…"
  return text
}

function neutralizeMarkup(value) {
  return cleanPlainText(value, 300).replace(/[<>]/g, "")
}

function validCoordinate(lat, lon) {
  return !isNaN(lat) && !isNaN(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
}

function parseDmsPart(part, expectedAxes) {
  var m = String(part || "").match(/^\s*(\d+(?:\.\d+)?)\s*[°º]\s*(?:(\d+(?:\.\d+)?)\s*['′’]\s*)?(?:(\d+(?:\.\d+)?)\s*(?:"|″|”|'')\s*)?([NSEW])\s*$/i)
  if (!m) return null
  var deg = parseFloat(m[1])
  var min = m[2] !== undefined ? parseFloat(m[2]) : 0
  var sec = m[3] !== undefined ? parseFloat(m[3]) : 0
  var dir = m[4].toUpperCase()
  if (expectedAxes.indexOf(dir) === -1) return null
  if (isNaN(deg) || isNaN(min) || isNaN(sec) || min >= 60 || sec >= 60) return null
  var dec = deg + (min / 60) + (sec / 3600)
  if (dir === "S" || dir === "W") dec = -dec
  return Math.round(dec * 1000000) / 1000000
}

function formatDmsAxis(value, posDir, negDir) {
  var dir = value >= 0 ? posDir : negDir
  var abs = Math.abs(value)
  var deg = Math.floor(abs)
  var minFloat = (abs - deg) * 60
  var min = Math.floor(minFloat)
  var sec = Math.round((minFloat - min) * 600) / 10
  if (sec >= 60) { sec = 0; min += 1 }
  if (min >= 60) { min = 0; deg += 1 }
  return deg + "°" + (min < 10 ? "0" : "") + min + "'" + (sec < 10 ? "0" : "") + sec.toFixed(1) + "\"" + dir
}

function formatDms(latitude, longitude) {
  var lat = parseFloat(String(latitude))
  var lon = parseFloat(String(longitude))
  if (!validCoordinate(lat, lon)) return ""
  return formatDmsAxis(lat, "N", "S") + " " + formatDmsAxis(lon, "E", "W")
}

// Parses either DMS ("9°58'54.7\"N 77°03'11.6\"E") or decimal ("9.981861, 77.053222").
function parseCoordinates(input) {
  var raw = cleanPlainText(input, 120)
  if (!raw) return null

  var dmsMatch = raw.match(/^(.+?[NS])\s*[,;\s]\s*(.+?[EW])$/i)
  if (dmsMatch) {
    var dmsLat = parseDmsPart(dmsMatch[1], "NS")
    var dmsLon = parseDmsPart(dmsMatch[2], "EW")
    if (dmsLat !== null && dmsLon !== null && validCoordinate(dmsLat, dmsLon)) {
      return { latitude: dmsLat, longitude: dmsLon, dms: formatDms(dmsLat, dmsLon) }
    }
  }

  var decMatch = raw.match(/^(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)$/)
  if (decMatch) {
    var lat = parseFloat(decMatch[1])
    var lon = parseFloat(decMatch[2])
    if (validCoordinate(lat, lon)) {
      lat = Math.round(lat * 1000000) / 1000000
      lon = Math.round(lon * 1000000) / 1000000
      return { latitude: lat, longitude: lon, dms: formatDms(lat, lon) }
    }
  }
  return null
}

function parseLocationFile(raw) {
  var unset = { name: "", latitude: null, longitude: null, country: "" }
  try {
    var data = JSON.parse(String(raw || ""))
    if (!data || typeof data !== "object") return unset
    var latitude = parseFloat(data.latitude)
    var longitude = parseFloat(data.longitude)
    var hasCoordinates = validCoordinate(latitude, longitude)
    return {
      name: typeof data.name === "string" ? cleanPlainText(data.name, 80) : "",
      latitude: hasCoordinates ? latitude : null,
      longitude: hasCoordinates ? longitude : null,
      country: countryCode(data.country)
    }
  } catch (e) {
    return unset
  }
}

function isAutoLocation(state) {
  var s = state || {}
  return String(s.name || "") === "" && (s.latitude === null || s.latitude === undefined)
}

function effectiveLocation(configured, detected) {
  return isAutoLocation(configured) && detected ? detected : configured
}

function wttrLocationQuery(location, latitude, longitude) {
  var lat = parseFloat(String(latitude))
  var lon = parseFloat(String(longitude))
  if (validCoordinate(lat, lon)) return lat + "," + lon
  var name = cleanPlainText(location, 80)
  return name === "" ? "" : encodeURIComponent(name)
}

function parseGeocodingResults(raw) {
  try {
    var data = JSON.parse(String(raw || "{}"))
    var results = data.results
    if (!results || !results.length) return []
    var out = []
    for (var i = 0; i < results.length && out.length < 5; i++) {
      var r = results[i]
      if (!r || !r.name || r.latitude === undefined || r.longitude === undefined) continue
      var lat = parseFloat(r.latitude)
      var lon = parseFloat(r.longitude)
      if (!validCoordinate(lat, lon)) continue
      var region = [r.admin1, r.country].filter(function(p) { return !!p }).map(function(p) { return cleanPlainText(p, 60) }).join(", ")
      out.push({
        name: cleanPlainText(r.name, 80),
        description: region,
        latitude: Math.round(lat * 1000000) / 1000000,
        longitude: Math.round(lon * 1000000) / 1000000,
        country: countryCode(r.country_code)
      })
    }
    return out
  } catch (e) {
    return []
  }
}

function nominatimAddressSummary(r) {
  var addr = (r && r.address && typeof r.address === "object") ? r.address : {}
  var primary = cleanPlainText(
    addr.village || addr.town || addr.city || addr.suburb || addr.hamlet || addr.municipality || addr.county || (r ? r.name : "") || "",
    80
  )
  var regionParts = []
  var candidates = [addr.state_district, addr.state, addr.country]
  for (var i = 0; i < candidates.length; i++) {
    var val = cleanPlainText(candidates[i] || "", 60)
    if (!val || val.toLowerCase() === primary.toLowerCase()) continue
    if (regionParts.indexOf(val) === -1) regionParts.push(val)
  }
  return {
    name: primary || cleanPlainText(addr.state || addr.country || "", 80),
    description: regionParts.join(", "),
    country: countryCode(addr.country_code)
  }
}

function parseNominatimPlace(raw, fallbackLat, fallbackLon) {
  try {
    var r = JSON.parse(String(raw || "{}"))
    if (!r || typeof r !== "object" || r.error) return null
    var lat = parseFloat(r.lat !== undefined ? r.lat : fallbackLat)
    var lon = parseFloat(r.lon !== undefined ? r.lon : fallbackLon)
    if (!validCoordinate(lat, lon)) return null
    lat = Math.round(lat * 1000000) / 1000000
    lon = Math.round(lon * 1000000) / 1000000
    var summary = nominatimAddressSummary(r)
    return {
      name: summary.name || formatDms(lat, lon),
      description: summary.description,
      country: summary.country,
      latitude: lat,
      longitude: lon
    }
  } catch (e) {
    return null
  }
}

function parseNominatimSearchResults(raw) {
  try {
    var list = JSON.parse(String(raw || "[]"))
    if (!Array.isArray(list)) return []
    var out = []
    for (var i = 0; i < list.length && out.length < 5; i++) {
      var r = list[i]
      if (!r || typeof r !== "object") continue
      var lat = parseFloat(r.lat)
      var lon = parseFloat(r.lon)
      if (!validCoordinate(lat, lon)) continue
      var summary = nominatimAddressSummary(r)
      if (!summary.name) continue
      out.push({
        name: summary.name,
        description: summary.description,
        latitude: Math.round(lat * 1000000) / 1000000,
        longitude: Math.round(lon * 1000000) / 1000000,
        country: summary.country
      })
    }
    return out
  } catch (e) {
    return []
  }
}

function makeLocationId(loc, existingIds) {
  var used = existingIds || ({})
  var base = cleanPlainText((loc && loc.name) || "place", 32)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "place"
  if (!used[base]) return base
  var n = 2
  while (used[base + "-" + n]) n++
  return base + "-" + n
}

function normalizeLocationEntry(entry, existingIds) {
  if (!entry || typeof entry !== "object") return null
  var name = cleanPlainText(entry.name || "", 80)
  var lat = entry.latitude !== undefined && entry.latitude !== null ? parseFloat(String(entry.latitude)) : NaN
  var lon = entry.longitude !== undefined && entry.longitude !== null ? parseFloat(String(entry.longitude)) : NaN
  var hasCoords = validCoordinate(lat, lon)
  if (!name && !hasCoords) return null
  if (hasCoords) {
    lat = Math.round(lat * 1000000) / 1000000
    lon = Math.round(lon * 1000000) / 1000000
  }
  var id = cleanPlainText(entry.id || "", 48).replace(/[^a-zA-Z0-9_-]/g, "")
  if (!id || (existingIds && existingIds[id])) {
    id = makeLocationId({ name: name || "location" }, existingIds)
  }
  if (existingIds) existingIds[id] = true

  return {
    id: id,
    name: name || formatDms(lat, lon),
    isHome: entry.isHome === true,
    latitude: hasCoords ? lat : null,
    longitude: hasCoords ? lon : null,
    country: countryCode(entry.country)
  }
}

function serializeLocationEntry(entry) {
  var norm = normalizeLocationEntry(entry, null)
  if (!norm) return null
  var out = { id: norm.id, name: norm.name }
  if (norm.isHome) out.isHome = true
  if (norm.latitude !== null && norm.longitude !== null) {
    out.latitude = norm.latitude
    out.longitude = norm.longitude
  }
  if (norm.country) out.country = norm.country
  return out
}

function parseLocationsList(settingsLocations, fallbackState) {
  var out = []
  var usedIds = ({})
  if (Array.isArray(settingsLocations)) {
    for (var i = 0; i < settingsLocations.length && out.length < 15; i++) {
      var item = normalizeLocationEntry(settingsLocations[i], usedIds)
      if (item) out.push(item)
    }
  }
  if (out.length === 0 && fallbackState && (fallbackState.name || fallbackState.latitude !== null)) {
    var fb = normalizeLocationEntry({
      name: fallbackState.name || "",
      latitude: fallbackState.latitude,
      longitude: fallbackState.longitude,
      country: fallbackState.country || "",
      isHome: true
    }, usedIds)
    if (fb) out.push(fb)
  }
  return out
}

function serializeLocationsList(list) {
  var out = []
  if (!Array.isArray(list)) return out
  for (var i = 0; i < list.length && out.length < 15; i++) {
    var item = serializeLocationEntry(list[i])
    if (item) out.push(item)
  }
  return out
}

function findMatchingLocationIndex(list, candidate) {
  if (!Array.isArray(list) || !candidate) return -1
  for (var i = 0; i < list.length; i++) {
    var item = list[i]
    if (candidate.id && item.id === candidate.id) return i
    if (candidate.latitude !== null && candidate.latitude !== undefined
        && item.latitude !== null && item.latitude !== undefined
        && Math.abs(item.latitude - candidate.latitude) < 0.001
        && Math.abs(item.longitude - candidate.longitude) < 0.001) {
      return i
    }
    if (candidate.name && item.name && item.name.toLowerCase() === candidate.name.toLowerCase()) {
      return i
    }
  }
  return -1
}

function setHomeLocation(list, homeIndex) {
  if (!Array.isArray(list) || homeIndex < 0 || homeIndex >= list.length) return list || []
  var out = []
  for (var i = 0; i < list.length; i++) {
    out.push({
      id: list[i].id,
      name: list[i].name,
      isHome: i === homeIndex,
      latitude: list[i].latitude,
      longitude: list[i].longitude,
      country: list[i].country
    })
  }
  return out
}

function upsertLocation(list, candidate, makeHome) {
  var next = Array.isArray(list) ? list.slice() : []
  var usedIds = ({})
  for (var i = 0; i < next.length; i++) usedIds[next[i].id] = true

  var existingIdx = findMatchingLocationIndex(next, candidate)
  if (existingIdx >= 0) {
    var prev = next[existingIdx]
    next[existingIdx] = normalizeLocationEntry({
      id: prev.id,
      name: candidate.name || prev.name,
      isHome: makeHome ? true : prev.isHome,
      latitude: candidate.latitude !== null && candidate.latitude !== undefined ? candidate.latitude : prev.latitude,
      longitude: candidate.longitude !== null && candidate.longitude !== undefined ? candidate.longitude : prev.longitude,
      country: candidate.country || prev.country
    }, null)
    if (makeHome) next = setHomeLocation(next, existingIdx)
    return { list: next, index: existingIdx }
  }

  if (next.length >= 15) return { list: next, index: next.length - 1 }
  var created = normalizeLocationEntry({
    id: candidate.id || "",
    name: candidate.name,
    isHome: makeHome === true || next.length === 0,
    latitude: candidate.latitude,
    longitude: candidate.longitude,
    country: candidate.country
  }, usedIds)
  if (!created) return { list: next, index: 0 }
  next.push(created)
  var idx = next.length - 1
  if (created.isHome) next = setHomeLocation(next, idx)
  return { list: next, index: idx }
}

function removeLocationAt(list, removeIndex) {
  if (!Array.isArray(list) || list.length <= 1) return { list: list || [], activeIndex: 0 }
  if (removeIndex < 0 || removeIndex >= list.length) return { list: list, activeIndex: 0 }
  var out = []
  for (var i = 0; i < list.length; i++) {
    if (i !== removeIndex) out.push(Object.assign({}, list[i]))
  }
  var hasHome = false
  for (var j = 0; j < out.length; j++) if (out[j].isHome) hasHome = true
  if (!hasHome && out.length > 0) out[0].isHome = true
  return { list: out, activeIndex: Math.min(removeIndex, out.length - 1) }
}

function locationCommit(text, suggestions, selectedIndex) {
  var name = cleanPlainText(text, 80)
  if (name === "") return { name: "", latitude: null, longitude: null, country: "" }

  var choices = suggestions || []
  var index = Math.max(0, Math.min(parseInt(selectedIndex, 10) || 0, choices.length - 1))
  var suggestion = choices[index]
  if (suggestion) return suggestion

  var coords = parseCoordinates(name)
  if (coords) {
    return {
      name: coords.dms,
      latitude: coords.latitude,
      longitude: coords.longitude,
      country: "",
      needsLookup: true
    }
  }
  return { name: name, latitude: null, longitude: null, country: "" }
}

function isFutureForecastDate(dateString, todayString) {
  if (!dateString) return false
  return String(dateString).slice(0, 10) > String(todayString || "")
}

function roundedTemp(value) {
  if (value === undefined || value === null || value === "") return ""
  var n = parseFloat(String(value))
  return isNaN(n) ? "" : String(Math.round(n))
}

function celsiusToFahrenheit(value) {
  if (value === undefined || value === null || value === "") return ""
  var n = parseFloat(String(value))
  return isNaN(n) ? "" : (n * 9 / 5) + 32
}

function displayNumber(fmt) {
  return typeof fmt === "function" ? fmt : function(v, d) { return d === undefined ? String(v) : Number(v).toFixed(d) }
}

function formatTemp(value, useImperial, fmt) {
  if (value === undefined || value === null || value === "") return ""
  return displayNumber(fmt)(value) + "°" + (useImperial ? "F" : "C")
}

function normalizedUnit(value) {
  return String(value || "").replace(/^\s+|\s+$/g, "").toLowerCase()
}

function localeUsesImperial(localeName) {
  var name = String(localeName || "").replace(".", "_")
  return /^[a-z]{2,3}[_-](US|LR|MM)($|[_.-])/i.test(name) || /^my($|[_.-])/i.test(name)
}

function countryUsesImperial(countryName) {
  var country = String(countryName || "")
    .replace(/^\s+|\s+$/g, "")
    .replace(/[._-]+/g, " ")
    .toLowerCase()
  if (!country) return null
  if (country === "us" || country === "usa" || country === "united states" || country === "united states of america") return true
  if (country === "liberia" || country === "lr" || country === "myanmar" || country === "mm" || country === "burma") return true
  return false
}

function measurementLocale(lcAll, lcMeasurement, fallbackLocale) {
  return String(lcAll || lcMeasurement || fallbackLocale || "").replace(/^\s+|\s+$/g, "")
}

function shouldUseImperial(unitOverride, localeName, countryName) {
  var unit = normalizedUnit(unitOverride)
  if (unit === "imperial") return true
  if (unit === "metric") return false
  var countryPreference = countryUsesImperial(countryName)
  if (countryPreference !== null) return countryPreference
  return localeUsesImperial(localeName)
}

function dayName(dateString, formatter) {
  if (!dateString) return ""
  var d = new Date(dateString + "T12:00:00")
  if (isNaN(d.getTime())) return ""
  if (formatter) return formatter(d)
  return ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][d.getDay()]
}

function openMeteoForecastDays(dailyForecastReport, todayString) {
  var daily = dailyForecastReport && dailyForecastReport.daily ? dailyForecastReport.daily : null
  if (!daily || !daily.time) return []
  var result = []
  for (var i = 0; i < daily.time.length && result.length < 3; ++i) {
    var date = daily.time[i]
    if (!isFutureForecastDate(date, todayString)) continue
    var maxC = daily.temperature_2m_max ? daily.temperature_2m_max[i] : ""
    var minC = daily.temperature_2m_min ? daily.temperature_2m_min[i] : ""
    result.push({
      date: date,
      maxtempC: roundedTemp(maxC),
      mintempC: roundedTemp(minC),
      maxtempF: roundedTemp(celsiusToFahrenheit(maxC)),
      mintempF: roundedTemp(celsiusToFahrenheit(minC)),
      icon: iconForOpenMeteoCode(daily.weather_code ? daily.weather_code[i] : 3, false)
    })
  }
  return result
}

function openMeteoCurrentCondition(dailyForecastReport) {
  var current = dailyForecastReport && dailyForecastReport.current ? dailyForecastReport.current : null
  if (!current || current.temperature_2m === undefined || current.temperature_2m === null) return null
  return {
    temp_C: roundedTemp(current.temperature_2m),
    temp_F: roundedTemp(celsiusToFahrenheit(current.temperature_2m)),
    FeelsLikeC: roundedTemp(current.apparent_temperature),
    FeelsLikeF: roundedTemp(celsiusToFahrenheit(current.apparent_temperature)),
    windspeedKmph: roundedTemp(current.wind_speed_10m),
    windspeedMiles: roundedTemp(current.wind_speed_10m * 0.621371),
    humidity: roundedTemp(current.relative_humidity_2m),
    openMeteoWeatherCode: current.weather_code,
    isDay: current.is_day
  }
}

function compactWttrCurrent(c) {
  if (!c || typeof c !== "object") return null
  return {
    temp_C: roundedTemp(c.temp_C),
    temp_F: roundedTemp(c.temp_F),
    FeelsLikeC: roundedTemp(c.FeelsLikeC),
    FeelsLikeF: roundedTemp(c.FeelsLikeF),
    windspeedKmph: roundedTemp(c.windspeedKmph),
    windspeedMiles: roundedTemp(c.windspeedMiles),
    humidity: roundedTemp(c.humidity),
    weatherCode: c.weatherCode
  }
}

function compactWttrForecast(report, todayString) {
  var days = report && report.weather ? report.weather : []
  var result = []
  for (var i = 0; i < days.length && result.length < 3; ++i) {
    var d = days[i]
    if (!isFutureForecastDate(d.date, todayString)) continue
    result.push({
      date: d.date,
      maxtempC: roundedTemp(d.maxtempC),
      mintempC: roundedTemp(d.mintempC),
      maxtempF: roundedTemp(d.maxtempF),
      mintempF: roundedTemp(d.mintempF),
      icon: dayIcon(d)
    })
  }
  return result
}

// Extracts only the fields needed for rendering so raw API payloads (like
// wttr.in's ~80KB hourly JSON) are never retained in memory.
function compactOpenMeteoSnapshot(parsed, todayString, fallbackLabel) {
  var cur = openMeteoCurrentCondition(parsed)
  return {
    current: cur,
    forecastDays: openMeteoForecastDays(parsed, todayString),
    label: currentIcon(cur, fallbackLabel),
    country: "",
    fetchedAt: Date.now()
  }
}

function compactWttrSnapshot(parsed, todayString, fallbackLabel) {
  var rawCur = parsed && parsed.current_condition && parsed.current_condition[0] ? parsed.current_condition[0] : null
  var cur = compactWttrCurrent(rawCur)
  var area = parsed && parsed.nearest_area && parsed.nearest_area[0] ? parsed.nearest_area[0] : null
  var areaLat = area ? parseFloat(String(area.latitude || "")) : NaN
  var areaLon = area ? parseFloat(String(area.longitude || "")) : NaN
  return {
    current: cur,
    forecastDays: compactWttrForecast(parsed, todayString),
    label: currentIcon(cur, fallbackLabel),
    country: area && area.country && area.country[0] ? cleanPlainText(area.country[0].value, 60) : "",
    areaName: area && area.areaName && area.areaName[0] ? cleanPlainText(area.areaName[0].value, 80) : "",
    areaLat: validCoordinate(areaLat, areaLon) ? areaLat : null,
    areaLon: validCoordinate(areaLat, areaLon) ? areaLon : null,
    fetchedAt: Date.now()
  }
}

function currentIcon(current, fallback) {
  if (!current) return fallback || ""
  if (current.openMeteoWeatherCode !== undefined && current.openMeteoWeatherCode !== null)
    return iconForOpenMeteoCode(current.openMeteoWeatherCode, Number(current.isDay) === 0)
  if (current.weatherCode !== undefined && current.weatherCode !== null)
    return iconForCode(current.weatherCode, false)
  return fallback || ""
}

function bareTempForDay(day, kind, useImperial, fmt) {
  if (!day) return ""
  var v = useImperial
    ? (kind === "max" ? day.maxtempF : day.mintempF)
    : (kind === "max" ? day.maxtempC : day.mintempC)
  if (v === undefined || v === null || v === "") return ""
  return displayNumber(fmt)(v) + "°"
}

function dayIcon(day) {
  if (!day) return ""
  if (day.icon) return day.icon
  if (day.openMeteoWeatherCode !== undefined && day.openMeteoWeatherCode !== null)
    return iconForOpenMeteoCode(day.openMeteoWeatherCode)
  if (!day.hourly || day.hourly.length === 0) return ""
  var best = day.hourly[0]
  var bestDist = 9999
  for (var i = 0; i < day.hourly.length; ++i) {
    var t = parseInt(String(day.hourly[i].time || "0"), 10)
    var dist = Math.abs(t - 1200)
    if (dist < bestDist) { bestDist = dist; best = day.hourly[i] }
  }
  return iconForCode(best.weatherCode, false)
}

function iconForOpenMeteoCode(code, night) {
  var c = parseInt(String(code || "0"), 10)
  if (c === 0) return iconForCode(113, night)
  if (c === 1 || c === 2) return iconForCode(116, night)
  if (c === 3) return iconForCode(119, night)
  if (c === 45 || c === 48) return iconForCode(143, night)
  if (c === 51 || c === 53 || c === 55 || c === 56 || c === 57 || c === 61) return iconForCode(266, night)
  if (c === 63 || c === 65 || c === 66 || c === 67 || c === 80 || c === 81 || c === 82) return iconForCode(308, night)
  if (c === 71 || c === 73 || c === 75 || c === 77 || c === 85 || c === 86) return iconForCode(338, night)
  if (c === 95 || c === 96 || c === 99) return iconForCode(389, night)
  return iconForCode(119, night)
}

function iconForCode(code, night) {
  var c = parseInt(String(code || "0"), 10)
  switch (c) {
    case 113: return night ? "" : ""
    case 116: return night ? "" : ""
    case 119: case 122: return ""
    case 143: case 248: case 260: return night ? "\ue346" : "\ue313"
    case 176: case 263: case 353: return night ? "" : ""
    case 179: case 227: case 230: case 323: case 326: case 368: return night ? "" : ""
    case 182: case 185: case 281: case 284: case 311: case 314:
    case 317: case 320: case 350: case 362: case 365: case 374: case 377: return ""
    case 200: case 386: case 389: case 392: case 395: return ""
    case 266: case 293: case 296: case 299: case 302: case 305: case 308: case 356: case 359: return ""
    case 329: case 332: case 335: case 338: case 371: return ""
    default: return ""
  }
}

if (typeof module !== "undefined") {
  module.exports = {
    countryCode: countryCode,
    cleanPlainText: cleanPlainText,
    neutralizeMarkup: neutralizeMarkup,
    validCoordinate: validCoordinate,
    parseCoordinates: parseCoordinates,
    formatDms: formatDms,
    parseLocationFile: parseLocationFile,
    isAutoLocation: isAutoLocation,
    effectiveLocation: effectiveLocation,
    wttrLocationQuery: wttrLocationQuery,
    parseGeocodingResults: parseGeocodingResults,
    parseNominatimPlace: parseNominatimPlace,
    parseNominatimSearchResults: parseNominatimSearchResults,
    makeLocationId: makeLocationId,
    normalizeLocationEntry: normalizeLocationEntry,
    serializeLocationEntry: serializeLocationEntry,
    parseLocationsList: parseLocationsList,
    serializeLocationsList: serializeLocationsList,
    findMatchingLocationIndex: findMatchingLocationIndex,
    upsertLocation: upsertLocation,
    setHomeLocation: setHomeLocation,
    removeLocationAt: removeLocationAt,
    locationCommit: locationCommit,
    isFutureForecastDate: isFutureForecastDate,
    roundedTemp: roundedTemp,
    celsiusToFahrenheit: celsiusToFahrenheit,
    formatTemp: formatTemp,
    normalizedUnit: normalizedUnit,
    localeUsesImperial: localeUsesImperial,
    countryUsesImperial: countryUsesImperial,
    measurementLocale: measurementLocale,
    shouldUseImperial: shouldUseImperial,
    dayName: dayName,
    openMeteoForecastDays: openMeteoForecastDays,
    openMeteoCurrentCondition: openMeteoCurrentCondition,
    compactOpenMeteoSnapshot: compactOpenMeteoSnapshot,
    compactWttrSnapshot: compactWttrSnapshot,
    currentIcon: currentIcon,
    bareTempForDay: bareTempForDay,
    dayIcon: dayIcon,
    iconForOpenMeteoCode: iconForOpenMeteoCode,
    iconForCode: iconForCode
  }
}
