/**
 * Minimal end-to-end smoke example: locate → recall → check → cite.
 *
 *   npx tsx examples/recall.ts
 *
 * Or against a local responder:
 *
 *   EMEM_BASE_URL=http://localhost:5051 npx tsx examples/recall.ts
 */

import { Client, currentFact } from "../src/index.js";

async function main(): Promise<void> {
  const em = new Client();

  const loc = (await em.locate({ place: "Mount Fuji" })) as { cell64?: string };
  const cell = loc.cell64;
  if (!cell) throw new Error(`Mount Fuji did not resolve to a cell64: ${JSON.stringify(loc)}`);
  console.log(`resolved Mount Fuji → cell64 = ${cell}`);

  const answer = await em.recall({ cell, bands: ["copdem30m.elevation_mean"] });
  const fact = currentFact(answer, "copdem30m.elevation_mean");
  if (!fact) throw new Error("emem holds no elevation there");
  console.log(`  ${fact.band} = ${fact.value} ${fact.unit ?? ""}`);
  console.log(`  cite it as ${fact.fact_cid}`);

  // For a node of your own, pass its key as { expectedKey }.
  const verdict = await em.verifyFacts(answer);
  console.log(`  checked here: ${verdict.state}. ${verdict.why}`);
}

main().catch((err) => {
  console.error(err);
  const proc = (globalThis as { process?: { exit: (code: number) => void } }).process;
  proc?.exit(1);
});
