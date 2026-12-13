// Where the sun is at any moment, from the house's latitude and longitude: enough to replay a day's
// light through the model (views/house.js). The usual low-precision formulas (about a tenth of a
// degree), from the Astronomical Almanac.

const RAD = Math.PI / 180;
const HORIZON = -0.833; // the sun's radius and the refraction of the air

/** The sun's azimuth (degrees clockwise from north) and elevation (degrees over the horizon). */
export function solarPosition(date, latitude, longitude) {
  const days = date.getTime() / 86400000 - 10957.5; // since J2000.0
  const anomaly = (357.529 + 0.98560028 * days) * RAD;
  const meanLongitude = 280.459 + 0.98564736 * days;
  const ecliptic = (meanLongitude + 1.915 * Math.sin(anomaly) + 0.02 * Math.sin(2 * anomaly)) * RAD;
  const obliquity = (23.439 - 0.00000036 * days) * RAD;
  const rightAscension = Math.atan2(Math.cos(obliquity) * Math.sin(ecliptic), Math.cos(ecliptic));
  const declination = Math.asin(Math.sin(obliquity) * Math.sin(ecliptic));
  const sidereal = ((280.46061837 + 360.98564736629 * days + longitude) % 360) * RAD;
  const hour = sidereal - rightAscension;
  const lat = latitude * RAD;
  const elevation = Math.asin(Math.sin(lat) * Math.sin(declination) + Math.cos(lat) * Math.cos(declination) * Math.cos(hour));
  const azimuth = Math.atan2(Math.sin(hour), Math.cos(hour) * Math.sin(lat) - Math.tan(declination) * Math.cos(lat)) / RAD + 180;
  return { azimuth: ((azimuth % 360) + 360) % 360, elevation: elevation / RAD };
}

/** The day's sunrise and sunset (to the minute, the sun's upper edge through the air), or null in a polar day or night. */
export function daylight(day, latitude, longitude) {
  const start = new Date(day);
  start.setHours(0, 0, 0, 0);
  let rise = null;
  let set = null;
  let before = solarPosition(start, latitude, longitude).elevation > HORIZON;
  for (let minute = 1; minute <= 24 * 60; minute++) {
    const at = new Date(start.getTime() + minute * 60000);
    const up = solarPosition(at, latitude, longitude).elevation > HORIZON;
    if (up && !before && !rise) rise = at;
    if (!up && before) set = at;
    before = up;
  }
  return rise && set ? { rise, set } : null;
}
