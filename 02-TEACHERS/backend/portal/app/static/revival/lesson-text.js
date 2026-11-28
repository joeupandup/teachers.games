/* Safe text intake for the maker. The browser keeps the original text. */
'use strict';
(() => {
  const START = /^(?:LESSON|LESSON CHIP|CHIP|GAME CARTRIDGE|CARTRIDGE|CONTENT PACK|教學晶片|遊戲卡匣)$/i;
  const CLASS_FIELDS = {age: 'ages', ages: 'ages', level: 'level', subject: 'subject', 'taught in': 'words', 'meanings in': 'meanings'};
  const SUBJECT_ALIASES = {mandarin: '國語', 'social-studies': 'Social studies', general: 'Other'};
  const LANGUAGES = {
    en: 'English', english: 'English', 'zh-tw': '繁體中文', '國語': '繁體中文', '繁體中文': '繁體中文',
    'zh-hans': '简体中文', '普通話': '简体中文', '普通话': '简体中文', '简体中文': '简体中文',
    ja: '日本語', '日本語': '日本語', ko: '한국어', '한국어': '한국어', th: 'ไทย', 'ไทย': 'ไทย',
    vi: 'Tiếng Việt', 'tiếng việt': 'Tiếng Việt', ms: 'Bahasa Melayu', 'ms-my': 'Bahasa Melayu',
    'bahasa melayu': 'Bahasa Melayu', es: 'Español', 'español': 'Español', ru: 'Русский', 'русский': 'Русский',
    none: 'none',
  };
  const FILE_LIMIT = 256 * 1024, HANDOFF_LIMIT = 32000;
  const UTF8 = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  const noHandoff = {handled: false, text: null};
  function ages(input) {
    const match = /^([0-9]{1,2})(?:\s*[-–—~至到]\s*([0-9]{1,2}))?$/.exec(input.normalize('NFKC').trim());
    if (!match || Number(match[1]) < 2 || Number(match[2] || match[1]) > 18 || Number(match[1]) > Number(match[2] || match[1])) return '';
    return match[2] ? Number(match[1]) + '–' + Number(match[2]) : String(Number(match[1]));
  }

  function classFields(raw, subjects) {
    const answer = {};
    let started = false;
    for (const line of raw.split(/\r?\n/)) {
      const part = line.trim();
      if (!started) {
        if (START.test(part)) started = true;
        continue;
      }
      if (/^(?:WORDS|SENTENCES|QUESTIONS|TRUE OR FALSE|PAIRS|SORT|ORDER|VALUES|OPINIONS|STORY|MAGNETS|PROMPTS|END LESSON)(?:[:：].*)?$/i.test(part)) break;
      const match = /^(Age|Ages|Level|Subject|Taught in|Meanings in)\s*[:：]\s*(\S.{0,79})$/i.exec(part);
      if (!match) continue;
      const field = CLASS_FIELDS[match[1].toLowerCase()], value = match[2].trim();
      const lookup = value.normalize('NFKC').toLowerCase();
      let chosen;
      if (field === 'ages') chosen = ages(value);
      if (field === 'level' && value.length <= 60) chosen = value;
      if ((field === 'words' || field === 'meanings') && Object.hasOwn(LANGUAGES, lookup)) chosen = LANGUAGES[lookup];
      if (field === 'subject') chosen = subjects.find(item => item.toLowerCase() === lookup) ||
          (Object.hasOwn(SUBJECT_ALIASES, lookup) ? SUBJECT_ALIASES[lookup] : '');
      if (chosen && (field !== 'words' || chosen !== 'none')) answer[field] = chosen;
    }
    return answer;
  }

  function crc32(bytes) {
    let remainder = 0xffffffff;
    for (const byte of bytes) {
      remainder ^= byte;
      for (let bit = 0; bit < 8; bit++) {
        remainder = (remainder >>> 1) ^ ((remainder & 1) ? 0xedb88320 : 0);
      }
    }
    return ((remainder ^ 0xffffffff) >>> 0).toString(16).padStart(8, '0');
  }

  function hasHandoff(hash) {
    return Boolean(hash && hash !== '#lesson-guide' && hash !== '#main');
  }

  function handoff(hash) {
    if (!hasHandoff(hash)) return noHandoff;
    const failed = {handled: true, text: null};
    if (hash.length - 1 > HANDOFF_LIMIT) return failed;
    const match = /^#draft=j\.([A-Za-z0-9_-]*)\.([0-9a-f]{8})(?![\s\S])/.exec(hash);
    if (!match || match[1].length % 4 === 1) return failed;
    try {
      const value = match[1].replaceAll('-', '+').replaceAll('_', '/');
      const binary = atob(value);
      if (binary.length > FILE_LIMIT || btoa(binary).replace(/=+$/, '') !== value) return failed;
      const bytes = Uint8Array.from(binary, char => char.charCodeAt(0));
      if (crc32(bytes) !== match[2]) return failed;
      return {handled: true, text: UTF8.decode(bytes)};
    } catch {
      return failed;
    }
  }

  async function fromFile(file) {
    if (!file || file.size > FILE_LIMIT || !/\.(?:txt|md)(?![\s\S])/i.test(file.name)) throw new Error('Unsupported text file');
    return UTF8.decode(await file.arrayBuffer());
  }

  function filename(title) {
    const safe = String(title || '').replace(/[\\/\p{Cc}\p{Cf}]/gu, '-').trim();
    return (safe || 'lesson') + '.lesson.txt';
  }

  function download(value, title) {
    const link = document.createElement('a');
    const object = URL.createObjectURL(new Blob([value], {type: 'text/plain;charset=utf-8'}));
    link.href = object;
    link.download = filename(title);
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(object), 0);
  }

  let firstHandoff = noHandoff;
  if (typeof document !== 'undefined' && document.currentScript?.hasAttribute('data-maker-handoff')) {
    const hash = location.hash;
    if (hasHandoff(hash)) {
      history.replaceState(history.state, '', location.pathname + location.search);
      firstHandoff = handoff(hash);
    }
  }
  function takeHandoff() {
    const captured = firstHandoff;
    firstHandoff = noHandoff;
    return captured;
  }

  globalThis.CBGLessonText = {ages, classFields, handoff, takeHandoff, fromFile, filename, download};
})();
