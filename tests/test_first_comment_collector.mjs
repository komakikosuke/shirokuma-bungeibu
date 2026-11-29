import test from 'node:test';
import fs from 'node:fs/promises';
import './first_comment_cases.js';

const read = name => fs.readFile(new URL('../scripts/mac/' + name, import.meta.url), 'utf8');
const cases = globalThis.firstCommentCases(await read('first-comment-collector.js'),
  await read('first-comment-retry.js'), await read('first-comment-result.js'));
for (const [name, run] of Object.entries(cases)) test(name, run);
