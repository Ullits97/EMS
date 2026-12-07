// Runs the browser engine port under Node for the pytest parity test.
// usage: node run_engine.js <dir with reference*.json> <requests.json> <out.json>
// requests.json: [{request, language?, include_sensitivity?}, ...] (API body shape)
"use strict";
const fs = require("fs");
const path = require("path");
const { createEngine } = require(path.join(__dirname, "..", "engine.js"));

const [refDir, requestsPath, outPath] = process.argv.slice(2);
const manifest = JSON.parse(fs.readFileSync(path.join(refDir, "reference.json"), "utf8"));
const packed = JSON.parse(fs.readFileSync(path.join(refDir, "reference-data.json"), "utf8"));
const bin = Buffer.from(packed.data, "base64");
const engine = createEngine(manifest, bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength));

const requests = JSON.parse(fs.readFileSync(requestsPath, "utf8"));
const t0 = performance.now();
const out = requests.map((body) => {
  const { errors, req } = engine.normalize(body.request);
  if (errors.length) return { errors };
  const result = engine.runSimulation(req, {
    language: body.language,
    sensitivity: Boolean(body.include_sensitivity),
  });
  return { result };
});
const ms = performance.now() - t0;
fs.writeFileSync(outPath, JSON.stringify(out));
process.stdout.write(JSON.stringify({ cases: requests.length, ms }) + "\n");
