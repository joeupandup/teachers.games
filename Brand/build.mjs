// Rebuild only final identity assets from the portal's approved vectors and paper art.
// Uses the same pinned Sharp and font libraries as Game Well. No network access.
import {execFileSync} from "node:child_process";
import {createRequire} from "node:module";
import {readFileSync, writeFileSync, mkdirSync, existsSync, statfsSync} from "node:fs";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

const root = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(root, "../GameWell/tooling/package.json"));
const sharp = require("sharp");
const assets = join(root, "../02-TEACHERS/backend/portal/app/static/revival/assets");
const out = join(assets, "identity");
const check = process.argv.includes("--check");
if (!check) {
  execFileSync("df", ["-h", "."], {cwd: assets, stdio: "inherit"});
  const {bavail, bsize} = statfsSync(assets);
  if (bavail * bsize < 5 * 1024 ** 3) throw Error("Less than 5 GB free");
  mkdirSync(out, {recursive: true});
}
function emit(name, value) {
  const file = join(out, name);
  const bytes = Buffer.from(value);
  if (bytes.length > 480_000) throw Error(name + " exceeds the asset budget");
  if (existsSync(file) && readFileSync(file).equals(bytes)) return;
  if (check) throw Error(name + " needs to be rebuilt");
  writeFileSync(file, bytes);
  console.log(name, bytes.length);
}
const svg = name => readFileSync(join(assets, name + ".svg"), "utf8");
const icon = svg("teachers-games-book").replace(
  'viewBox="53 218 1150 910" width="1150" height="910"',
  'viewBox="48 93 1160 1160" width="128" height="128"'
);
if (!icon.includes("1160 1160")) throw Error("Review updated book bounds");
emit("favicon.svg", icon);
const paths = [...icon.matchAll(/<path fill="(#[0-9A-F]+)" fill-rule="evenodd" d="([^"]+)"/g)];
if (paths.length !== 5) throw Error("Review updated book paths");
// Safari pinned tabs use a single silhouette. Cut the pages and controls out.
const stencil = paths.filter(([, color]) => color !== "#017CFC").map(([, , d]) => d).join(" ");
emit("pinned-tab.svg", `<svg xmlns="http://www.w3.org/2000/svg" viewBox="48 93 1160 1160"><path fill="black" fill-rule="evenodd" d="${stencil}"/></svg>\n`);

const cream = "#fff4d9";
const blank = (width, height, background = "#00000000") =>
  sharp({create: {width, height, channels: 4, background}});
const raster = (source, width) => sharp(Buffer.from(source), {density: 160}).resize({width}).png().toBuffer();
async function touchIcon(size, fraction = 1) {
  const width = Math.round(size * fraction);
  const input = await sharp(Buffer.from(icon), {density: 360}).resize(width, width).png().toBuffer();
  const offset = Math.round((size - width) / 2);
  return blank(size, size, fraction === 1 ? "#00000000" : cream)
    .composite([{input, top: offset, left: offset}]).png({compressionLevel: 9, palette: true, colours: 192}).toBuffer();
}
const sizes = [16, 32, 48];
const directory = Buffer.alloc(6 + 16 * sizes.length);
directory.writeUInt16LE(1, 2);
directory.writeUInt16LE(sizes.length, 4);
const frames = [directory];
for (const [i, size] of sizes.entries()) {
  const png = await touchIcon(size);
  const at = 6 + i * 16;
  directory[at] = directory[at + 1] = size;
  directory.writeUInt16LE(1, at + 4);
  directory.writeUInt16LE(32, at + 6);
  directory.writeUInt32LE(png.length, at + 8);
  directory.writeUInt32LE(frames.reduce((n, b) => n + b.length, 0), at + 12);
  frames.push(png);
  if (size === 32) emit("favicon-32.png", png);
}
emit("favicon.ico", Buffer.concat(frames));
emit("favicon-96.png", await touchIcon(96));
emit("apple-touch-icon.png", await touchIcon(180, .86));
emit("icon-192.png", await touchIcon(192, .86));
emit("icon-512.png", await touchIcon(512, .86));
emit("maskable-512.png", await touchIcon(512, .64));

// Compose at the normal Open Graph wide aspect ratio. Keep the identity in
// the centre so it survives messengers that crop down to a square.
const width = 1200, height = 630;
const art = readFileSync(join(root, "paper-world.webp"));
const background = await sharp(art).metadata();
if (background.width !== width || background.height !== height) throw Error("Check art size");
const place = async (source, w, top) => ({input: await raster(source, w), left: (width-w)/2, top});
const logo = svg("teachers-games-logo-side");
async function card(name, layers) {
  const surface = await blank(width, height).composite(layers).png().toBuffer();
  const shadow = await sharp(surface).linear([0, 0, 0, .32], [59, 30, 6, 0]).blur(6).png().toBuffer();
  const jpg = await sharp(art).composite([{input: shadow, left: 2, top: 7}, {input: surface}])
    .jpeg({quality: 87, chromaSubsampling: "4:4:4", mozjpeg: true}).toBuffer();
  emit(name + ".jpg", jpg);
}
await card("teachers-games", [await place(svg("teachers-games-logo-below"), 492, 39)]);
const topBrand = await place(logo, 262, 12);
const frame = Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="830" height="480">
  <rect width="830" height="480" rx="16" fill="#fffdf6"/>
  <rect x="6" y="6" width="818" height="468" rx="11" fill="#0c2447"/>
</svg>`);
await card("game-frame", [topBrand, {input: frame, left: 185, top: 106}]);
const square = Buffer.from(frame.toString().replaceAll('width="830"', 'width="480"').replace('width="818"', 'width="468"'));
await card("square-frame", [topBrand, {input: square, left: 360, top: 106}]);
// These are the same graduate avatars children can choose in the Well.
async function avatar(name, size, left, top, angle) {
  const file = join(root, "../../3D.Portal.Game/GameWell-1.0.13/web/assets/avatars/portraits", name + ".webp");
  const rim = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><circle cx="128" cy="128" r="128" fill="#fffdf6"/><circle cx="128" cy="128" r="122" fill="#49376f"/></svg>';
  const mask = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><circle cx="128" cy="128" r="117" fill="#fff"/></svg>');
  const face = await sharp(file).resize(256, 256).composite([{input: mask, blend: "dest-in"}]).png().toBuffer();
  const coin = await sharp(Buffer.from(rim)).composite([{input: face}]).png().toBuffer();
  const {data, info} = await sharp(coin).resize(size).rotate(angle, {background:"#00000000"}).png().toBuffer({resolveWithObject: true});
  return {input: data, left: left - Math.round((info.width-size)/2), top: top - Math.round((info.height-size)/2)};
}
const graduates = [
  await place(logo, 300, 29),
  await avatar("bee", 176, 342, 185, -12),
  await avatar("owl", 176, 682, 185, 12),
  await avatar("bookworm", 222, 489, 149, 0)
];
const {labels, symbol, translate} = await import("../GameWell/tooling/branding.mjs");
const {catalogue} = await import("../GameWell/tooling/placeholders/sources.mjs");
const well = {titles: {}, games: {}};
for (const [slug, title, group, , summary] of catalogue) {
  const audience = group === "quiz" ? "Team quiz" : "English for very early learners";
  well.games[slug] = [title, audience + ". " + summary];
}
for (const lang of Object.keys(labels)) {
  const source = join(root, "../../3D.Portal.Game/GameWell-1.0.13/app/js/i18n/locales", lang + ".json");
  const data = translate(lang, JSON.parse(readFileSync(source, "utf8")));
  well.titles[lang] = Object.fromEntries(Object.entries(data).filter(([key]) =>
    /^(app\.name|studio\.name|place\.[a-z]+\.name|hive\.(city|honey|arcade)|farm\.(food|eggs|history))$/.test(key)));
  const name = symbol(lang).slice(0, -4);
  const lettering = svg(name);
  const {width: w, height: h} = await sharp(Buffer.from(lettering)).metadata();
  const size = Math.min(500, 2 * Math.round(63 * w/h));
  await card(name, [...graduates, await place(lettering, size, 383)]);
}

emit("well-titles.json", JSON.stringify(well, null, 2) + "\n");

// Typeset the same two-colour LudusBench lockup as the public method page.
const fontkit = require("fontkit"), woff = require("wawoff2");
const fontBytes = await woff.decompress(readFileSync(join(assets, "fonts/nunito-ba344451eab2.woff2")));
const font = fontkit.create(Buffer.from(fontBytes)).getVariation({wght: 900});
const {glyphs, positions} = font.layout("LudusBench");
let x = 0, lettering = "";
for (const [i, glyph] of glyphs.entries()) {
  const color = i < 5 ? "#041638" : "#0756dc";
  lettering += `<path transform="translate(${x},0)" d="${glyph.path.toSVG()}" fill="${color}" stroke="${color}" stroke-width="16"/>`;
  x += positions[i].xAdvance - font.unitsPerEm * .015;
}
const label = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-20 -810 ${x+95} 900"><g transform="scale(1,-1)">${lettering}</g></svg>`;
await card("ludusbench", [
  await place(logo, 282, 29), await place(svg("ludusbench"), 344, 145), await place(label, 452, 420)
]);
if (check) console.log("Identity files match source artwork.");
