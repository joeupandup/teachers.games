/* The lesson maker and its private list. The prompt and draft are handled in the browser.
   Teacher text is always escaped. */
'use strict';
window.CBGCartridges = function (ui) {
  const {T, text, A, cleanInstance, libraryOpen = true, esc, icon, gameCover, url, api, base, getLanguage, getState, refreshState, toast, signInLink, dateLabel, getInitial, render} = ui;
  const preview = window.CBGLessonPreview?.({T, esc, A, icon, getLanguage});
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const DRAFT_KEY = 'cbg-cartridge-draft';
  const AGES = ['3–4', '4–5', '5–6', '6–8', '8–9', '9–12', '13–18'];
  const SUBJECTS = ['English', 'Phonics', 'Maths', 'Science', 'Social studies', '國語', 'Other'];
  const PROVENANCE = [['teacher-notes', 'My own words'], ['book-rewritten', 'From my book, in new words'], ['book-pages', 'Copied from my book']];
  const SECTIONS = [
    ['WORDS', 'Words', 'word | meaning'], ['SENTENCES', 'Sentences', 'A sentence with ___. | fill'],
    ['QUESTIONS', 'Questions', 'Question? | answer | another answer'],
    ['TRUE OR FALSE', 'True or false', 'A statement. | true\nAnother statement. | false'],
    ['PAIRS', 'Pairs', 'left | right'], ['SORT', 'Sort', 'Group one | item\nGroup two | item'],
    ['ORDER', 'Order', 'A first event.\nA second event.\nA third event.'],
    ['VALUES', 'Values', 'item | 1'], ['OPINIONS', 'Opinions', 'Baskets: Agree | Disagree\nA statement.'],
    ['STORY', 'Story', 'A short story with [key] words.'], ['MAGNETS', 'Word magnets', 'word | word'],
    ['PROMPTS', 'Speaking questions', 'What do you think? | starter: I think'],
  ];
  // Meanings are written in the language's own name; the chat tool reads that name in the prompt.
  const MEANINGS = ['繁體中文', '简体中文', 'English', '日本語', '한국어', 'ไทย', 'Tiếng Việt', 'Bahasa Melayu', 'Español', 'Русский', 'none'];
  // The language the class learns the words in: English unless the teacher says so (a 國語 class, say).
  const WORDS_IN = ['English', '繁體中文', '简体中文', '日本語', '한국어', 'ไทย', 'Tiếng Việt', 'Bahasa Melayu', 'Español', 'Русский'];
  const QUESTION_COUNTS = [5, 10, 15, 20];
  const SOURCES = [['photos', 'Photos'], ['pdf', 'PDF pages'], ['text', 'Pasted text']];
  const MAX_CHARS = 100000, MAX_BYTES = 256 * 1024;
  const view = () => document.body.dataset.view;
  // editing: the saved cartridge this page edits ({public_id, revision, version, title}), or null for a new one.
  let lastCheck = null, editing = null, debounce = null, checkRun = 0, nameDecision = '', waitingForCheck = false;
  let checkedBatch = null, candidateIndex = null;
  let readerLoad;
  const listed = new Map();

  function prompts() {
    try { return JSON.parse($('#cbg-config')?.dataset.cartridgePrompts || 'null'); } catch { return null; }
  }
  // The page's choices (age, meanings, questions, pages, prompt language) stay in this browser; never the reply.
  function loadDraft() {
    try {
      const draft = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
      if (!draft || typeof draft !== 'object') return {};
      delete draft.reply;
      return draft;
    } catch { return {}; }
  }
  function saveDraft(change) {
    try { localStorage.setItem(DRAFT_KEY, JSON.stringify({...loadDraft(), ...change})); } catch {}
  }
  // An unsaved reply stays in this tab only (it survives the sign-in round trip), for the teacher who pasted it
  // and for 12 hours at most. A reply pasted signed out is handed to whoever signs in next in this tab; signing out
  // drops it (app.js), and so does another teacher signing in.
  const REPLY_KEY = 'cbg-lesson-reply', LEGACY_REPLY_KEY = 'cbg-cartridge-reply', REPLY_LIFE = 12 * 3600 * 1000;
  const replyOwner = () => String(getState().user?.id ?? '');
  let replyFallback;
  function loadKept(key, legacyKey) {
    const current = sessionStorage.getItem(key);
    const legacy = sessionStorage.getItem(legacyKey);
    if (legacy !== null) {
      try {
        if (current === null) sessionStorage.setItem(key, legacy);
        sessionStorage.removeItem(legacyKey);
      } catch {
        // Read the existing draft even if storage cannot hold both keys during the move.
      }
    }
    return JSON.parse(current ?? legacy ?? 'null');
  }
  function loadReplyState() {
    let kept = replyFallback;
    if (kept === undefined) {
      try { kept = loadKept(REPLY_KEY, LEGACY_REPLY_KEY); }
      catch { kept = null; }
    }
    if (!kept || typeof kept.text !== 'string') return null;
    const by = String(kept.by ?? ''), owner = replyOwner();
    if (!(Date.now() - Number(kept.at) < REPLY_LIFE) || (by && by !== owner)) { saveReply(''); return null; }
    if (!by && owner) saveReply(kept.text, kept.handoff, kept.at);
    return {...kept, by: owner};
  }
  function loadReply() { return loadReplyState()?.text || ''; }
  function saveReply(value, handoff = false, at = Date.now()) {
    const kept = value ? {text: value, by: replyOwner(), at, handoff} : null;
    try {
      if (kept) sessionStorage.setItem(REPLY_KEY, JSON.stringify(kept));
      else sessionStorage.removeItem(REPLY_KEY);
      sessionStorage.removeItem(LEGACY_REPLY_KEY);
      replyFallback = undefined;
    } catch { replyFallback = kept; }
  }
  const RECEIVED_KEY = 'cbg-lesson-edit-received', MAX_RECEIVED_DRAFTS = 3;
  let receivedFallback;

  function keepReceived(state) {
    try {
      if (state.drafts.length) sessionStorage.setItem(RECEIVED_KEY, JSON.stringify(state));
      else sessionStorage.removeItem(RECEIVED_KEY);
      receivedFallback = undefined;
    } catch { receivedFallback = state; }
  }

  function discardDraftMemory() {
    replyFallback = undefined;
    receivedFallback = undefined;
  }

  function loadReceived() {
    let held = receivedFallback;
    if (held === undefined) {
      try { held = JSON.parse(sessionStorage.getItem(RECEIVED_KEY)); }
      catch { held = null; }
    }
    const owner = replyOwner();
    const empty = {by: owner, active: null, drafts: []};
    if (!Array.isArray(held?.drafts) || (held.by && held.by !== owner)) {
      if (held) keepReceived(empty);
      return empty;
    }
    const drafts = held.drafts.filter(draft => Number.isInteger(draft?.id) && typeof draft.text === 'string'
      && Date.now() - Number(draft.at) < REPLY_LIFE);
    const active = drafts.some(draft => draft.id === held.active) ? held.active : null;
    if (held.by === owner && drafts.length === held.drafts.length && active === held.active) return held;
    const state = {by: owner, active, drafts};
    keepReceived(state);
    return state;
  }

  function trimReceived(state) {
    if (state.drafts.length <= MAX_RECEIVED_DRAFTS) return;
    const active = state.drafts.findIndex(draft => draft.id === state.active);
    const retained = new Set(state.drafts.slice(Math.max(0, active - 1), active + 1));
    for (let index = state.drafts.length - 1; retained.size < MAX_RECEIVED_DRAFTS; index--) {
      retained.add(state.drafts[index]);
    }
    state.drafts = state.drafts.filter(draft => retained.has(draft));
  }

  function saveOpenReply(value) {
    const state = loadReceived();
    const current = state.drafts.find(draft => draft.id === state.active);
    if (!current) { saveReply(value, waitingForCheck); return; }
    current.text = value;
    current.at = Date.now();
    keepReceived(state);
  }

  function clearOpenReply() {
    const state = loadReceived();
    if (state.active === null) { saveReply(''); return; }
    keepReceived({...state, drafts: state.drafts.filter(draft => draft.id !== state.active), active: null});
  }
  // An edit that could not be saved because the cartridge changed elsewhere is kept for this tab, with the revision
  // it was refused at: a reload brings it back instead of throwing it away, and saving it after still newer work
  // elsewhere meets a 409 again, so nothing is replaced unseen. A successful save, "Use the saved version", My
  // cartridges and another cartridge let it go.
  const EDIT_PREFIX = 'cbg-lesson-edit-', LEGACY_EDIT_PREFIX = 'cbg-cartridge-edit-';
  const keptKey = id => EDIT_PREFIX + id;
  function keepEdit(id, value, revision, status, details) {
    try {
      sessionStorage.setItem(keptKey(id), JSON.stringify({text: value.slice(0, MAX_CHARS), revision: Number(revision) || 0,
        archived: status === 'archived', details, by: replyOwner(), at: Date.now()}));
      sessionStorage.removeItem(LEGACY_EDIT_PREFIX + id);
    } catch {}
  }
  function keptEdit(id) {
    try {
      const kept = loadKept(keptKey(id), LEGACY_EDIT_PREFIX + id);
      if (kept && typeof kept.text === 'string' && Date.now() - Number(kept.at) < REPLY_LIFE && String(kept.by ?? '') === replyOwner()) return kept;
      dropEdit(id);
    } catch {}
    return null;
  }
  function dropEdit(id) {
    try {
      sessionStorage.removeItem(keptKey(id));
      sessionStorage.removeItem(LEGACY_EDIT_PREFIX + id);
    } catch {}
  }
  // An edit kept because its cartridge was archived elsewhere stays: the message sends her to My cartridges to restore
  // it, and Edit then brings her text back.
  function dropOtherEdits(keep = '') {
    try {
      Object.keys(sessionStorage).forEach(key => {
        if (!key.startsWith(EDIT_PREFIX) && !key.startsWith(LEGACY_EDIT_PREFIX)) return;
        if (key === RECEIVED_KEY || key === 'cbg-lesson-edit-selection' || key === keptKey(keep) || key === LEGACY_EDIT_PREFIX + keep) return;
        let archived = false;
        try { archived = JSON.parse(sessionStorage.getItem(key) || 'null')?.archived === true; } catch {}
        if (!archived) sessionStorage.removeItem(key);
      });
    } catch {}
  }
  // Earlier builds kept the reply with the choices; it never stays there.
  try { const old = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null'); if (old && 'reply' in old) { delete old.reply; localStorage.setItem(DRAFT_KEY, JSON.stringify(old)); } } catch {}
  // The page's choices, from this browser's draft, always one of the offered values.
  function choices() {
    const draft = loadDraft(), language = getLanguage();
    const pick = (value, list, fallback) => (list.map(String).includes(String(value)) ? value : fallback);
    const meaningDefault = language === 'zh-Hans' ? '简体中文' : language === 'ja' ? '日本語' : language === 'ko' ? '한국어' : language === 'th' ? 'ไทย'
      : language === 'vi' ? 'Tiếng Việt' : language === 'ms-MY' ? 'Bahasa Melayu' : language === 'es' ? 'Español' : language === 'ru' ? 'Русский' : '繁體中文';
    const page = n => String(n ?? '').replace(/\D/g, '').slice(0, 4);
    return {
      ages: pick(draft.ages, AGES, '6–8'),
      level: String(draft.level || '').slice(0, 60),
      subject: pick(draft.subject, SUBJECTS, 'English'),
      meanings: pick(draft.meanings, MEANINGS, meaningDefault),
      words: pick(draft.words, WORDS_IN, 'English'),
      questions: Number(pick(Number(draft.questions), QUESTION_COUNTS, 10)),
      source: pick(draft.source, SOURCES.map(([id]) => id), 'photos'),
      from: page(draft.from), to: page(draft.to),
      promptLang: pick(draft.promptLang, ['en', 'zh-TW'], language === 'zh-TW' ? 'zh-TW' : 'en'),
      reply: loadReply(),
    };
  }

  // The prompt a teacher copies into her own chat tool: pure, so the tests can run it.
  function promptText(c, lang, data = prompts()) {
    const p = data && (data[lang] || data.en);
    if (!p) return '';
    const fill = (value, values) => String(value).replace(/\{(\w+)\}/g, (match, key) => (values[key] ?? match));
    const language = value => ({'繁體中文': '國語', '简体中文': '普通话'})[value] || value;
    // A PDF with no page numbers is read whole; one with only one number waits for the other (copy-prompt asks).
    const opening = c.source === 'pdf' && !c.from && !c.to && p.openings.pdf_all ? p.openings.pdf_all
      : fill(p.openings[c.source] || p.openings.photos, {from_page: c.from || '…', to_page: c.to || '…'});
    const body = fill(p.body, {ages: c.ages, level: c.level || '—', subject: c.subject || 'English',
      taught: language(c.words) || 'English', meanings: language(c.meanings), questions: c.questions});
    return `${opening}\n\n${body}\n\n${p.format}`;
  }

  function chip(name, value, label, checked) {
    return `<label class="cart-chip"><input type="radio" name="${name}" value="${esc(value)}"${checked ? ' checked' : ''}><span>${label}</span></label>`;
  }

  function classBand(c) {
    const languageName = value => ({'繁體中文': '國語', '简体中文': '普通话'})[value] ?? value;
    const meaningOptions = MEANINGS.map(m => `<option value="${esc(m)}"${c.meanings === m ? ' selected' : ''}${m === 'none' ? ' data-t="No meanings"' : ''}>${m === 'none' ? esc(text('No meanings')) : esc(languageName(m))}</option>`).join('');
    const ages = AGES.includes(c.ages) ? AGES : [...AGES, c.ages];
    return `<section class="cart-step" aria-labelledby="cart-class-title"><h2 id="cart-class-title"><span class="cart-num" aria-hidden="true">1</span>${T('Your class')}</h2>
      <div class="cart-class">
        <fieldset class="cart-field"><legend>${T('Age')}</legend><div class="cart-chips" data-class-ages>${ages.map(age => chip('ages', age, esc(age), c.ages === age)).join('')}</div></fieldset>
        <label class="cart-field cart-select">${T('Level')}<input name="level" maxlength="60" value="${esc(c.level)}"></label>
        <label class="cart-field cart-select">${T('Subject')}<select name="subject">${SUBJECTS.map(subject => `<option${c.subject === subject ? ' selected' : ''} value="${esc(subject)}">${T(subject)}</option>`).join('')}</select></label>
        <label class="cart-field cart-select">${T('Words in')}<select name="words">${WORDS_IN.map(w => `<option value="${esc(w)}"${c.words === w ? ' selected' : ''}>${esc(languageName(w))}</option>`).join('')}</select></label>
        <label class="cart-field cart-select">${T('Meanings in')}<select name="meanings">${meaningOptions}</select></label>
        <fieldset class="cart-field"><legend>${T('Number of questions')}</legend><div class="cart-chips">${QUESTION_COUNTS.map(n => chip('questions', n, String(n), c.questions === n)).join('')}</div></fieldset>
        <fieldset class="cart-field"><legend>${T('Made from')}</legend><div class="cart-chips">${SOURCES.map(([id, label]) => chip('source', id, T(label), c.source === id)).join('')}</div>
          <div class="cart-pages"${c.source === 'pdf' ? '' : ' hidden'}><label>${T('From page')}<input name="from" inputmode="numeric" maxlength="4" value="${esc(c.from)}"></label><label>${T('To page')}<input name="to" inputmode="numeric" maxlength="4" value="${esc(c.to)}"></label></div></fieldset>
      </div></section>`;
  }

  function promptBand(c) {
    const language = getLanguage(), others = !['en', 'zh-TW'].includes(language);
    return `<section class="cart-step" aria-labelledby="cart-prompt-title"><h2 id="cart-prompt-title"><span class="cart-num" aria-hidden="true">2</span>${T('Copy the prompt')}</h2>
      <div class="cart-prompt-row"><button type="button" class="btn btn-primary" data-cart="copy-prompt">${icon('copy')}${T('Copy this prompt')}</button>
        <div class="cart-prompt-lang" role="group" aria-labelledby="cart-prompt-lang"><span id="cart-prompt-lang">${T('Prompt in')}</span>${[['en', 'English'], ['zh-TW', '國語']].map(([id, name]) =>
          `<button type="button" class="chip" data-cart="prompt-lang" data-lang="${id}" aria-pressed="${c.promptLang === id}" lang="${id}">${name}</button>`).join('')}</div></div>
      <p class="cart-help">${T('Photograph pages, never pupils. Send the photo to your chat assistant, then paste its reply below.')}</p>
      ${others ? `<p class="cart-help">${T('Prompts are available in English and Mandarin. The meanings use the language you choose.')}</p>` : ''}
      <details class="cart-see"><summary>${T('See the prompt')}</summary><pre class="cart-prompt" data-cart-prompt lang="${c.promptLang}">${esc(promptText(c, c.promptLang))}</pre></details></section>`;
  }

  function draftChoices(state, previous) {
    const alternate = state.drafts.filter(draft => draft.id !== state.active && draft.text.trim());
    const earlier = state.active !== null && previous.trim();
    if (!earlier && !alternate.length) return '';
    return `<div class="cart-draft-choices">
      ${earlier ? `<div class="cart-draft-choice"><label for="cart-previous-draft">${T('Previous draft')}</label>
        <textarea id="cart-previous-draft" data-cart-previous readonly rows="4">\n${esc(previous)}</textarea>
        <button type="button" class="btn btn-outline btn-small" data-cart="use-previous-draft">${T('Use previous draft')}</button></div>` : ''}
      ${alternate.map(draft => `<div class="cart-draft-choice"><label for="cart-received-${draft.id}">${T('Received draft')}</label>
        <textarea id="cart-received-${draft.id}" data-cart-received readonly rows="4">\n${esc(draft.text)}</textarea>
        <button type="button" class="btn btn-outline btn-small" data-cart="use-received-draft" data-draft="${draft.id}">${T('Use received draft')}</button></div>`).join('')}
      </div>`;
  }

  function replyBand(reply, saved, alternates = '') {
    const signedIn = Boolean(getState().user);
    return `<section class="cart-step" aria-labelledby="cart-reply-title"><h2 id="cart-reply-title"><span class="cart-num" aria-hidden="true">3</span>${T('Paste the reply, or type')}</h2>
      <div class="cart-reply-tools" role="group" ${A('Lesson editor')}>
        <button type="button" class="btn btn-outline btn-small" data-cart="mode" data-mode="paste" aria-pressed="true">${T('Paste')}</button>
        <button type="button" class="btn btn-outline btn-small" data-cart="mode" data-mode="type" aria-pressed="false">${T('Type')}</button>
      </div>
      <div class="cart-reply-tools" data-lesson-mode="paste">
        <button type="button" class="btn btn-ghost btn-small" data-cart="paste">${icon('copy')}${T('Paste from clipboard')}</button>
        ${saved ? '' : `<button type="button" class="btn btn-ghost btn-small" data-cart="sample">${T('Try the sample')}</button>`}
      </div>
      <div class="cart-reply-tools" data-lesson-mode="type" hidden>
        <button type="button" class="btn btn-ghost btn-small" data-cart="template">${T('Start with a template')}</button>
        <label>${T('Add a section')} <select name="lesson_section"><option value="">${T('Choose a section')}</option>${SECTIONS.map(([id, label]) => `<option value="${id}">${T(label)}</option>`).join('')}</select></label>
      </div>
      <label class="sr-only" for="cart-reply">${T('Lesson text')}</label>
      <textarea id="cart-reply" class="cart-reply" name="reply" rows="12" spellcheck="false" autocomplete="off">\n${esc(reply)}</textarea>
      ${alternates}
      <div class="cart-reply-tools cart-text-file-actions">
        <label>${T('Choose a text file')}<input type="file" name="lesson_text_file" accept=".txt,.md,text/plain,text/markdown"></label>
        <button type="button" class="btn btn-ghost btn-small" data-cart="copy-text">${icon('copy')}${T('Copy as text')}</button>
        <button type="button" class="btn btn-ghost btn-small" data-cart="download-text">${T('Download as text')}</button>
      </div>
      <p class="cart-privacy">${icon('lock')}${T('Classroom words only: no pupils’ names, photos or contact details.')}</p>
      <div class="cart-check-row"><button type="button" class="btn btn-primary" data-cart="check">${T('Check it')}</button>
        ${signedIn ? '' : `<p class="cart-signin">${T('Sign in to save your lesson. Your work stays here.')} ${signInLink()}</p>`}</div>
      <p class="sr-only" role="status" data-cart-said></p>
      <div class="cart-result" data-cart-result></div>
      <p class="cart-source cart-field"><label for="lesson-source">${T('Where did these lines come from?')}</label>
        <select id="lesson-source" name="provenance"><option value="">${T('Choose the source')}</option>${PROVENANCE.map(([id, label]) => `<option value="${id}"${saved?.source === id ? ' selected' : ''}>${T(label)}</option>`).join('')}</select>
        ${cleanInstance ? '' : `<span class="cart-help">${T('Lessons from your book stay in My lessons. You can send them to your board.')}</span>`}</p>
      <label class="cart-name-confirm" hidden><input name="names_confirmed" type="checkbox"${(saved?.names_confirmed === true || saved?.names_confirmed === '1') ? ' checked' : ''}> ${T('These are characters from the book')}</label>
      <div class="cart-saved" data-cart-saved></div>
      ${signedIn ? `<div class="cart-save"><p id="cart-save-why" role="status"${reply.trim() ? ' hidden' : ''}>${T('Add some lesson text to save.')}</p>
        <button type="button" class="btn btn-primary" data-cart="save" aria-disabled="${!reply.trim()}" aria-describedby="cart-save-why">${icon('check')}${T('Save lesson')}</button></div>` : ''}
      </section>`;
  }

  function guideLink() {
    return `<a class="text-link" href="${esc(url('make-lesson'))}#lesson-guide">${T('How to make a lesson')}</a>`;
  }

  function guide() {
    return `<details id="lesson-guide" class="cart-again"${location.hash === '#lesson-guide' ? ' open' : ''}><summary>${T('How to make a lesson')}</summary><ol>
      <li>${T('Lay the page flat in good light. Cover names and photograph the page.')}</li>
      <li>${T('Set your class details. Copy the prompt and send it with the page to your chat assistant.')}</li>
      <li>${T('Paste the whole reply here. Check it, fix the flagged lines and review the answers.')}</li>
      <li>${T('Choose where the lines came from and save your lesson.')}</li></ol></details>`;
  }

  function starterStrip() {
    return `<section class="cart-how" aria-labelledby="cart-how-title"><h2 id="cart-how-title">${T('No typing needed.')}</h2><ol>
      <li>${icon('camera')}<span>${T('Take photos of your book pages.')}</span></li>
      <li>${icon('chat')}<span>${T('Your chat tool (ChatGPT, Claude, Gemini or another) reads them with our prompt and writes the words, sentences and questions.')}</span></li>
      <li>${icon('file')}<span>${T('Paste its reply here: Teachers.games checks it and keeps it as your lesson.')}</span></li></ol></section>`;
  }

  const editorPath = () => url('lesson-editor');
  function selectedLesson(id) {
    try {
      const key = 'cbg-lesson-edit-selection';
      if (id) sessionStorage.setItem(key, JSON.stringify({id, by: replyOwner()}));
      const selected = JSON.parse(sessionStorage.getItem(key));
      return selected?.by === replyOwner() ? selected.id : '';
    } catch { return ''; }
  }

  async function page() {
    loadTextReader();
    const c = choices();
    const fixedEditor = location.pathname === base + '/dashboard/lessons/edit';
    const id = getInitial().id || (fixedEditor ? selectedLesson() : '');
    clearTimeout(debounce);
    checkRun++;
    editing = null; checkedText = null; nameDecision = ''; lastCheck = null;
    checkedBatch = null; candidateIndex = null;
    let importNotice = '';
    let saved = null;
    let restored = false;
    let alternates = '';
    dropOtherEdits(id);
    waitingForCheck = false;
    if (!fixedEditor && !id && CBGLessonText) {
      const handover = CBGLessonText.takeHandoff?.();
      const state = loadReceived();
      let current = state.drafts.find(draft => draft.id === state.active);
      if (typeof handover?.text === 'string' && handover.text.length) {
        const received = {id: (state.drafts.at(-1)?.id || 0) + 1, text: handover.text, at: Date.now()};
        state.drafts.push(received);
        if (!(current?.text ?? c.reply).trim()) {
          current = received;
          state.active = received.id;
        }
        trimReceived(state);
        keepReceived(state);
      } else if (handover?.handled && typeof handover.text !== 'string') {
        importNotice = 'This draft couldn’t be opened. Paste the text or open your text file.';
      }
      alternates = draftChoices(state, c.reply);
      if (current) {
        c.reply = current.text;
        waitingForCheck = true;
      } else {
        waitingForCheck = Boolean(loadReplyState()?.handoff);
      }
      Object.assign(c, CBGLessonText.classFields(c.reply, SUBJECTS));
      if (c.reply.trim() && (waitingForCheck || !getState().user)) {
        setTimeout(() => { if ($('#cart-reply')?.value === c.reply) check({scroll: false, quiet: true, local: true}); }, 0);
      }
    }
    if (fixedEditor && !id) {
      return `<section class="cart-page"><div class="wrap"><h1>${T('Edit lesson')}</h1><a data-nav href="${esc(url('my-lessons'))}">${T('Choose a lesson in My lessons')}</a></div></section>`;
    }
    if (id) {
      saved = await post('/open', {id});
      editing = {public_id: saved.public_id, revision: saved.revision, version: saved.version, title: saved.title};
      const kept = keptEdit(saved.public_id);
      if (kept && kept.text !== saved.text) {
        saved = {...saved, text: kept.text, ...kept.details};
        if (kept.revision) editing.revision = kept.revision;
        restored = true;
      }
      Object.assign(c, CBGLessonText.classFields(saved.text, SUBJECTS));
      if (saved.level) c.level = saved.level;
      const subject = ({mandarin: '國語', general: 'Other'})[saved.subject] || SUBJECTS.find(
        label => label.toLowerCase().replaceAll(' ', '-') === saved.subject || label === saved.subject);
      if (subject) c.subject = subject;
      if (saved.ages) {
        const pair = typeof saved.ages === 'object' ? saved.ages : null;
        const savedAge = pair ? (pair.min === pair.max ? String(pair.min) : `${pair.min}–${pair.max}`) : String(saved.ages);
        const accepted = CBGLessonText.ages(savedAge);
        if (accepted) c.ages = accepted;
      }
      setTimeout(() => { if ($('#cart-reply')) check({scroll: false}); }, 0);
    }
    const bands = saved ? `<details class="cart-again"><summary>${T('Make the prompt again')}</summary>${classBand(c)}${promptBand(c)}</details>` : classBand(c) + promptBand(c);
    return `<section class="cart-page"><div class="wrap">
      <div class="cart-head"><span class="cart-mark" aria-hidden="true">${icon('file')}</span><div><h1>${saved ? esc(saved.title) : T('Make a lesson')}</h1><p class="lede">${saved ? `<a data-nav href="${esc(url('my-lessons'))}">${T('My lessons')}</a>` : guideLink()}</p></div></div>
      ${saved ? '' : starterStrip() + guide()}${importNotice ? `<p class="cart-note" role="status">${T(importNotice)}</p>` : ''}${restored ? `<p class="cart-note cart-kept">${T('Your unsaved text is back in the box.')} <button type="button" class="btn btn-ghost btn-small" data-cart="use-saved">${T('Use the saved version')}</button></p>` : ''}<form class="cart-form" data-cart-form novalidate>${bands}${replyBand(saved ? saved.text : c.reply, saved, alternates)}</form>
    </div></section>`;
  }

  // ----- the checked result -------------------------------------------------------------------------------
  const KIND_TEXT = {
    no_title: 'Add a title.', empty: 'Add words, sentences or questions to play.',
    answer_also_wrong: 'The right answer is also listed as another choice.',
    gap_without_fills: 'This gap has no words to fill it.',
    fills_without_gap: 'These fill words have no gap (___) to go in.',
    no_meaning: 'No meaning yet.', link_or_contact: 'Links and contact details can’t be saved.',
    over_limit: 'Too long: at most {count} characters.', too_many: 'Too many: at most {count}.',
    too_big: 'This lesson is too big to save.', bad_value: 'Check the format of this line.',
    maybe_list: 'One answer, or several? Put a | between separate answers.',
    semicolon_in_list: 'An answer can’t hold a ; here: put a | between separate answers, or use a comma.',
    markup: 'Tags like <b> can’t be saved.', separator_in_field: 'A line can’t hold | or a tab here.',
    no_wrong_answers: 'Add another answer choice.', more_than_one_gap: 'Use one gap (___) per sentence.',
    hidden_characters: 'Hidden characters were removed.', duplicate: 'This appears twice.',
    unknown_language: 'Unknown language: {name}', nothing_to_ask: 'Add an item the class can answer.',
    key_not_in_text: 'The key word must appear in the line or its tiles.',
    tiles: 'The tiles must join to make the same line.',
    duplicate_groups: 'Use a different name for each topic.',
    pictures: 'Use text for this line.', diagram: 'Use a text section for this lesson.',
    pictures_left_out: 'Pictures were left out. The games bring the pictures.',
    diagram_left_out: 'The diagram was left out.', teacher_reads: 'The card will say “Teacher reads”.',
    few_words: 'Add more different words for word games.', few_keys: 'Add key words to give word games more to use.',
    long_item: 'Shorten this item for the board.', one_group: 'The word groups need two to eight categories.',
    no_key: 'A word game may skip this line.', shared_key: 'Two lines share this key word.',
    mixed_forms: 'Read the mixed-order forms before you play.', repeated_item: 'The board asks this item once.',
    long_ask_list: 'The board asks the first 300 items.', name_held: 'Check the flagged names before sharing.',
    limit: 'This text is too long to read.',
  };
  function flag(problem) {
    const level = (problem.severity || problem.level) === 'red' ? 'red' : 'amber';
    const id = String(problem.id || problem.kind || '').replaceAll('-', '_');
    const key = KIND_TEXT[id] || problem.text || 'Check the format of this line.';
    const detail = problem.detail ?? '';
    const message = text(key, {count: detail, name: detail});
    const line = Number(problem.line);
    const label = level === 'red' ? (problem.scope === 'teacher' ? 'Before sharing' : 'Before play or sharing') : 'Advice:';
    return `<li class="cart-flag is-${level}" lang="${esc(document.documentElement.lang || '')}">${icon(level === 'red' ? 'close' : 'spark')}<span><b class="cart-flag-level">${T(label)}</b>
      ${line > 0 ? `<button type="button" class="btn btn-ghost btn-small" data-cart="seek-line" data-line="${line}">${T('Line {line}', {line})}</button>` : ''}${esc(message)}</span></li>`;
  }

  function formChoices() {
    const confirmed = Boolean($('[name="names_confirmed"]')?.checked && nameDecision);
    return {
      source: $('#lesson-source')?.value || '',
      names_confirmed: confirmed ? '1' : '0',
      ...(confirmed ? {name_decision: nameDecision} : {}),
      ages: ($('[name="ages"]:checked')?.value || '').replace('–', '-'),
      level: $('[name="level"]')?.value.trim() || '',
      subject: $('[name="subject"]')?.value || '',
      mode: $('[data-cart="mode"][aria-pressed="true"]')?.dataset.mode || 'paste',
    };
  }

  let checkedText = null;
  function tooLong(value) {
    if (value.length > 2 * MAX_CHARS || new TextEncoder().encode(value).length > MAX_BYTES) return true;
    let count = 0;
    for (const character of value) if (++count > MAX_CHARS) return true;
    return (value.match(/[^\r\n]+(?:\r\n|[\r\n])?|\r\n|[\r\n]/g) || []).length > 3000;
  }
  function saveState() {
    const button = $('[data-cart="save"]'), box = $('#cart-reply'), why = $('#cart-save-why');
    if (!button || !why) return;
    const value = box?.value || '';
    const reason = !value.trim() ? 'Add some lesson text to save.' : tooLong(value) ? 'This text is too long to read.' : '';
    button.setAttribute('aria-disabled', String(Boolean(reason)));
    why.textContent = text(reason);
    why.hidden = !reason;
  }

  const counts = summary => [
    T('{count} words', {count: summary.cards || 0}), T('{count} sentences', {count: summary.sentences || 0}),
    T('{count} questions', {count: summary.questions || 0}),
    summary.prompts ? T('{count} speaking questions', {count: summary.prompts}) : '',
  ].filter(Boolean).join(' · ');

  function marksView(data) {
    const problems = data.problems || [];
    const names = (data.names || []).map(item => typeof item === 'string' ? item : item.name || item.text || '').filter(Boolean);
    const teacherRed = problems.some(problem => problem.severity === 'red' && problem.scope === 'teacher');
    const notices = [
      data.draft ? 'You can save this privately. Fix the marked lines before playing or sharing.' : '',
      teacherRed ? 'Sharing is on hold. You can review the lines and confirm a send to your own board.' : '',
      data.name_hold ? 'Review the possible names before sending or sharing.' : '',
    ].filter(Boolean);
    const titles = (data.title_advice || []).map(item => {
      if (typeof item === 'string') return item;
      return item.id === 'descriptive-title' ? text('Give this lesson a title that names its topic.') : item.text;
    }).filter(Boolean);
    return `${notices.map(notice => `<p class="cart-note">${T(notice)}</p>`).join('')}
      ${names.length ? `<p class="cart-note">${T('Possible names:')} ${esc(names.join(', '))}</p>` : ''}
      ${titles.length ? `<section class="cart-notes"><h4>${T('Title advice')}</h4><ul>${titles.map(item => `<li>${esc(item)}</li>`).join('')}</ul></section>` : ''}
      ${problems.length ? `<ul class="cart-problems">${problems.map(flag).join('')}</ul><button type="button" class="btn btn-outline btn-small" data-cart="copy-fix">${T('Copy a fix request')}</button>` : ''}`;
  }

  function notesView(data, heading) {
    const notes = data.notes || [];
    const leftOut = data.notesLeftOut || 0, shortened = data.notesShortened || 0;
    if (!notes.length && !leftOut && !shortened) return '';
    const level = heading === 'Notes from your chat assistant' && data.lesson ? 'h4' : 'h3';
    return `<section class="cart-notes"><${level}>${T(heading)}</${level}>
      ${notes.length ? `<ul>${notes.map(note => {
        const line = Number(note?.line);
        return `<li>${line > 0 ? `<button type="button" class="btn btn-ghost btn-small" data-cart="seek-line" data-line="${line}">${T('Line {line}', {line})}</button> ` : ''}${esc(typeof note === 'string' ? note : note?.text || '')}</li>`;
      }).join('')}</ul>` : ''}
      ${leftOut ? `<p>${T('{count} notes were left out.', {count: leftOut})}</p>` : ''}
      ${shortened ? `<p>${T('{count} notes were shortened.', {count: shortened})}</p>` : ''}</section>`;
  }

  function selectedBatch(value) {
    if (checkedText !== value || checkedBatch?.candidates?.length < 2) return null;
    return checkedBatch?.candidates?.find(candidate => candidate.index === candidateIndex) || null;
  }

  function loadTextReader() {
    readerLoad ??= import('./vendor/lesson-text-reader.mjs').catch(() => {
      readerLoad = null;
      return null;
    });
    return readerLoad;
  }

  function browserRead(reader, value) {
    const read = reader.readText(value);
    const lines = read.lessons.length > 1 ? value.match(/[^\r\n]+(?:\r\n|[\r\n])?|\r\n|[\r\n]/g) || [] : [];
    const mark = problem => ({...problem, scope: ['blocked-word', 'link', 'email'].includes(problem.id) ? 'consumer' : 'structure'});
    const candidates = read.lessons.map((lesson, index) => {
      const source = read.lessonSources[index];
      const start = source.startLine - 1;
      const next = read.lessonSources[index + 1];
      const raw = lines.length ? lines.slice(start, next ? next.startLine - 1 : lines.length).join('') : value;
      const draft = source.problems.some(problem => problem.severity === 'red');
      let exportText = null;
      if (!draft) {
        try { exportText = reader.toText(lesson); } catch { /* The unrepresentable source stays editable. */ }
      }
      const summary = {cards: lesson.cards.length, sentences: lesson.sentences.length, questions: lesson.questions.length,
        prompts: (lesson.prompts || []).reduce((count, section) => count + section.items.length, 0)};
      return {...source, index, text: raw, lesson, summary, problems: source.problems.map(mark), draft, export_text: exportText};
    });
    return {candidates, reader: read, problems: read.problems.map(mark), draft: candidates.length === 0, browserOnly: true};
  }

  function replyNotes(data) {
    const read = data.reader;
    if (!read) return '';
    const candidateNotes = new Set((read.lessonSources || []).flatMap(source => source.notes || []).map(note => note.line));
    const notes = (read.notes || []).filter(note => !candidateNotes.has(note.line));
    const sourceProblems = new Set(read.lessonSources.flatMap(source => source.problems).map(problem => JSON.stringify(problem)));
    const problems = data.candidates.length ? read.problems.filter(problem => !sourceProblems.has(JSON.stringify(problem))) : [];
    return `${notesView({...read, notes}, 'Notes for the whole reply')}
      ${problems.length ? `<ul class="cart-problems">${problems.map(flag).join('')}</ul>` : ''}`;
  }

  function showCandidate(candidate, proof = '') {
    lastCheck = candidate;
    nameDecision = candidate.name_dismissible ? candidate.name_decision || '' : proof;
    const control = $('.cart-name-confirm');
    if (control) control.hidden = !candidate.name_dismissible;
    const noLesson = 'No lesson was found in this text. Use the sample or template to see the format.';
    $('[data-cart-checked]').innerHTML = candidate.lesson ? resultView(candidate)
      : `<p class="cart-note">${T(noLesson)}</p>${marksView(candidate)}${notesView(candidate, 'Notes from your chat assistant')}`;
    const problems = candidate.problems || [], musts = problems.filter(problem => (problem.severity || problem.level) === 'red').length;
    const asks = candidate.summary?.ask_count ?? candidate.ask_count;
    $('[data-cart-said]').textContent = candidate.lesson ? [Number.isInteger(asks) ? text('{count} things to ask', {count: asks}) : candidate.lesson.title,
      musts ? text('{count} marked lines', {count: musts}) : '',
      problems.length - musts ? text('{count} to check', {count: problems.length - musts}) : ''].filter(Boolean).join(', ') : text(noLesson);
  }

  function resultView(data) {
    const lesson = data.lesson, summary = data.summary || {};
    const taught = esc(lesson.taught_in || 'en'), meanings = esc(lesson.meanings_in || '');
    const previews = [
      ['Words', (lesson.cards || []).map(card => `<strong>${esc(card.word)}</strong>${card.meaning ? ` <span lang="${meanings || taught}">${esc(card.meaning)}</span>` : ''}`)],
      ['Sentences', (lesson.sentences || []).map(item => esc([item.text, ...(item.fills || [])].join(' | ')))],
      ['Questions', (lesson.questions || []).map(item => `${esc(item.q)} <strong>${esc(item.answer)}</strong> ${esc((item.wrong || []).join(' | '))}`)],
      ['True or false', (lesson.true_false || []).flatMap(set => set.items.map(item => `${esc(item.text)} · ${T(item.truth ? 'True' : 'False')}`))],
      ['Pairs', (lesson.pairs || []).flatMap(set => set.items.map(item => esc(`${item.left} | ${item.right.text}`)))],
      ['Sort', (lesson.sorts || []).flatMap(set => set.bins.map(bin => esc([bin.name, ...bin.items.map(item => item.text)].join(' | '))))],
      ['Order', (lesson.orders || []).flatMap(set => set.items.map(item => esc(item.text)))],
      ['Values', (lesson.values || []).flatMap(set => set.items.map(item => esc(`${item.text} | ${item.value} ${set.unit}`)))],
      ['Opinions', (lesson.opinions || []).flatMap(set => [...set.baskets.map(basket => esc(basket.name)), ...set.items.map(item => esc(item.text))])],
      ['Story', (lesson.stories || []).flatMap(set => set.pages.map(esc))],
      ['Word magnets', (lesson.magnets || []).map(set => esc(set.tiles.join(' | ')))],
      ['Speaking questions', (lesson.prompts || []).flatMap(set => set.items.map(item => esc([item.text, item.starter, item.answer].filter(Boolean).join(' | '))))],
    ];
    const fit = data.fit && Number.isInteger(data.fit.native) && Number.isInteger(data.fit.total)
      ? `<p>${T('{native} of {total} games can also use the lesson in their moves.', data.fit)}</p>` : '';
    const asks = summary.ask_count ?? data.ask_count;
    return `<div class="cart-summary"><div class="cart-summary-text"><h3>${esc(lesson.title || text('Untitled lesson'))}</h3>
        <p>${counts(summary)}</p>${Number.isInteger(asks) ? `<p>${T('{count} things to ask', {count: asks})}</p>` : ''}${fit}</div></div>
      ${marksView(data)}
      ${notesView(data, 'Notes from your chat assistant')}
      <div class="cart-columns">${previews.filter(([, items]) => items.length).map(([label, items]) => `<section><h4>${T(label)}</h4><ul class="cart-list" lang="${taught}">${items.map(item => `<li>${item}</li>`).join('')}</ul></section>`).join('')}</div>`;
  }

  async function check(options = {}) {
    clearTimeout(debounce);
    const box = $('#cart-reply'), result = $('[data-cart-result]');
    const value = box?.value || '', request = ++checkRun;
    const long = tooLong(value), local = options.local || !getState().user || long || (waitingForCheck && !options.submit);
    if (!value.trim()) { if (!options.quiet) box?.focus(); return; }
    const reader = local ? await loadTextReader() : null;
    if (local && !reader) {
      if (!options.quiet) toast(long ? 'This text is too long to read.' : 'The lesson text could not be opened.');
      return;
    }
    if (request !== checkRun || !box.isConnected || box.value !== value) return;
    const form = formChoices();
    const requested = selectedBatch(value)?.index;
    let reply;
    const version = editing ? {id: editing.public_id, revision: editing.revision} : {};
    try {
      reply = local ? browserRead(reader, value) : await post('/check', {...form, ...version, text: value,
        ...(requested === undefined ? {} : {candidate: requested})});
    }
    catch (error) { if (!options.quiet) toast(error.message); return; }
    if (request !== checkRun || !box.isConnected || box.value !== value || JSON.stringify(form) !== JSON.stringify(formChoices())) return;
    const candidates = reply.candidates || [];
    const candidate = candidates.find(item => item.index === requested) || candidates[0];
    checkedBatch = reply;
    checkedText = value;
    candidateIndex = candidate?.index ?? null;
    const chooser = candidates.length > 1 ? `<section class="cart-candidates" data-cart-candidates aria-labelledby="cart-candidates-title">
      <h3 id="cart-candidates-title">${T('This text holds {count} lessons', {count: candidates.length})}</h3>
      <label for="cart-candidate">${T('Choose a lesson')}</label><select id="cart-candidate" name="lesson_candidate">${candidates.map(item =>
        `<option value="${item.index}"${item.index === candidateIndex ? ' selected' : ''}>${esc(item.lesson?.title || text('Untitled lesson'))}</option>`).join('')}</select>
      </section>` : '';
    const keepSelectionFocus = document.activeElement?.id === 'cart-candidate';
    result.innerHTML = `${chooser}${replyNotes(reply)}<div class="cart-candidate-preview" data-cart-checked></div>`;
    showCandidate(candidate || reply, form.name_decision || '');
    if (keepSelectionFocus) $('#cart-candidate')?.focus({preventScroll: true});
    saveState();
    if (options.scroll !== false) result.scrollIntoView?.({block: 'start', behavior: 'auto'});
  }

  function markStale() {
    if (checkedText !== $('#cart-reply')?.value) {
      if (checkedBatch?.candidates?.length > 1) {
        checkedBatch = null; candidateIndex = null; lastCheck = null;
        $('[data-cart-result]').replaceChildren();
      }
      nameDecision = '';
      const name = $('[name="names_confirmed"]');
      if (name) name.checked = false;
      const control = $('.cart-name-confirm');
      if (control) control.hidden = true;
    }
    saveState();
    clearTimeout(debounce);
    debounce = setTimeout(() => check({scroll: false, quiet: true}), 600);
  }

  async function post(path, fields) {
    await refreshState();
    const data = new FormData();
    Object.entries(fields).forEach(([key, value]) => data.set(key, value));
    data.set('csrf_token', getState().csrf);
    const response = await fetch(base + '/api/community/lesson-records' + path, {method: 'POST', body: data, credentials: 'same-origin', headers: {'X-Classboard-Form': '1'}});
    const reply = await response.json().catch(() => ({}));
    if (!response.ok) { const error = new Error(reply.error || 'The request could not be completed. Please try again.'); error.reply = reply; error.status = response.status; throw error; }
    return reply;
  }

  // Save: a new cartridge, or a new version of the one this page edits. The reply in this browser is let go once
  // it is saved, and the address becomes the cartridge's own, so a reload opens it.
  async function save() {
    const box = $('#cart-reply'), note = $('[data-cart-saved]');
    const value = box.value;
    const form = formChoices();
    const candidate = selectedBatch(value);
    if (candidate) form.candidate = candidate.index;
    let reply;
    try {
      reply = editing ? await post('/save', {...form, text: value, id: editing.public_id, revision: editing.revision})
        : await post('', {...form, text: value});
    } catch (error) {
      const said = error.reply || {};
      if (editing && error.status === 409 && said.revision) {
        // Changed or archived in another tab or on another device: her text stays in the box (and in this tab, should
        // she reload). Saving again keeps her version over that one, which she now chooses knowingly.
        editing.revision = said.revision;
        keepEdit(editing.public_id, box.value, said.revision, said.status, form);
        toast(said.status === 'archived' ? 'This lesson was archived in another tab. Restore it in My lessons, then save again.'
          : 'This lesson changed in another tab. Your text is still here: check it and save again to keep it.');
        return;
      }
      toast(error.message);
      if (said.problems) await check();
      return;
    }
    const first = !editing;
    if (first && (candidate || box.value !== value)) {
      const message = reply.draft ? 'Saved as a private draft.' : 'Saved in My lessons.';
      if (note) note.innerHTML = `${icon('check')}<span>${esc(reply.title || candidate?.lesson?.title || '')} ${T(message)}</span> <a data-nav class="text-link" href="${esc(url('my-lessons'))}">${T('My lessons')}</a>`;
      toast(message);
      return;
    }
    const teacherRed = reply.problems?.some(problem => problem.severity === 'red' && problem.scope === 'teacher');
    editing = {...(editing || {}), public_id: reply.public_id, revision: reply.revision, version: reply.version, title: reply.title || lastCheck?.lesson?.title || editing?.title};
    if (reply.summary && lastCheck) lastCheck = {...lastCheck, summary: reply.summary};
    dropEdit(reply.public_id);
    $('.cart-kept')?.remove();
    if (first) {
      clearOpenReply();
      $('.cart-draft-choices')?.remove();
      $$('[data-cart="sample"],[data-cart="template"]').forEach(button => button.remove());
      selectedLesson(reply.public_id);
      history.replaceState(history.state, '', editorPath());
    } else {
      const heading = $('.cart-head h1');
      if (heading && editing.title) heading.textContent = editing.title;
    }
    if (note) note.innerHTML = `${icon('check')}<span>${T(reply.draft ? 'Saved as a private draft.' : first ? 'Saved in My lessons.' : 'Saved.')}</span> <a data-nav class="text-link" href="${esc(url('my-lessons'))}">${T('My lessons')}</a>
      ${reply.draft ? '' : `<button type="button" class="btn btn-primary btn-small" data-cart="insert">${icon('play')}${T('Try it in a game')}</button>
      ${reply.name_hold ? '' : transferActions(reply.public_id, {share: !teacherRed})}
      ${!reply.name_hold && !teacherRed ? listingLink(reply.public_id) : ''}`}`;
    if ((reply.draft || candidate) && $('#cart-reply')?.isConnected) await check({scroll: false, quiet: true});
    if (first) waitingForCheck = false;
  }

  // ----- Insert into --------------------------------------------------------------------------------------------
  // In version 1 only the owner's Game carousel games that declare the classboard-cartridge line take cartridges.
  // A ready game is a ▶ button that opens the full-screen play sheet with this cartridge; the others say why not.
  const REASONS = {cards: 'Needs {count} words', pictures: 'Needs {count} words with pictures', meanings: 'Needs {count} words with meanings',
    both: 'Needs {count} words with pictures and meanings', sentences: 'Needs {count} sentences', gaps: 'Needs {count} sentences with a gap',
    questions: 'Needs {count} questions'};
  // Messages about the dialog are said inside it: the page's toast sits under the dialog's backdrop.
  function sayIn(dialog, message) {
    const said = $('[data-cart-insert-said]', dialog);
    if (said) said.textContent = text(message);
  }
  async function fillInsert(dialog, id, title, summary) {
    const body = $('[data-cart-insert-body]', dialog);
    body.setAttribute('aria-busy', 'true');
    let games;
    try { games = (await api('cartridge-games')).games || []; }
    catch (error) {
      // A failed lookup is never "no games": say what happened and offer the way on.
      body.removeAttribute('aria-busy');
      body.innerHTML = `<div class="cart-insert-empty"><p>${T(error.status === 401 ? 'Your sign-in has ended. Sign in again to see your games.' : 'The request could not be completed. Please try again.')}</p>
        ${error.status === 401 ? signInLink() : `<button type="button" class="btn btn-outline" data-cart-retry>${T('Try again')}</button>`}</div>`;
      ($('button, a', body) || $('[data-cart-close]', dialog))?.focus();
      return;
    }
    const tiles = games.map(game => {
      const reason = window.CBGBoardMessages ? CBGBoardMessages.fits(game.cartridge, summary) : null;
      const picture = gameCover(game,'cart-game-blank','loading="lazy"');
      return reason
        ? `<li class="cart-game is-off"><span class="cart-game-pic">${picture}</span><b>${esc(game.title)}</b><small>${T(REASONS[reason.kind] || 'Needs {count} words', {count: reason.count})}</small></li>`
        : `<li class="cart-game"><button type="button" data-action="quickplay" data-slug="${esc(game.slug)}" data-cartridge="${esc(id)}" data-lesson-record="1" ${A('Play {game} with “{title}”', {game: game.title, title})}><span class="cart-game-pic">${picture}${icon('play')}</span><b>${esc(game.title)}</b><small>${T('Ready to play')}</small></button></li>`;
    }).join('');
    body.removeAttribute('aria-busy');
    body.innerHTML = tiles ? `<ul class="cart-games">${tiles}</ul>`
      : `<div class="cart-insert-empty"><p>${T('No games take lessons yet.')}</p>${(summary?.questions || 0) > 0
        ? `<button type="button" class="btn btn-outline" data-cart-quiz="${esc(id)}">${icon('copy')}${T('Copy questions for the free starter quiz')}</button>
           <p class="cart-quiz-next" data-cart-quiz-next hidden><span data-cart-quiz-how></span>
           <a class="text-link" href="${esc(base + '/starter-quizzes/cbg-quiz/')}" target="_blank" rel="noopener">${T('Open the free starter quiz')}</a></p>` : ''}</div>`;
    ($('button', body) || $('[data-cart-close]', dialog))?.focus();
  }
  async function insertInto(id, title, summary, opener) {
    const dialog = document.createElement('dialog');
    dialog.className = 'cart-insert';
    dialog.setAttribute('aria-labelledby', 'cart-insert-title');
    dialog.innerHTML = `<div class="dialog-head"><h2 id="cart-insert-title">${T('Try “{title}” in a game', {title})}</h2>
      <button type="button" class="close-dialog" data-cart-close ${A('Close')}>${icon('close')}</button></div><div class="cart-insert-body" data-cart-insert-body aria-busy="true"></div>
      <p class="cart-insert-said" role="status" data-cart-insert-said></p>`;
    // A game opened from here hands focus back to this dialog's opener (app.js closeQuickPlay), not to its tile.
    dialog.cbgOpener = opener;
    dialog.cbgFill = () => fillInsert(dialog, id, title, summary);
    document.body.append(dialog);
    dialog.addEventListener('close', () => { dialog.remove(); if (opener?.isConnected) opener.focus(); });
    dialog.showModal();
    await dialog.cbgFill();
  }
  function tryLesson(id, title, summary, opener) {
    const fallback = () => insertInto(id, title, summary, opener);
    return preview ? preview.open({id, post, opener, fallback}) : fallback();
  }
  function listingLink(id) {
    if (!libraryOpen) return '';
    return `<a class="btn btn-ghost btn-small" data-lesson-listing="${esc(id)}"
      href="${esc(base + '/dashboard/lesson-listing?lang=' + getLanguage())}">${T('Add to the library')}</a>`;
  }
  document.addEventListener('click', event => {
    const listing = event.target.closest?.('[data-lesson-listing]');
    if (!listing) return;
    try { sessionStorage.setItem('cbg-lesson-listing-selection', listing.dataset.lessonListing); } catch {}
  });
  function transferActions(id, {share = true} = {}) {
    if (cleanInstance) return '';
    return `<a class="btn btn-ghost btn-small" href="${esc(base + '/send')}">${T('Send to a board')}</a>
      ${share ? `<button type="button" class="btn btn-ghost btn-small" data-lesson-share="${esc(id)}">${T('Share a lesson')}</button>` : ''}`;
  }
  // The free starter quiz reads questions as [{question, answers, correctAnswerId}] and shuffles answers itself.
  function toFreeQuiz(cartridge) {
    return cartridge.questions.map((question, n) => ({id: 'cartridge-' + (n + 1), question: question.q,
      answers: [{id: 'a1', text: question.answer}, ...question.wrong.map((wrong, i) => ({id: 'a' + (i + 2), text: wrong}))],
      correctAnswerId: 'a1', category: cartridge.title, difficulty: 'easy', enabled: true, explanation: ''}));
  }
  // Clipboard refused: the text is shown, selected, to copy by hand.
  function showToCopy(where, value) {
    const box = document.createElement('textarea');
    box.className = 'cart-copy-box'; box.readOnly = true; box.rows = 6; box.value = value;
    box.setAttribute('aria-label', text('Select and copy this text.'));
    where.querySelector('.cart-copy-box')?.remove();
    where.append(box); box.focus(); box.select();
  }
  async function copyQuiz(button) {
    const dialog = button.closest('.cart-insert');
    let played;
    try { played = await post('/play', {id: button.dataset.cartQuiz}); }
    catch (error) { sayIn(dialog, error.message || 'The request could not be completed. Please try again.'); return; }
    const value = JSON.stringify(toFreeQuiz(played.cartridge), null, 2);
    const next = button.parentElement.querySelector('[data-cart-quiz-next]'), how = next?.querySelector('[data-cart-quiz-how]');
    let copied = true;
    try { await navigator.clipboard.writeText(value); } catch { copied = false; }
    if (how) how.textContent = text(copied ? 'Open the free starter quiz, choose Question Manager, then Import JSON, and paste them.'
      : 'Copy the questions below, then open the free starter quiz, choose Question Manager, then Import JSON, and paste them.');
    if (next) next.hidden = false;
    if (copied) { sayIn(dialog, 'Questions copied.'); return; }
    sayIn(dialog, 'Clipboard access was unavailable. Select and copy the text manually.');
    showToCopy(button.parentElement, value);
  }
  // A ready game closes the dialog first, so the full-screen sheet is never under it.
  document.addEventListener('click', event => {
    const dialog = event.target.closest?.('.cart-insert'); if (!dialog) return;
    if (event.target.closest('[data-cart-close]')) { dialog.close(); return; }
    if (event.target.closest('[data-cart-retry]')) { dialog.cbgFill?.(); return; }
    if (event.target.closest('[data-action="quickplay"]')) dialog.close();
    const quiz = event.target.closest('[data-cart-quiz]');
    if (quiz) copyQuiz(quiz);
  });

  // ----- My lessons ----------------------------------------------------------------------------------------
  function row(item, archived) {
    const summary = item.summary || {};
    const day = String(item.updated_at || '').slice(0, 10);
    const actions = archived
      ? `<button type="button" class="btn btn-outline btn-small" data-cart-row="restore">${T('Restore')}</button>
         <button type="button" class="btn btn-ghost btn-small" data-cart-row="download-text">${T('Download as text')}</button>
         <button type="button" class="btn btn-ghost btn-small" data-cart-row="delete">${T('Delete lesson')}</button>`
      : `${item.draft ? '' : `<button type="button" class="btn btn-primary btn-small" data-cart-row="insert">${icon('play')}${T('Try it in a game')}</button>`}
         <button type="button" class="btn btn-outline btn-small" data-cart-row="edit">${T('Edit')}</button>
         ${item.draft ? '' : transferActions(item.public_id) + listingLink(item.public_id)}
         <button type="button" class="btn btn-ghost btn-small" data-cart-row="copy-text">${icon('copy')}${T('Copy as text')}</button>
         <button type="button" class="btn btn-ghost btn-small" data-cart-row="download-text">${T('Download as text')}</button>
         <button type="button" class="btn btn-ghost btn-small" data-cart-row="archive">${T('Archive lesson')}</button>`;
    return `<li class="cart-row" data-cart-id="${esc(item.public_id)}" data-revision="${esc(item.revision)}" data-title="${esc(item.title)}">
      <span class="cart-cover is-small" aria-hidden="true">${icon('file')}</span>
      <div class="cart-row-text"><b>${esc(item.title)}</b><small>${counts(summary)}${/^\d{4}-\d{2}-\d{2}$/.test(day) ? ` · ${T('Updated {date}', {date: dateLabel(day)})}` : ''}</small>
        <small>${T(archived ? 'Archived' : item.draft ? 'Draft' : item.listing_status || 'Private')}</small></div>
      <div class="cart-row-actions">${actions}</div></li>`;
  }

  async function listPage() {
    dropOtherEdits();
    const [active, archived] = await Promise.all([api('my-lessons'), api('my-lessons?archived=1')]);
    listed.clear();
    active.lessons.forEach(item => listed.set(item.public_id, item));
    const rows = active.lessons.filter(item => !item.draft).map(item => row(item, false)).join('');
    const drafts = active.lessons.filter(item => item.draft).map(item => row(item, false)).join('');
    const kept = archived.lessons.map(item => row(item, true)).join('');
    function lane(label, contents, open = false) {
      return `<details class="cart-again"${open ? ' open' : ''}><summary>${T(label)}</summary><div class="cart-lane">${contents}</div></details>`;
    }
    const organize = base + '/dashboard/lesson-organize?lang=' + getLanguage();
    const listing = base + '/dashboard/lesson-listing?lang=' + getLanguage();
    return `<section class="cart-page"><div class="wrap">
      <div class="cart-list-head"><div class="cart-head"><span class="cart-mark" aria-hidden="true">${icon('file')}</span><h1>${T('My lessons')}</h1></div>
        <a class="btn btn-primary" data-nav href="${esc(url('make-lesson'))}">${icon('plus')}${T('Make a lesson')}</a></div>
      ${libraryOpen ? `<nav class="row cart-lesson-organize" ${A('Organize lessons')}>
        <a href="${esc(listing)}">${T('Add to the library')}</a>
        <a href="${esc(organize + '#lesson-organize-classes')}">${T('My classes')}</a>
        <a href="${esc(organize + '#lesson-organize-playlists')}">${T('Saved Playlists')}</a>
      </nav>` : ''}
      <form class="cart-lesson-search" method="post" action="${esc(base + '/api/community/lesson-records/search')}"
        data-lesson-owner-search
        data-loading="${esc(text('Looking for lessons…'))}"
        data-count="${esc(text('Matches found ({count})'))}"
        data-empty="${esc(text('No lessons found.'))}"
        data-error="${esc(text('The request could not be completed. Please try again.'))}">
        <input type="hidden" name="csrf_token" value="${esc(getState().csrf || '')}">
        <label class="field">${T('Search my lessons')} <input name="query" type="search" maxlength="100" autocomplete="off"></label>
        <div class="row">
          <button class="btn btn-primary btn-small" type="submit">${T('Search')}</button>
          <button class="btn btn-outline btn-small" type="button" data-lesson-owner-clear hidden>${T('Clear search')}</button>
        </div>
        <p role="status"></p>
      </form>
      ${lane('Drafts', `${loadReply() ? `<a data-nav href="${esc(url('make-lesson'))}">${T('Continue your draft')}</a>` : ''}
        ${drafts ? `<ul class="cart-rows" data-lesson-owner-rows="drafts">${drafts}</ul>` : `<p>${T('No saved drafts yet.')}</p>`}`, Boolean(drafts))}
      ${lane('My lessons', rows ? `<ul class="cart-rows" data-lesson-owner-rows="active">${rows}</ul>` : `<p>${T('Your lessons will live here.')}</p>${guideLink()}`, true)}
      ${libraryOpen ? lane('Saved', `<a href="${esc(organize + '#lesson-organize-saved')}">${T('View saved lessons')}</a>`)
        + lane('Collections', `<a href="${esc(organize + '#lesson-organize-collections')}">${T('View lesson collections')}</a>`) : ''}
      ${kept ? `<details class="cart-archived"><summary>${T('Archived lessons ({count})', {count: Math.max(Number(active.archived) || 0, archived.lessons.length)})}</summary><ul class="cart-rows" data-lesson-owner-rows="archived">${kept}</ul></details>` : ''}
    </div></section>`;
  }

  async function rowAction(button) {
    const item = button.closest('[data-cart-id]'), id = item.dataset.cartId, title = item.dataset.title, action = button.dataset.cartRow;
    if (action === 'edit') { selectedLesson(id); location.assign(editorPath()); return; }
    if (action === 'insert') { await tryLesson(id, title, listed.get(id)?.summary, button); return; }
    if (action === 'copy-text' || action === 'download-text') {
      let saved;
      try { saved = await post('/open', {id}); }
      catch (error) { toast(error.message || 'The request could not be completed. Please try again.'); return; }
      const exported = canonicalExport(saved);
      if (!exported) { toast(EXPORT_HOLD); return; }
      if (action === 'download-text') { CBGLessonText.download(exported, saved.title); return; }
      try { await navigator.clipboard.writeText(exported); toast('Lesson copied as text.'); }
      catch { toast('Clipboard access was unavailable. Select and copy the text manually.'); showToCopy(item, exported); }
      return;
    }
    if (action === 'archive' && !confirm(text('Archive “{title}”?', {title}))) return;
    if (action === 'delete' && !confirm(text('Delete “{title}” for good? Its code stops working and boards drop it.', {title}))) return;
    const activeRows = () => $$('.cart-rows > .cart-row').filter(row => !row.closest('.cart-archived'));
    const place = activeRows().indexOf(item);
    try {
      await post('/' + action, {id, revision: item.dataset.revision});
      if (action === 'delete') dropEdit(id);
      const messages = {archive: 'Archived “{title}”.', restore: 'Restored “{title}”.', delete: 'Deleted “{title}”.'};
      toast(text(messages[action], {title}));
      await render();
      const active = activeRows();
      const next = action === 'restore' ? $(`[data-cart-id="${CSS.escape(id)}"]`) : active[Math.min(Math.max(place, 0), active.length - 1)];
      (next?.querySelector('[data-cart-row="insert"], [data-cart-row="edit"]') || $('.cart-list-head .btn') || $('#main h1'))?.focus();
    } catch (error) {
      toast(error.message);
      if (error.status === 409) await render();
    }
  }

  // ----- events -------------------------------------------------------------------------------------------
  function busy(button) {
    if (button.getAttribute('aria-busy') === 'true') return true;
    button.setAttribute('aria-busy', 'true');
    return false;
  }
  function idle(button) { button.removeAttribute('aria-busy'); }
  // The box gets new text as one edit the browser can undo (Ctrl+Z / ⌘Z) where it allows that.
  function fillBox(box, value) {
    box.focus();
    box.select();
    let done = false;
    try { done = value ? document.execCommand('insertText', false, value) : document.execCommand('delete'); } catch { done = false; }
    if (!done || box.value !== value) box.setRangeText(value, 0, box.value.length, 'end');
    if (!editing) saveOpenReply(box.value);
    prefillClass(box.value);
    markStale();
  }
  function redrawPrompt() {
    const box = $('[data-cart-prompt]'); if (!box) return;
    const c = choices();
    for (const name of ['ages', 'level', 'subject', 'words', 'meanings']) {
      const selector = name === 'ages' ? '[name="ages"]:checked' : `[name="${name}"]`;
      if ($(selector)) c[name] = $(selector).value;
    }
    box.textContent = promptText(c, c.promptLang); box.lang = c.promptLang;
  }
  function prefillClass(value, reset = false) {
    const {ages, level, subject, words, meanings} = choices();
    const fields = {...(reset ? {ages, level, subject, words, meanings} : {}), ...CBGLessonText.classFields(value, SUBJECTS)};
    for (const [name, chosen] of Object.entries(fields)) {
      if (name === 'ages') {
        const band = $('[data-class-ages]');
        const radio = `[name="ages"][value="${CSS.escape(chosen)}"]`;
        if (band && !$(radio, band)) band.insertAdjacentHTML('beforeend', chip('ages', chosen, esc(chosen), false));
        if (band) $(radio, band).checked = true;
      } else {
        const field = $(`[name="${name}"]`);
        if (field) field.value = chosen;
      }
    }
    redrawPrompt();
  }
  async function readTextFile(file) {
    const box = $('#cart-reply');
    if (!box) return;
    try {
      const value = await CBGLessonText.fromFile(file);
      if (!box.isConnected || (box.value.trim() && box.value !== value && !confirm(text('Replace the text in the box?')))) return;
      waitingForCheck = true;
      fillBox(box, value);
    } catch {
      toast('The lesson text could not be opened.');
    }
  }
  document.addEventListener('dragover', event => {
    if (event.target.id === 'cart-reply' && event.dataTransfer?.types.includes('Files')) event.preventDefault();
  });
  document.addEventListener('drop', event => {
    if (event.target.id !== 'cart-reply' || !event.dataTransfer?.types.includes('Files')) return;
    event.preventDefault();
    const files = event.dataTransfer.files;
    if (files.length === 1) readTextFile(files[0]);
    else toast('Choose one text file.');
  });
  document.addEventListener('change', event => {
    const form = event.target.closest('[data-cart-form]'); if (!form || view() !== 'make-lesson') return;
    const {name, value} = event.target;
    if (name === 'lesson_text_file') {
      const file = event.target.files[0];
      event.target.value = '';
      if (file) readTextFile(file);
      return;
    }
    if (name === 'lesson_candidate') {
      const box = $('#cart-reply');
      if (!box || checkedText !== box.value) return;
      const candidate = checkedBatch?.candidates?.find(item => item.index === Number(value));
      if (!candidate) return;
      checkRun++;
      candidateIndex = candidate.index;
      const names = $('[name="names_confirmed"]');
      if (names) names.checked = false;
      $('[data-cart-saved]').replaceChildren();
      prefillClass(candidate.text, true);
      showCandidate(candidate);
      markStale();
      return;
    }
    if (name === 'lesson_section') {
      const box = $('#cart-reply');
      const section = SECTIONS.find(([id]) => id === value);
      if (!section || !box) return;
      const baseText = box.value.trim() || 'LESSON\nTitle: ';
      const block = `\n${section[0]}\n${section[2]}\nEND LESSON`;
      fillBox(box, baseText.replace(/\s*END LESSON\s*$/i, '') + block);
      event.target.value = '';
      return;
    }
    if (['ages', 'meanings', 'words', 'questions', 'source', 'subject'].includes(name)) saveDraft({[name]: name === 'questions' ? Number(value) : value});
    if (name === 'source') $('.cart-pages', form).hidden = value !== 'pdf';
    if (['ages', 'subject', 'provenance', 'names_confirmed'].includes(name)) markStale();
    redrawPrompt();
  });
  document.addEventListener('input', event => {
    if (view() !== 'make-lesson') return;
    const {name, value} = event.target;
    if (name === 'from' || name === 'to') { saveDraft({[name]: value.replace(/\D/g, '').slice(0, 4)}); redrawPrompt(); }
    if (name === 'level') { saveDraft({level: value}); redrawPrompt(); markStale(); }
    // Only a new cartridge's reply is kept in this tab; a saved one lives in My cartridges.
    if (event.target.id === 'cart-reply') {
      if (event.inputType === 'insertFromPaste') {
        prefillClass(value);
      }
      if (!editing) saveOpenReply(value);
      markStale();
    }
  });
  const EXPORT_HOLD = 'Check the lesson and fix any marked lines before copying or downloading it.';

  function canonicalExport(result) {
    if (!result || result.name_hold || result.problems?.some(mark => mark.severity === 'red')) return '';
    return typeof result.export_text === 'string' ? result.export_text : '';
  }

  async function editableTextExport() {
    const value = $('#cart-reply')?.value || '';
    if (!value.trim()) return null;
    const checked = checkedText === value ? lastCheck : null;
    let result = checked;
    if (getState().user) {
      if (!checked || checkedBatch?.browserOnly) return null;
    } else if (!checked) {
      const reader = await loadTextReader();
      const candidates = reader ? browserRead(reader, value).candidates : [];
      if (candidates.length === 1) result = candidates[0];
    }
    const exported = canonicalExport(result);
    return exported ? {value: exported, title: result.lesson?.title || editing?.title} : null;
  }
  document.addEventListener('click', async event => {
    const guideAnchor = event.target.closest('a[href$="#lesson-guide"]');
    if (guideAnchor && $('#lesson-guide')) {
      event.preventDefault();
      $('#lesson-guide').open = true;
      $('#lesson-guide summary').focus();
      return;
    }
    const target = event.target.closest('[data-cart]'); if (!target || view() !== 'make-lesson') return;
    const action = target.dataset.cart, c = choices();
    if (action === 'use-received-draft' || action === 'use-previous-draft') {
      if (editing || $('[data-cart="save"][aria-busy="true"]')) return;
      const state = loadReceived();
      const active = action === 'use-previous-draft' ? null : Number(target.dataset.draft);
      if (active !== null && !state.drafts.some(draft => draft.id === active)) return;
      keepReceived({...state, active});
      await render();
      $('#cart-reply')?.focus();
      return;
    }
    if (action === 'copy-text') {
      const exported = await editableTextExport();
      if (!exported) { toast(EXPORT_HOLD); return; }
      const {value} = exported;
      try { await navigator.clipboard.writeText(value); toast('Lesson copied as text.'); }
      catch { toast('Clipboard access was unavailable. Select and copy the text manually.'); showToCopy(target.parentElement, value); }
      return;
    }
    if (action === 'download-text') {
      const exported = await editableTextExport();
      if (exported) CBGLessonText.download(exported.value, exported.title);
      else toast(EXPORT_HOLD);
      return;
    }
    if (action === 'mode') {
      $$('[data-cart="mode"]').forEach(button => button.setAttribute('aria-pressed', String(button === target)));
      $$('[data-lesson-mode]').forEach(panel => { panel.hidden = panel.dataset.lessonMode !== target.dataset.mode; });
      if (target.dataset.mode === 'type' && !$('#cart-reply').value.trim()) fillBox($('#cart-reply'), prompts().template.replace(/\{\w+\}/g, ''));
      else markStale();
      return;
    }
    if (action === 'seek-line') {
      const box = $('#cart-reply'), lines = box.value.split('\n'), index = Number(target.dataset.line) - 1;
      const start = lines.slice(0, index).reduce((length, line) => length + line.length + 1, 0);
      box.focus();
      box.setSelectionRange(start, start + (lines[index]?.length || 0));
      return;
    }
    if (action === 'copy-fix') {
      const problems = lastCheck?.problems || [];
      const lines = problems.map(problem => {
        const id = String(problem.id || problem.kind || '').replaceAll('-', '_');
        const message = text(KIND_TEXT[id] || 'Check the format of this line.', {count: problem.detail ?? ''});
        return problem.line ? `${text('Line {line}', {line: problem.line})} ${message}` : message;
      });
      const request = [text('Please fix these lines and send the whole lesson again in one block.'), ...lines].join('\n');
      try { await navigator.clipboard.writeText(request); toast('Fix request copied.'); }
      catch { showToCopy(target.parentElement, request); }
      return;
    }
    if (action === 'prompt-lang') {
      saveDraft({promptLang: target.dataset.lang});
      $$('[data-cart="prompt-lang"]').forEach(button => button.setAttribute('aria-pressed', String(button === target)));
      redrawPrompt(); return;
    }
    if (action === 'copy-prompt') {
      if (c.source === 'pdf' && Boolean(c.from) !== Boolean(c.to)) {
        toast('Add both page numbers, or leave both empty.');
        $(`[name="${c.from ? 'to' : 'from'}"]`)?.focus();
        return;
      }
      try { await navigator.clipboard.writeText(promptText(c, c.promptLang)); toast('Prompt copied. Paste it into your chat assistant and add your pages.'); }
      catch { const see = $('.cart-see'); if (see) see.open = true; toast('Clipboard access was unavailable. Select and copy the text manually.'); }
      return;
    }
    if (action === 'paste') {
      const box = $('#cart-reply');
      let value;
      try { value = await navigator.clipboard.readText(); } catch { box.focus(); toast('Press Ctrl+V (⌘V on a Mac) to paste.'); return; }
      if (box.value.trim() && !confirm(text('Replace the text in the box?'))) return;
      fillBox(box, String(value || ''));
      return;
    }
    if (action === 'sample' || action === 'template') {
      if (editing && action === 'sample') return;
      const data = prompts(), box = $('#cart-reply');
      if (box.value.trim() && !confirm(text('Replace the text in the box?'))) return;
      const meanings = c.meanings === 'none' ? '' : c.meanings;
      const value = String((data && data[action]) || '').replace('{taught_line}', c.words && c.words !== 'English' ? `Taught in: ${c.words}\n` : '')
        .replace('{meanings_line}', meanings ? `Meanings in: ${meanings}\n` : '');
      if (action === 'sample') $('#lesson-source').value = 'teacher-notes';
      fillBox(box, value);
      return;
    }
    if (action === 'use-saved' && editing) {
      if (!confirm(text('Replace the text in the box?'))) return;
      dropEdit(editing.public_id); await render(); $('#cart-reply')?.focus(); return;
    }
    // A button stays focused while it works (aria-busy, repeat taps ignored), so a keyboard or clicker keeps its place.
    if (action === 'check') { if (busy(target)) return; try { await check({submit: true}); } finally { idle(target); } }
    if (action === 'save') {
      if (target.getAttribute('aria-disabled') === 'true') { const why = $('#cart-save-why'); if (why?.textContent) toast(why.textContent); return; }
      if (busy(target)) return;
      try { await save(); } finally { idle(target); }
    }
    if (action === 'insert' && editing) await tryLesson(editing.public_id, lastCheck?.lesson?.title || editing.title || '', lastCheck?.summary, target);
  });
  document.addEventListener('click', async event => {
    const button = event.target.closest('[data-cart-row]'); if (!button || view() !== 'my-lessons') return;
    if (busy(button)) return;
    try { await rowAction(button); } finally { idle(button); }
  });

  return {page, listPage, discardDraftMemory, play: (id, into) => post('/play', {id, into})};
};
