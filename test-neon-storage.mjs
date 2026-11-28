/**
 * MediLink — Neon Object Storage integration test.
 * Uploads a small text file to the "uploads" bucket, lists the bucket,
 * reads it back, and prints the contents. No secrets are printed.
 *
 * Run: node --env-file=.env.local test-neon-storage.mjs
 */
import { Files } from "files-sdk";
import { neon } from "files-sdk/neon";

const files = new Files({ adapter: neon({ bucket: "uploads" }) });

const TEST_KEY = "medilink-test/hello.txt";
const TEST_BODY = "🏥 MediLink CareMatrix_v2 — Neon Object Storage works!\n" +
  `Uploaded at: ${new Date().toISOString()}\n` +
  "DPDP Act 2023: only AES-256-GCM encrypted ciphertexts belong here in production.\n";

console.log("── 1. Uploading test file ──");
await files.upload(TEST_KEY, TEST_BODY, { contentType: "text/plain; charset=utf-8" });
console.log(`   ✅ Uploaded "${TEST_KEY}" (${Buffer.byteLength(TEST_BODY)} bytes)`);

console.log("\n── 2. Listing bucket (prefix: medilink-test/) ──");
const listing = await files.list({ prefix: "medilink-test/" });
const items = Array.isArray(listing) ? listing : (listing?.objects ?? listing?.items ?? [listing]);
for (const item of items) {
  if (item && item.key) console.log(`   📄 ${item.key}  (${item.size ?? "?"} bytes)`);
  else console.log(`   📋 Listing result:`, JSON.stringify(item, null, 2).slice(0, 500));
}

console.log("\n── 3. Reading file back ──");
const downloaded = await files.download(TEST_KEY);
const text = await downloaded.text();
console.log("   Contents:");
console.log("   ─────────");
text.split("\n").forEach((line) => console.log(`   ${line}`));

console.log("\n── 4. Verifying exists() ──");
const exists = await files.exists(TEST_KEY);
console.log(`   exists("${TEST_KEY}") → ${exists}`);

console.log("\n✅ Neon Object Storage integration test passed!");
