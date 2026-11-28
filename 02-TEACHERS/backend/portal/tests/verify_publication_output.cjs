"use strict";
const assert = require("node:assert/strict");
const {createHash, createHmac, createPublicKey, verify} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join, resolve} = require("node:path");

const schemas = resolve(__dirname, "../../../../03-SHARED/contracts");
const ajvRoot = process.env.CBG_AJV_ROOT;
let Ajv;
try {
  const version = require(ajvRoot ? join(resolve(ajvRoot), "package.json") : "ajv/package.json").version;
  if (!version.startsWith("8.")) throw new Error("Ajv 8 is required");
  Ajv = require(ajvRoot ? join(resolve(ajvRoot), "dist/2020") : "ajv/dist/2020").default;
} catch {
  console.error("Node verification requires local Ajv 8. Set CBG_AJV_ROOT to its package directory.");
  process.exit(2);
}
if (process.argv[2] === "--check-dependency") process.exit(0);
const root = resolve(process.argv[2]);
const load = path => JSON.parse(readFileSync(path, "utf8"));
const parts = ["published-game-v5.schema.json", "lesson-link-v4.schema.json", "lesson-v1.4.schema.json"]
  .map(name => load(join(schemas, name)));
const ajv = new Ajv({strict: true});
parts.forEach(schema => ajv.addSchema(schema));
const hash = bytes => createHash("sha256").update(bytes).digest("hex");
const canonical = value => {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value && typeof value === "object") {
    return "{" + Object.keys(value).sort().map(key => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
  }
  return JSON.stringify(value);
};
function check(name, document) {
  const owner = parts.find(part => Object.hasOwn(part.$defs, name));
  const schema = ajv.getSchema(owner.$id + "#/$defs/" + name);
  assert(schema(document), name + " validation failed " + JSON.stringify(schema.errors));
}
const dir = join(root, "catalogue", "v4");
const pointer = load(join(dir, "current.json"));
check("cataloguePointer", pointer);
const raw = readFileSync(join(dir, pointer.manifest));
assert.equal(hash(raw), pointer.manifest_sha256);
const manifest = JSON.parse(raw);
check("catalogueManifest", manifest);
assert.equal(pointer.generation, manifest.generation);
assert.equal(pointer.epoch, manifest.epoch);
const signature = load(join(dir, pointer.manifest.replace(/\.json$/, ".sig")));
check("catalogueSignature", signature);
assert.equal(signature.alg, "HS256");
assert.equal(signature.kid, "demo");
const key = process.argv[3] ? readFileSync(process.argv[3]) : Buffer.from(Array.from({length: 32}, (_, i) => i));
assert.equal(key.length, 32);
assert.equal(signature.sig, createHmac("sha256", key).update("cbg-catalogue/4\n").update(raw).digest("base64url"));
const kinds = {games: "gamesFile", withdrawn: "withdrawalList", creators: "creatorsFile", categories: "categoriesFile",
  signals: "signalsFile", "lesson-shelves": "lessonShelves", "lessons-revoked": "lessonsRevoked", search: "searchShard"};
const docs = {};
for (const ref of manifest.files) {
  assert.equal(ref.path,"blobs/" + ref.sha256 + ".json");
  const blob = readFileSync(join(dir, ref.path));
  assert.equal(blob.length, ref.bytes);
  assert.equal(hash(blob), ref.sha256);
  const value = JSON.parse(blob);
  assert(!/(?:membersmarkerfixture|privatecsvmarkerfixture|alice@example\.com|alice%40example)/iu.test(blob.toString()));
  check(kinds[ref.role], value);
  (docs[ref.role] ??= []).push(value);
}
for (const shelf of docs["lesson-shelves"][0].shelves) {
  for (const entry of shelf.entries) {
    if (!entry.lesson) continue;
    const ref = entry.lesson;
    assert.equal(ref.path, "lessons/" + ref.sha256 + ".json");
    const raw = readFileSync(join(dir, ref.path));
    assert.equal(raw.length, ref.bytes);
    assert.equal(hash(raw), ref.sha256);
    const lesson = JSON.parse(raw);
    check("sharedLesson", lesson);
    assert.equal(lesson.title, entry.title);
    assert.equal(lesson.taught_in, entry.taught_in);
    assert(!Object.hasOwn(lesson, "meta"));
    if (lesson.share.voice) {
      const {pack, bytes} = lesson.share.voice;
      const packBytes = readFileSync(join(root, "v", "1", pack + ".json"));
      assert.equal(packBytes.length, bytes);
      assert.equal(hash(packBytes), pack);
      check("voicePack", JSON.parse(packBytes));
      if (process.argv[4]) {
        const spki = Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), readFileSync(process.argv[4])]);
        const pub = createPublicKey({key: spki, type: "spki", format: "der"});
        const {sig, ...envelope} = lesson.seal;
        assert.equal(envelope.kid, "demo-lesson");
        const message = Buffer.from("cbg-lesson-seal/1\n" + canonical({...lesson, seal: envelope}));
        assert(verify(null, message, pub, Buffer.from(sig, "base64url")));
      }
    }
  }
}
for (const record of docs.games[0].records) {
  const {classification: cl, approval: ap, title, summary, description, learning_objective, slug, game_id} = record;
  const meta = {format: "cbg-listing-metadata/1", game_id, slug, title, summary, description, learning_objective,
    access: "public", content_languages: record.content_languages, creation_type: cl.creation_type,
    category_slugs: cl.categories.map(category => category.slug).sort(), lesson_moments: cl.lesson_moments.slice().sort(),
    language_focus: cl.language_focus, age: cl.age, classroom_mode: cl.classroom_mode, made_with: cl.made_with,
    licence_slug: record.licence.slug, remix_of_game_id: record.lineage.remix_of?.game_id ?? null};
  assert.equal(hash(canonical(meta)), ap.metadata_sha256);
  const terms = docs.search.flatMap(shard => shard.entries).find(entry => entry.game_id === game_id).c;
  assert.deepEqual(terms, []);
  assert.equal(hash(canonical({format: "cbg-search-terms/1", game_id, terms})), ap.search_terms_sha256);
  assert.equal(record.play.url, "https://play.example.test/r/" + ap.release_digest + "/" + record.release.entry);
  assert.equal(record.links.report, "https://teachers.games/games/" + slug + "/report?release=" + ap.release_digest + "&from=cbg");
}
if (manifest.generation === 3) {
  assert.equal(manifest.counts.listed, 2);
  const ready = docs.games[0].records.find(record => record.release.lesson);
  assert.equal(ready.release.lesson.turn, true);
  assert.deepEqual(ready.release.inner_frames, ["inner/help.html"]);
  const tree = join(root, "r", ready.release.release_digest);
  assert(readFileSync(join(tree, ready.release.entry), "utf8").includes("classboard-cartridge"));
  assert(readFileSync(join(tree, ready.release.inner_frames[0]), "utf8").includes("How to play"));
  assert(docs["lesson-shelves"][0].shelves.some(shelf =>
    shelf.entries.some(entry => entry.ready === "starter.standard.questions")));
}
console.log(`Node verified generation ${manifest.generation}, ${manifest.counts.listed} games, ${manifest.counts.withdrawn} withdrawals`);
