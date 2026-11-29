'use strict';
function sameOrigin(value, origin) {
  try { return !!origin && new URL(value).origin === origin; } catch { return false; }
}
function externalUrl(value) {
  try { const u = new URL(value); return u.protocol === 'https:' && !u.username && !u.password; } catch { return false; }
}
function profileName(value) { return value === 'clinic' || value === 'practice'; }
module.exports = { sameOrigin, externalUrl, profileName };
