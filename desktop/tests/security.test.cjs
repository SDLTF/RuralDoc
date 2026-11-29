const { test } = require('node:test');
const assert = require('node:assert/strict');
const { sameOrigin, externalUrl, profileName } = require('../security.cjs');
test('local authentication remains scoped to the exact port and origin', () => {
  const origin = 'http://127.0.0.1:12345';
  assert.ok(sameOrigin(origin+'/workbench', origin));
  for (const value of ['http://127.0.0.1:12346/', 'http://localhost:12345/', 'https://example.com', 'file:///C:/secret', 'javascript:alert(1)']) assert.equal(sameOrigin(value, origin), false);
  assert.equal(sameOrigin('http://127.0.0.1:12345/', ''), false);
});
test('external links cannot launch local apps or carry embedded credentials', () => {
  assert.ok(externalUrl('https://github.com/SDLTF/RuralDoc/releases'));
  for (const value of ['file:///C:/Windows/system32/cmd.exe','ms-settings:','javascript:alert(1)','http://example.com','https://key@example.com']) assert.equal(externalUrl(value), false);
});
test('profile identifiers cannot escape their directory', () => {
  assert.ok(profileName('practice')); assert.ok(profileName('clinic'));
  for (const value of ['../clinic','C:/data','Clinic',null,{}]) assert.equal(profileName(value), false);
});
