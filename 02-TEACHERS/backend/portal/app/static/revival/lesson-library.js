'use strict';

(() => {
  const library = document.querySelector('[data-lesson-library]');
  if (!library) return;
  const find = name => library.querySelector(`[data-library-${name}]`);
  const form = find('search');
  const input = form.elements.query;
  const suggestions = document.getElementById('lesson-library-suggestions');
  const status = find('status');
  const tiers = ['exact', 'close', 'related'];
  const filterKeys = new Set(['grade', 'level', 'lesson_type', 'fits', 'subject', 'meaning', 'language',
    'reviewed', 'topic', 'grammar', 'phonics', 'series', 'publisher', 'book', 'unit']);
  const locked = JSON.parse(library.dataset.lockedFilters);
  const filters = new Map();
  const ignored = new Set();
  const locale = library.dataset.uiLanguage;
  let taxonomy = [];
  let matches = [];
  let activeOption = -1;
  let suggestionTimer;
  let request;
  let page = 1;
  let repair = null;
  let submitted = null;

  function normalize(value) {
    return String(value).normalize('NFKC').trim().replace(/\s+/g, ' ').toLocaleLowerCase(locale);
  }

  function label(template, key, value) {
    return template.replace(`{${key}}`, () => value);
  }

  function optionValue(value) {
    return ['string', 'number', 'boolean'].includes(typeof value) && /^[A-Za-z0-9_.-]{1,100}$/.test(String(value));
  }

  const address = new URL(window.location.href);
  for (const [param, value] of address.searchParams) {
    const facet = param.startsWith('f.') ? param.slice(2) : '';
    if (filterKeys.has(facet) && !(facet in locked) && optionValue(value)) {
      if (!filters.has(facet)) filters.set(facet, new Set());
      filters.get(facet).add(value);
    }
  }

  function saveFilterAddress() {
    const here = new URL(window.location.href);
    for (const key of [...here.searchParams.keys()]) {
      if (key.startsWith('f.')) here.searchParams.delete(key);
    }
    for (const [facet, values] of filters) {
      for (const value of values) here.searchParams.append(`f.${facet}`, value);
    }
    history.replaceState(history.state, '', here);
  }

  function toggleFilter(facet, value, on) {
    if (!filterKeys.has(facet) || facet in locked || !optionValue(value)) return;
    if (!filters.has(facet)) filters.set(facet, new Set());
    const values = filters.get(facet);
    if (on) values.add(String(value));
    else values.delete(String(value));
    if (!values.size) filters.delete(facet);
  }

  function closeSuggestions() {
    clearTimeout(suggestionTimer);
    suggestions.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    activeOption = -1;
  }

  function queueSuggestions() {
    closeSuggestions();
    if (input.value.trim()) suggestionTimer = setTimeout(showSuggestions, 300);
  }

  function showSuggestions() {
    const text = normalize(input.value);
    matches = text
      ? taxonomy.filter(item => [item.label, ...(item.forms ?? [])].some(form => normalize(form).startsWith(text))).slice(0, 7)
      : [];
    closeSuggestions();
    suggestions.replaceChildren();
    for (const [index, item] of matches.entries()) {
      const option = document.createElement('li');
      option.id = `lesson-library-option-${index}`;
      option.dataset.option = index;
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', 'false');
      option.textContent = Number.isInteger(item.count) ? `${item.label} (${item.count})` : item.label;
      suggestions.append(option);
    }
    if (matches.length) {
      suggestions.hidden = false;
      input.setAttribute('aria-expanded', 'true');
    }
  }

  function chooseSuggestion(index) {
    const item = matches[index];
    if (!item) return;
    toggleFilter(item.facet, item.value, true);
    input.value = item.label;
    ignored.clear();
    repair = null;
    closeSuggestions();
    input.focus({preventScroll: true});
    void submitSearch();
  }

  input.addEventListener('input', event => {
    repair = null;
    ignored.clear();
    if (!event.isComposing) queueSuggestions();
  });
  input.addEventListener('compositionend', queueSuggestions);
  input.addEventListener('blur', closeSuggestions);
  input.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'Escape') {
      closeSuggestions();
      return;
    }
    if (suggestions.hidden) return;
    if (event.key === 'Enter' && activeOption >= 0) {
      event.preventDefault();
      chooseSuggestion(activeOption);
      return;
    }
    if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
    event.preventDefault();
    const movement = event.key === 'ArrowDown' ? 1 : -1;
    activeOption = activeOption < 0 && movement < 0
      ? matches.length - 1 : (activeOption + movement + matches.length) % matches.length;
    for (const [index, option] of [...suggestions.children].entries()) {
      option.setAttribute('aria-selected', String(index === activeOption));
    }
    input.setAttribute('aria-activedescendant', suggestions.children[activeOption].id);
  });
  suggestions.addEventListener('pointerdown', event => event.preventDefault());
  suggestions.addEventListener('click', event => {
    const option = event.target.closest('[data-option]');
    if (option) chooseSuggestion(Number(option.dataset.option));
  });

  function pill(text, name, action) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-outline btn-small';
    button.textContent = text;
    button.setAttribute('aria-label', name);
    button.addEventListener('click', action);
    return button;
  }

  function renderPills(pills) {
    const target = find('reading');
    target.replaceChildren();
    for (const item of pills) {
      if (typeof item.label !== 'string' || typeof item.key !== 'string') continue;
      const [kind, section, suggestedValue] = item.key.split(':');
      const facet = item.facet ?? (kind === 'concept' ? section : kind);
      const fallback = kind === 'concept' ? suggestedValue : section;
      const value = typeof (item.value ?? fallback) === 'string' ? (item.value ?? fallback).replaceAll(' ', '-') : item.value;
      if (item.locked || facet in locked) {
        const span = document.createElement('span');
        span.className = 'lesson-library-locked';
        span.textContent = item.label;
        target.append(span);
        continue;
      }
      target.append(pill(item.label, label(library.dataset.selectionLabel, 'label', item.label), () => {
        ignored.add(item.key);
        toggleFilter(facet, value, false);
        input.focus({preventScroll: true});
        void submitSearch();
      }));
      if (filterKeys.has(facet) && optionValue(value) && !filters.get(facet)?.has(String(value))) {
        const only = label(library.dataset.onlyLabel, 'label', item.label);
        target.append(pill(only, label(library.dataset.readingLabel, 'label', item.label), () => {
          toggleFilter(facet, value, true);
          input.focus({preventScroll: true});
          void submitSearch();
        }));
      }
    }
    target.hidden = !target.childElementCount;
  }

  function renderFilters(groups) {
    const panel = find('filters');
    const list = find('filter-list');
    list.replaceChildren();
    for (const group of groups) {
      if (!filterKeys.has(group.key) || group.key in locked || !Array.isArray(group.options)) continue;
      const fieldset = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = group.label;
      fieldset.append(legend);
      for (const item of group.options) {
        if (!optionValue(item.value)) continue;
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = filters.get(group.key)?.has(String(item.value)) ?? false;
        checkbox.addEventListener('change', () => {
          toggleFilter(group.key, item.value, checkbox.checked);
          for (const count of list.querySelectorAll('[data-filter-count]')) count.hidden = true;
        });
        const option = document.createElement('label');
        option.append(checkbox, ` ${item.label}`);
        if (!filters.has(group.key) && Number.isInteger(item.count)) {
          const count = document.createElement('span');
          count.dataset.filterCount = '';
          count.textContent = ` (${item.count})`;
          option.append(count);
        }
        fieldset.append(option);
      }
      list.append(fieldset);
    }
    panel.hidden = !list.childElementCount;
  }

  function renderRow(row) {
    if (!optionValue(row.id) || typeof row.title !== 'string') return null;
    const card = find('row-template').content.firstElementChild.cloneNode(true);
    const link = card.querySelector('[data-library-lesson-link]');
    const destination = new URL(`${library.dataset.entryBase}${encodeURIComponent(row.id)}`, window.location.origin);
    if (destination.origin !== window.location.origin) return null;
    link.href = destination.href;
    link.textContent = row.title;
    const attach = (selector, text) => {
      const element = card.querySelector(`[data-library-${selector}]`);
      if (typeof text === 'string' && text) {
        element.textContent = text;
        element.hidden = false;
      }
    };
    attach('summary', [row.subject, row.level, row.age, row.summary_text].filter(value => typeof value === 'string' && value).join(' · '));
    attach('section-counts', row.section_counts);
    attach('snippet', row.missing_label || row.snippet);
    attach('fit', row.fit);
    attach('alignment', row.aligned_to);
    attach('trust', row.badge);
    attach('similar', row.similar_label);
    return card;
  }

  function renderCategories(items) {
    const links = find('category-links');
    links.replaceChildren();
    for (const item of items) {
      const destination = new URL(item.url, window.location.origin);
      if (destination.origin !== window.location.origin || typeof item.label !== 'string') continue;
      const link = document.createElement('a');
      link.className = 'btn btn-outline';
      link.href = destination.href;
      link.textContent = item.label;
      links.append(link);
    }
    find('category-matches').hidden = !links.childElementCount;
  }

  function renderRepairs(data) {
    const fix = data.fixes?.[0];
    const suggestion = data.suggestions?.[0];
    const candidate = Array.isArray(suggestion) ? suggestion[1] : suggestion?.shown;
    find('fix').textContent = fix ? label(library.dataset.fixLabel, 'word', fix.shown) : '';
    find('undo').hidden = !fix;
    const offer = find('suggestion');
    offer.hidden = typeof candidate !== 'string';
    offer.textContent = candidate ? label(library.dataset.suggestLabel, 'query', candidate) : '';
    offer.onclick = candidate ? () => {
      repair = candidate;
      void submitSearch();
    } : null;
    find('undo').onclick = fix ? () => { repair = false; void submitSearch(); } : null;
    find('repairs').hidden = !fix && !candidate;
  }

  function renderResults(data, append, query) {
    renderPills(data.pills ?? []);
    renderFilters(data.filter_options ?? []);
    renderRepairs(data);
    renderCategories(data.category_matches ?? []);
    const bands = find('close-bands');
    const bandLabels = (data.close_band_labels ?? []).map(band => `${band.label} (${band.count})`);
    bands.textContent = bandLabels.join(' · ');
    bands.hidden = !bandLabels.length;
    const answerCount = (data.sections?.exact ?? 0) + (data.sections?.close ?? 0);
    for (const tier of tiers) {
      const section = library.querySelector(`[data-library-tier="${tier}"]`);
      const list = section.querySelector('[data-library-tier-results]');
      const rows = (data.results ?? []).filter(row => String(row.section).toLowerCase() === tier);
      if (!append) list.replaceChildren();
      for (const row of rows) {
        const card = renderRow(row);
        if (card) list.append(card);
      }
      const count = data.sections?.[tier];
      section.querySelector('[data-library-tier-count]').textContent = Number.isInteger(count) ? String(count) : '';
      section.hidden = !list.childElementCount || (tier === 'related' && answerCount >= 5);
    }
    const apart = find('apart-rows');
    apart.replaceChildren(...(data.apart ?? []).map(renderRow).filter(Boolean));
    find('apart').hidden = !apart.childElementCount || answerCount > 0;
    const noAnswers = !tiers.some(tier => Number(data.sections?.[tier]) > 0);
    find('make-first').hidden = !noAnswers || data.short;
    find('more').hidden = !data.has_more;
    status.textContent = data.note || (data.short ? library.dataset.shortQuery : noAnswers
      ? (query ? label(library.dataset.noQueryResults, 'query', query) : library.dataset.noResults) : '');
  }

  async function submitSearch(append = false) {
    closeSuggestions();
    request?.abort();
    const query = input.value.trim();
    const applied = Object.fromEntries([...filters].map(([key, values]) => [key, [...values]]));
    saveFilterAddress();
    if (!query && !Object.keys(applied).length && !Object.keys(locked).length && library.dataset.startSearch !== 'yes') {
      find('browse').hidden = false;
      find('results').hidden = true;
      find('reading').hidden = true;
      find('repairs').hidden = true;
      find('tools').hidden = true;
      status.textContent = '';
      submitted = null;
      return;
    }
    const parameters = {
      query, filters: {...applied, ...locked}, sort: form.elements.sort.value, ignored: [...ignored], repair,
    };
    const run = JSON.stringify(parameters);
    append = append && submitted === run;
    const controller = new AbortController();
    request = controller;
    const nextPage = append ? page + 1 : 1;
    find('more').disabled = true;
    status.textContent = library.dataset.loading;
    try {
      const response = await fetch(library.dataset.searchUrl, {
        method: 'POST',
        mode: 'same-origin',
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        headers: {'Content-Type': 'application/json', 'X-CSRF-Token': form.elements.csrf_token.value},
        body: JSON.stringify({...parameters, page: nextPage}),
        signal: controller.signal,
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (controller.signal.aborted) return;
      page = nextPage;
      submitted = run;
      find('browse').hidden = true;
      find('results').hidden = false;
      find('tools').hidden = false;
      renderResults(data, append, query);
    } catch {
      if (!controller.signal.aborted) status.textContent = library.dataset.searchError;
    } finally {
      if (request === controller) find('more').disabled = false;
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    void submitSearch();
  });
  form.elements.sort.addEventListener('change', () => void submitSearch());
  find('more').addEventListener('click', () => void submitSearch(true));
  if (library.dataset.categoriesUrl) {
    fetch(library.dataset.categoriesUrl, {mode: 'same-origin', credentials: 'same-origin'})
      .then(response => response.ok ? response.json() : [])
      .then(data => {
        taxonomy = Array.isArray(data) ? data : [];
        if (document.activeElement === input && input.value) queueSuggestions();
      })
      .catch(() => {});
  }
  if (library.dataset.startSearch === 'yes' || filters.size) void submitSearch();
})();
