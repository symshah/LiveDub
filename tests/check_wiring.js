/*
 * Settings wiring check.
 *
 * A setting has to exist in four places to actually work:
 *   popup.html      the input
 *   popup.js        DEFAULTS + FIELDS (so it's saved)
 *   background.js   DEFAULTS (so it's forwarded)
 *   offscreen.js    read and sent to the server
 *
 * Miss one and the setting silently does nothing - which is exactly the bug
 * that made the voice choices unchangeable. This catches that class of error.
 *
 * Run:  node tests/check_wiring.js
 */

const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'extension');
const read = f => fs.readFileSync(path.join(EXT, f), 'utf8');

const popup = read('popup.js');
const bg = read('background.js');
const off = read('offscreen.js');
const html = read('popup.html');

const objKeys = src => [...src.matchAll(/^\s{2}([a-zA-Z]+):/gm)].map(m => m[1]);

const popupDefaults = objKeys(popup.match(/const DEFAULTS = \{[\s\S]*?\n\};/)[0]);
const bgDefaults = objKeys(bg.match(/const DEFAULTS = \{[\s\S]*?\n\};/)[0]);
const fields = [...popup.match(/const FIELDS = \[[\s\S]*?\]/)[0]
  .matchAll(/'([a-zA-Z]+)'/g)].map(m => m[1]);
const htmlIds = [...html.matchAll(/id="([a-zA-Z]+)"/g)].map(m => m[1]);

let failed = false;
function check(list, allowed, message) {
  const missing = list.filter(x => !allowed.includes(x));
  if (missing.length) {
    console.log('  FAIL - ' + message, missing);
    failed = true;
  }
}

check(popupDefaults, bgDefaults,
  'in popup DEFAULTS but missing from background DEFAULTS:');
check(bgDefaults, popupDefaults,
  'in background DEFAULTS but missing from popup DEFAULTS:');
check(fields, popupDefaults, 'editable fields with no default value:');
check(fields, htmlIds, 'editable fields with no matching input in popup.html:');

// background must read ALL stored settings. Passing a key list to
// chrome.storage.local.get() silently drops anything not in the list.
if (/storage\.local\.get\(\s*(defaults|DEFAULTS|\[|\{)/.test(bg)) {
  console.log('  FAIL - background.js uses a key-list storage.get(); ' +
              'settings will be silently dropped');
  failed = true;
}

// Anything offscreen.js reads off `settings` should be a real setting.
const readByOffscreen = [...new Set(
  [...off.matchAll(/settings\.([a-zA-Z]+)/g)].map(m => m[1]))];
check(readByOffscreen, popupDefaults,
  'offscreen.js reads a setting that does not exist:');

if (failed) {
  console.log('\n  SETTINGS WIRING BROKEN\n');
  process.exit(1);
}
console.log(`  SETTINGS WIRING OK  (${popupDefaults.length} settings consistent ` +
            `across popup.html, popup.js, background.js, offscreen.js)`);
