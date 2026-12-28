const assert = require("assert");
const Model = require("./Model.js");

// 1. DMS and decimal coordinate parsing for user's Home coordinates
const dmsParsed = Model.parseCoordinates('9°58\'54.7"N 77°03\'11.6"E');
assert(dmsParsed, "Should parse DMS coordinates");
assert(Math.abs(dmsParsed.latitude - 9.981861) < 0.00001, "Latitude should match 9.981861");
assert(Math.abs(dmsParsed.longitude - 77.053222) < 0.00001, "Longitude should match 77.053222");
assert.strictEqual(dmsParsed.dms, '9°58\'54.7"N 77°03\'11.6"E');

const decParsed = Model.parseCoordinates("9.981861, 77.053222");
assert(decParsed, "Should parse decimal coordinates");
assert.strictEqual(decParsed.latitude, 9.981861);
assert.strictEqual(decParsed.longitude, 77.053222);

assert.strictEqual(Model.parseCoordinates("95.0, 77.0"), null, "Out-of-range latitude must fail");
assert.strictEqual(Model.parseCoordinates("10.0, 190.0"), null, "Out-of-range longitude must fail");

// 2. Markup neutralization & bounded plain text for dynamic notification/UI sinks
const malicious = '<img src="https://example.invalid/tracker">Hello\n\t<b>World</b>';
const neutralized = Model.neutralizeMarkup(malicious);
assert(!neutralized.includes("<") && !neutralized.includes(">"), "Angle brackets must be stripped");
assert(!neutralized.includes("\n"), "Control/newline chars must be collapsed");

const longText = "word ".repeat(100);
assert(Model.cleanPlainText(longText, 120).length <= 120, "cleanPlainText must respect maxLen");

// 3. Nominatim reverse geocoding parsing
const nomJson = JSON.stringify({
  lat: "9.9817330",
  lon: "77.0532203",
  address: {
    neighbourhood: "Kuthupara",
    village: "Ellakkal",
    county: "Devikulam",
    state_district: "Idukki",
    state: "Kerala",
    country: "India",
    country_code: "in"
  }
});
const parsedNom = Model.parseNominatimPlace(nomJson, 0, 0);
assert.strictEqual(parsedNom.name, "Ellakkal");
assert.strictEqual(parsedNom.description, "Idukki, Kerala, India");
assert.strictEqual(parsedNom.country, "IN");

// 4. Compact snapshot extraction drops heavy raw hourly arrays
const snapOm = Model.compactOpenMeteoSnapshot({
  current: {
    temperature_2m: 25.4,
    apparent_temperature: 27.1,
    relative_humidity_2m: 54,
    wind_speed_10m: 6.2,
    weather_code: 0,
    is_day: 1
  },
  daily: {
    time: ["2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21"],
    temperature_2m_max: [28, 29, 28, 29],
    temperature_2m_min: [16, 16, 16, 17],
    weather_code: [0, 3, 2, 2]
  }
}, "2026-12-18", "");
assert.strictEqual(snapOm.current.temp_C, "25");
assert.strictEqual(snapOm.forecastDays.length, 3);
assert.strictEqual(snapOm.forecastDays[0].date, "2026-12-19");

// 5. Multi-location list management & minimal serialization
let list = Model.parseLocationsList([
  { id: "ellakkal-home", name: "Ellakkal", latitude: 9.981861, longitude: 77.053222, country: "IN", isHome: true, about: "unused" }
], null);
assert.strictEqual(list.length, 1);
assert.strictEqual(list[0].isHome, true);
assert.strictEqual(list[0].about, undefined, "Unused fields should not be retained");

const added = Model.upsertLocation(list, { name: "Kochi", latitude: 9.93988, longitude: 76.26022, country: "IN" }, false);
assert.strictEqual(added.list.length, 2);
assert.strictEqual(added.index, 1);
assert.strictEqual(added.list[1].isHome, false);

const rehomed = Model.setHomeLocation(added.list, 1);
assert.strictEqual(rehomed[0].isHome, false);
assert.strictEqual(rehomed[1].isHome, true);

const removed = Model.removeLocationAt(rehomed, 0);
assert.strictEqual(removed.list.length, 1);
assert.strictEqual(removed.list[0].name, "Kochi");
assert.strictEqual(removed.list[0].isHome, true);

console.log("All Model.test.js assertions passed!");
