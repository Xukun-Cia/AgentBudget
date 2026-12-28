#!/usr/bin/env node
/**
 * Print a sanitized usage snapshot as one JSON object on stdout.
 * Never prints tokens, user IDs, emails, or raw API payloads.
 * `--providers=cursor,gpt` limits which accounts are read.
 */
const { fetchAndCompute, parseProviders, toPublicSnapshot } = require('./compute');

fetchAndCompute(parseProviders(process.argv.slice(2)))
  .then((data) => {
    process.stdout.write(`${JSON.stringify(toPublicSnapshot(data))}\n`);
  })
  .catch((err) => {
    process.stdout.write(`${JSON.stringify({
      ok: false,
      error: err.message || String(err),
      fetchError: null,
    })}\n`);
    process.exitCode = 1;
  });
