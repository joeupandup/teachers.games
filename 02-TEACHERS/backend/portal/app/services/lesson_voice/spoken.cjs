/* L4/L5/L7 text helpers vendored from 03-SHARED/voice-kit/voicekit.js.
   Source SHA-256: 96615ce6865e4a86db74ef5042b0063015ab6ee9962e4f343f8ec85a2b10f716. */
'use strict';
  /* Shared text helpers (L4, L5, L7) */
  function clean(text) {
    if (text == null) return '';
    var s;
    try { s = String(text); } catch (_e) { return ''; }
    if (typeof s.normalize === 'function') s = s.normalize('NFC');
    return s.replace(/[\u2018\u2019]/g, "'").replace(/[\u201C\u201D]/g, '"').replace(/\s+/g, ' ').trim();
  }

  function speakable(text) {
    if (text == null) return '';
    var s;
    try { s = String(text); } catch (_e) { return ''; }
    s = clean(s);
    if (!s) return '';
    s = s.replace(/(?:\p{Extended_Pictographic}|\uFE0F|\u200D|\u20E3)/gu, '').trim();
    if (!s) return '';
    var m = /^([A-Z]) [a-z] \u2014 (.+)$/.exec(s);
    if (m) return clean(m[1] + ' is for ' + m[2] + '.');
    // Blanks: run of two or more underscores (L4)
    s = s.replace(/\s*_{2,}\s*\.\s*$/g, '...')
      .replace(/\s*_{2,}\s*([!?])\s*$/g, '...$1')
      .replace(/\s*_{2,}\s*$/g, '...')
      .replace(/^_{2,}\s*/g, '... ')
      .replace(/\s*_{2,}\s*([,;:])/g, '$1')
      .replace(/\s*_{2,}\s*/g, ', ');
    // Separators: /, →, ·, spaced —
    s = s.replace(/([.!?\u2026])\s*[/\u2192\u00B7]\s*/g, '$1 ')
      .replace(/\s*[/\u2192\u00B7]\s*/g, ', ')
      .replace(/\s+\u2014\s+/g, ', ');
    // Maths patterns
    m = /^(\d+)\s*\+\s*\?\s*=\s*(\d+)$/.exec(s);
    if (m) return 'What do you add to ' + m[1] + ' to make ' + m[2] + '?';
    m = /^([\d,\s]+),\s*\?$/.exec(s);
    if (m) return clean(m[1].trim() + ', what comes next?');
    m = /^(.*?)=\s*\?\s*$/.exec(s);
    if (m) s = 'What is ' + m[1].trim() + '?';
    s = s.replace(/\s*\u00D7\s*/g, ' times ')
      .replace(/\s*\u00F7\s*/g, ' divided by ')
      .replace(/\s+=\s+/g, ' equals ')
      .replace(/\s+\+\s+/g, ' plus ')
      .replace(/\s+[\u2212-]\s+/g, ' minus ')
      .replace(/\s*\u2026\s*$/, '\u2026 what?')
      .replace(/\s*\u2026\s*/g, '\u2026 ')
      .replace(/\u2013/g, ' to ');
    return clean(s);
  }

  var L5_ALLOWED_PUNCT = " .,!?'\":;-\u2013\u2014\u2026()&";
  var L5_LATIN_RE = /^\p{Script=Latin}$/u;
  var L5_LETTER_RE = /^\p{L}$/u;
  var L5_DIGIT_RE = /^[0-9]$/;
  var L5_BAD_WORD_RE = /(?:^|[^\p{L}0-9_])(?:undefined|NaN|null)(?:$|[^\p{L}0-9_])/u; // R22: no lookbehind

  function isSayable(spokenForm) {
    if (typeof spokenForm !== 'string' || spokenForm.length < 1 || spokenForm.length > 300) return false;
    var hasAlnum = false;
    var chars = Array.from(spokenForm);
    for (var i = 0; i < chars.length; i++) {
      var ch = chars[i];
      if (L5_DIGIT_RE.test(ch) || (L5_LATIN_RE.test(ch) && L5_LETTER_RE.test(ch))) hasAlnum = true;
      else if (L5_ALLOWED_PUNCT.indexOf(ch) === -1) return false;
    }
    return hasAlnum && !L5_BAD_WORD_RE.test(spokenForm);
  }

  var L7_EDGE_RE = /^[\s.,!?'"":;\-\u2013\u2014\u2026()&]+|[\s.,!?'"":;\-\u2013\u2014\u2026()&]+$/g;
  function kindOf(spokenForm, isPart) {
    if (isPart) return 'sentence';
    return clean(spokenForm).replace(L7_EDGE_RE, '').indexOf(' ') !== -1 ? 'sentence' : 'cue';
  }


const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const output = input.map(text => {
  let say = speakable(text);
  // OP-18: the current kit expands a final ellipsis. The test worker keeps the lesson contract's form.
  if (clean(text).endsWith('…') && say.endsWith('… what?')) say = say.slice(0, -6);
  if (!isSayable(say)) return null;
  const unmarked = say.replace(L7_EDGE_RE, '');
  const chars = Array.from(unmarked);
  if (chars.length <= 2 && chars.every(ch => L5_LATIN_RE.test(ch) && L5_LETTER_RE.test(ch))) return null;
  return {say, kind: kindOf(say, false)};
});
process.stdout.write(JSON.stringify(output));
