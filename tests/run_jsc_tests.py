"""Run the roster unit tests with macOS's JavaScriptCore when Node is unavailable."""
import json
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / 'scripts/note_membership_roster.js').read_text()
tests = (root / 'tests/test_note_membership_roster.cjs').read_text()
harness = r'''
const cases = [];
const test = (name, run) => cases.push({name, run});
const assert = {
  equal(a, b) { if (a !== b) throw new Error(`Expected ${a} === ${b}`); },
  deepEqual(a, b) { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error('Deep equality failed'); },
  ok(a) { if (!a) throw new Error('Expected truthy value'); },
  async rejects(promise, predicate) {
    try { await promise; } catch (error) {
      if (!predicate(error)) throw new Error('Unexpected rejection: ' + error);
      return;
    }
    throw new Error('Expected rejection');
  },
};
const module = {exports: {}};
// The business-rule tests inject fetch; no requests or real timers run.
const setTimeout = () => 1;
const clearTimeout = () => {};
class AbortController { constructor() { this.signal = {}; } abort() {} }
'''
tests = tests.replace('const test = require("node:test");', '')
tests = tests.replace('const assert = require("node:assert/strict");', '')
tests = tests.replace('require("../scripts/note_membership_roster.js")', 'module.exports')
ending = r'''
let finished = false;
(async () => {
  let failed = 0;
  for (const entry of cases) {
    try { await entry.run(); print('PASS: ' + entry.name); }
    catch (error) { failed++; print('FAIL: ' + entry.name + ': ' + error); }
  }
  finished = true;
  print(JSON.stringify({tests: cases.length, failed}));
  if (failed) quit(1);
})();
'''
with tempfile.TemporaryDirectory(prefix='shirokuma-roster-test-') as directory:
    script = Path(directory) / 'tests.js'
    script.write_text(harness + source + tests + ending)
    result = subprocess.run([
        '/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc', str(script)
    ], text=True, capture_output=True, timeout=30)
    print(result.stdout, end='')
    print(result.stderr, end='')
    if result.returncode:
        raise SystemExit(result.returncode)
    if '"failed":0' not in result.stdout:
        raise SystemExit('JavaScriptCore did not complete the tests')
