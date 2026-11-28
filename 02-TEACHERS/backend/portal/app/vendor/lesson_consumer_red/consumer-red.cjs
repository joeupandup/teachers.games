"use strict";

// Dependency-free reference for the D61 consumer reds with D65 link recognition.
const policy = require("./consumer-red-policy.json");
const unicode = require("./consumer-red-unicode.json");
if (policy.unicode !== unicode.unicode) throw new Error("consumer Unicode table version does not match the policy");

const scalars = (text) => Array.from(text, (ch) => ch.codePointAt(0));
const character = (cp) => String.fromCodePoint(cp);
const combining = (cp) => unicode.combiningClass[cp] || 0;
const patterns = new Map(Object.entries(policy.patterns).map(([name, pattern]) => [name, new RegExp(pattern, "g")]));
const ideographicEnding = new RegExp(policy.patterns.ideographicEnding, "y");
const plainWebEndings = new Set(policy.plainWebEndings);
const wordWebEndings = new Set(policy.wordWebEndings);
const linkSpace = " \t\r\n\f\v\u0085\u1680\u2028\u2029";
const hostNeighbours = "abcdefghijklmnopqrstuvwxyz0123456789.-_";
const schemeNeighbours = hostNeighbours + "+";

function insideRanges(cp, ranges) {
  if (cp === undefined) return false;
  let low = 0, high = ranges.length;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (ranges[mid][0] <= cp) low = mid + 1;
    else high = mid;
  }
  return low > 0 && cp <= ranges[low - 1][1];
}

const word = (cp) => insideRanges(cp, unicode.wordRanges);

function decomposition(cp) {
  const syllable = cp - 0xAC00;
  if (syllable >= 0 && syllable < 11172) {
    const lead = Math.floor(syllable / 588);
    const vowel = Math.floor((syllable % 588) / 28);
    const tail = syllable % 28;
    const result = [0x1100 + lead, 0x1161 + vowel];
    if (tail) result.push(0x11A7 + tail);
    return result;
  }
  return Object.hasOwn(unicode.decompose, cp) ? scalars(unicode.decompose[cp]) : [cp];
}

function composition(first, second) {
  if (first >= 0x1100 && first < 0x1113 && second >= 0x1161 && second < 0x1176) {
    return 0xAC00 + (first - 0x1100) * 588 + (second - 0x1161) * 28;
  }
  if (first >= 0xAC00 && first <= 0xD7A3 && (first - 0xAC00) % 28 === 0 && second > 0x11A7 && second < 0x11C3) {
    return first + second - 0x11A7;
  }
  return unicode.compose[`${first},${second}`];
}

function nfkc(text) {
  // Compatibility decomposition, stable canonical order, then canonical composition.
  const ordered = [];
  const marks = [];
  const flush = () => {
    marks.sort((a, b) => combining(a) - combining(b));
    for (const mark of marks) ordered.push(mark);
    marks.length = 0;
  };
  for (const char of text) {
    for (const cp of decomposition(char.codePointAt(0))) {
      if (combining(cp)) marks.push(cp);
      else {
        flush();
        ordered.push(cp);
      }
    }
  }
  flush();

  const result = [];
  let starter;
  let previousClass = 0;
  for (const cp of ordered) {
    const currentClass = combining(cp);
    if (starter !== undefined && (previousClass === 0 || previousClass < currentClass)) {
      const combined = composition(result[starter], cp);
      if (combined !== undefined) {
        result[starter] = combined;
        continue;
      }
    }
    if (currentClass === 0) starter = result.length;
    result.push(cp);
    previousClass = currentClass;
  }
  return result.map(character).join("");
}

function skeleton(text, keepIdeographicStop = false) {
  const folded = Array.from(nfkc(text), (ch) => unicode.casefold[ch.codePointAt(0)] || ch).join("");
  return Array.from(folded, (ch) => keepIdeographicStop && ch === "。" ? ch : policy.confusables[ch] || ch).join("")
    .replace(/^[ \t\r\n\f\v]+|[ \t\r\n\f\v]+(?![\s\S])/g, "");
}

function matchesWord(text, row) {
  const term = skeleton(row.text);
  if (!term) throw new Error("empty consumer word row");
  if (row.mode === "whole") return text === term;
  if (row.mode !== "word") throw new Error("unknown consumer word row mode");
  for (let start = text.indexOf(term); start !== -1; start = text.indexOf(term, start + 1)) {
    const before = scalars(text.slice(0, start)).pop();
    const after = text.codePointAt(start + term.length);
    if (!word(before) && !word(after)) return true;
  }
  return false;
}

function ipv6Host(address) {
  // The prefix pattern has already restricted the alphabet to hex digits, colons and dots.
  const halves = address.split("::");
  if (halves.length > 2) return false;
  const groups = halves.filter(Boolean).flatMap((half) => half.split(":"));
  const last = groups[groups.length - 1];
  if (last?.includes(".")) {
    const octets = last.split(".");
    if (!address.endsWith(last) || octets.length !== 4 || !octets.every((octet) =>
      /^(?:0|[1-9][0-9]{0,2})$/.test(octet) && Number(octet) <= 255)) return false;
    groups.splice(-1, 1, "0", "0");
  }
  if (!groups.every((group) => group.length >= 1 && group.length <= 4 && !group.includes("."))) return false;
  return halves.length === 2 ? groups.length < 8 : groups.length === 8;
}

function hasLink(points, contact, emails) {
  const outsideEmail = (start, end) => !emails.some(([left, right]) => left < end && start < right);
  const linkStart = (start) => start === 0 || !hostNeighbours.includes(character(points[start - 1]));
  const linkEnd = (end) => end === points.length || points[end] > 127 || linkSpace.includes(character(points[end]))
    || insideRanges(points[end], policy.linkPunctuationRanges);
  const bareEnding = (ending, end) => plainWebEndings.has(ending) ? linkEnd(end)
    : wordWebEndings.has(ending) && points[end] === 47;
  for (const match of contact.matchAll(patterns.get("linkPrefix"))) {
    const start = match.index, end = start + match[0].length;
    if (match[0].startsWith("www.")) {
      if (linkStart(start) && !word(points[end]) && outsideEmail(start, end)) return true;
    } else if ((start === 0 || !schemeNeighbours.includes(character(points[start - 1]))) && !word(points[end])
        && (match[1] === undefined || ipv6Host(match[1]))) {
      return true;
    }
  }
  for (const match of contact.matchAll(patterns.get("asciiHost"))) {
    const start = match.index, end = start + match[0].length;
    if (!linkStart(start)) continue;
    if (bareEnding(match[2], end) && outsideEmail(start, end)) return true;
    ideographicEnding.lastIndex = end;
    const last = ideographicEnding.exec(contact);
    const lastEnd = end + (last?.[0].length || 0);
    if (last && bareEnding(last[1], lastEnd) && outsideEmail(start, lastEnd)) return true;
  }
  return false;
}

function checkField(text, language, wordLists = policy.wordLists) {
  const linkValue = skeleton(text, true);
  const value = linkValue.replace(/。/g, policy.confusables["。"]);
  const reds = new Set();
  const rows = typeof language === "string" && Object.hasOwn(wordLists, language) ? wordLists[language].rows : [];
  if (rows.some((row) => matchesWord(value, row))) reds.add("blocked-word");

  // Each scalar occupies one contact-scan unit in both engines.
  const points = scalars(linkValue);
  const contact = points.map((cp) => cp <= 127 || cp === 0x3002 ? character(cp) : (word(cp) ? "\uFFFF" : "\uFFFE")).join("");
  const emailContact = contact.replace(/。/g, policy.confusables["。"]);
  const spans = (name) => Array.from(emailContact.matchAll(patterns.get(name)), (m) => [m.index, m.index + m[0].length]);
  const leftEdge = (start) => !word(points[start - 1]);
  const rightEdge = (end) => !word(points[end]);
  const emails = emailContact.includes("@") ? spans("email").filter(([start, end]) => leftEdge(start) && rightEdge(end)) : [];
  if (emails.length || spans("mailto").length) reds.add("email");
  if (hasLink(points, contact, emails)) reds.add("link");
  return Array.from(reds).sort();
}

function* select(value, segments, path = "") {
  if (!segments.length) {
    yield [path, value];
    return;
  }
  const [head, ...tail] = segments;
  if (head === "*" && Array.isArray(value)) {
    for (let index = 0; index < value.length; index++) yield* select(value[index], tail, `${path}/${index}`);
  } else if (value && typeof value === "object" && !Array.isArray(value) && Object.hasOwn(value, head)) {
    yield* select(value[head], tail, `${path}/${head}`);
  }
}

function checkLesson(lesson, wordLists = policy.wordLists) {
  const taught = lesson.taught_in || "";
  const findings = new Map();
  for (const selector of [...policy.fields, ...policy.joins]) {
    for (let [path, value] of select(lesson, selector.slice(1).split("/"))) {
      const language = selector === policy.meaningField ? lesson.meanings_in || taught : taught;
      if (policy.joins.includes(selector) && Array.isArray(value) && value.every((tile) => typeof tile === "string")) {
        path += "/joined";
        value = value.join("");
      }
      if (typeof value === "string") {
        const reds = checkField(value, language, wordLists);
        if (reds.length) findings.set(path, reds);
      }
    }
  }
  return Object.fromEntries(Array.from(findings.keys()).sort().map((path) => [path, findings.get(path)]));
}

function runVectors() {
  const assert = require("node:assert/strict");
  const { createHash } = require("node:crypto");
  const { vectors, testWordLists } = require("./consumer-red-vectors.json");
  const result = [];
  for (const vector of vectors) {
    const lists = vector.testRows ? testWordLists : policy.wordLists;
    const actual = Object.hasOwn(vector, "lesson") ? checkLesson(vector.lesson, lists)
      : Object.hasOwn(vector, "normal") ? skeleton(vector.text) : checkField(vector.text, vector.language, lists);
    assert.deepEqual(actual, Object.hasOwn(vector, "normal") ? vector.normal : vector.want, vector.name);
    result.push([vector.name, actual]);
  }
  assert(Object.values(policy.wordLists).every((entry) => entry.version === 1 && !entry.rows.length),
    "launch word lists must be empty in every supported language");
  const digest = createHash("sha256").update(JSON.stringify(result), "utf8").digest("hex");
  return [vectors.length, digest];
}

module.exports = { checkField, checkLesson, nfkc, runVectors, skeleton };
if (require.main === module) {
  const [count, digest] = runVectors();
  console.log(`JavaScript consumer reds: ${count} vectors passed, 0 failed; 10 launch word lists are empty`);
  console.log(`Consumer result SHA-256: ${digest}`);
}
