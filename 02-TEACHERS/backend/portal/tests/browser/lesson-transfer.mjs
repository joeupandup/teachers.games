import assert from 'node:assert/strict';

export async function verifyLessonTransfer({browser, context, page, base, results, lessonTitle, markedLessonTitle, audit}) {
  const opener = page.locator('.cart-row').filter({hasText: lessonTitle}).locator('[data-lesson-share]');
  assert.ok(await opener.getAttribute('data-lesson-share'));
  await opener.focus();
  await page.keyboard.press('Enter');
  const share = page.locator('.lesson-share[open]');
  await share.locator('[data-share-new]').waitFor();
  await audit(page, 'lesson_share_accessibility', '.lesson-share[open]');
  await share.locator('[name=written]').check();
  await share.locator('[name=no_names]').check();
  await share.locator('[data-share-new]').click();
  const codeField = share.locator('[data-share-code]');
  await codeField.waitFor();
  const code = await codeField.inputValue();
  assert.match(code, /^[A-Z2-9]{3} [A-Z2-9]{3} [A-Z2-9]{3}$/);
  assert.equal(await share.locator('canvas, img').count(), 0, 'lesson codes are displayed for manual entry');
  await share.locator('[data-share-copy-code]').click();
  await share.getByText('Lesson code copied.', {exact: true}).waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), code);
  const downloaded = page.waitForEvent('download');
  await share.locator('[data-share-file]').click();
  assert.match((await downloaded).suggestedFilename(), /\.lesson\.json$/);
  await share.locator('[data-share-link]').click();
  const linkField = share.locator('[data-share-link-text]');
  await linkField.waitFor();
  const lessonLink = new URL(await linkField.inputValue());
  assert.equal(lessonLink.search, '');
  assert.match(lessonLink.hash, /^#lesson=[zj]\.[A-Za-z0-9_-]+\.[a-f0-9]{8}$/);
  assert.ok(lessonLink.href.length <= 2000);
  await page.keyboard.press('Escape');
  await share.waitFor({state: 'detached'});
  assert.ok(await opener.evaluate(button => button === document.activeElement));
  await opener.click();
  await share.locator('[data-share-stop]').click();
  await share.locator('[data-share-new]').waitFor();
  await share.locator('[data-lesson-share-close]').click();
  results.checks.lesson_share_code_copy_file_link_and_stop = true;

  const board = await browser.newContext();
  const phone = await context.newPage();
  try {
    await board.route('**/*', route => new URL(route.request().url()).origin === base ? route.continue() : route.abort());
    const boardPost = (verb, body) => board.request.post(`${base}/api/public/v1/pairings${verb}`, {
      headers: {Origin: base, 'Content-Type': 'text/plain;charset=UTF-8'},
      data: JSON.stringify(body),
    });

    const created = await boardPost('', {});
    assert.equal(created.status(), 200);
    assert.equal(created.headers()['set-cookie'], undefined);
    const {pair, code: sendCode} = await created.json();
    assert.deepEqual(await (await boardPost('/poll', {pair})).json(), {state: 'waiting'});
    const signedOut = await board.request.get(`${base}/send`, {maxRedirects: 0});
    assert.equal(signedOut.status(), 302);
    const login = new URL(signedOut.headers().location, base);
    assert.equal(login.searchParams.get('next'), '/send');
    await phone.setViewportSize({width: 390, height: 844});
    await phone.bringToFront();
    await phone.goto(`${base}/send`);
    await audit(phone, 'lesson_phone_accessibility', 'main');
    const codeInput = phone.getByRole('textbox', {name: 'Code on the board'});
    const normalizedCode = sendCode.toUpperCase().replace(/^(...)/, '$1 ');
    await codeInput.fill(normalizedCode);
    const claimed = phone.waitForResponse(response => new URL(response.url()).pathname === '/api/v1/pairings/claim');
    await codeInput.press('Enter');
    const {claim} = await (await claimed).json();
    assert.notEqual(claim, pair);
    const lessonSelection = phone.getByRole('checkbox', {name: lessonTitle, exact: true});
    await lessonSelection.waitFor();
    await lessonSelection.check();
    const send = phone.getByRole('button', {name: 'Send', exact: true});
    for (const [width, height] of [[390, 844], [1366, 768]]) {
      await phone.setViewportSize({width, height});
      const size = await send.boundingBox();
      assert.ok(size.y >= 0 && size.y + size.height <= height, `Send is visible at ${width}×${height}`);
    }
    await send.click();
    await phone.getByText('Sent. Look at the board.', {exact: true}).waitFor();
    const polled = await boardPost('/poll', {pair});
    assert.equal(polled.status(), 200);
    const delivered = await polled.json();
    assert.equal(delivered.state, 'sent');
    const [entry] = delivered.lessons;
    assert.equal(entry.lesson.title, lessonTitle);
    assert.equal(entry.pack, null);
    assert.equal(entry.lesson.meta, undefined);
    assert.equal(entry.lesson.ready, undefined);

    const proposed = await boardPost('/save-playlist', {pair, playlist: {
      format: 'cbg-playlist/1',
      lesson: {ready: 'starter.standard.questions'},
      party: false,
      length: 'normal',
    }});
    assert.equal(proposed.status(), 202);
    const confirm = phone.locator('[data-save-proposal]');
    await confirm.waitFor();
    assert.ok((await confirm.locator('[data-proposal-title]').textContent()).trim());
    assert.equal(await confirm.locator('[data-proposal-suggested]').isVisible(), true);
    await confirm.getByRole('button', {name: 'Save', exact: true}).click();
    await phone.getByText('Playlist saved.', {exact: true}).waitFor();
    assert.equal(await confirm.isVisible(), false);
    const confirmed = await boardPost('/poll', {pair});
    assert.equal(confirmed.status(), 200);
    assert.equal((await confirmed.json()).saved, true);

    await phone.getByRole('button', {name: 'Stop', exact: true}).click();
    await phone.getByText('Pairing ended.', {exact: true}).waitFor();
    assert.equal((await boardPost('/poll', {pair})).status(), 404);
    assert.equal(new URL(phone.url()).pathname, '/send');
    assert.equal(new URL(phone.url()).search, '');
    assert.equal(new URL(phone.url()).hash, '');
    const stored = await phone.evaluate(() => JSON.stringify({
      local: {...localStorage}, session: {...sessionStorage},
    }));
    for (const value of [pair, sendCode, claim]) assert.ok(!stored.includes(value));
    results.checks.lesson_phone_sends_confirms_and_stops_pairing = true;

    const nextBoard = await boardPost('', {});
    assert.equal(nextBoard.status(), 200);
    const nextPair = await nextBoard.json();
    await codeInput.fill(nextPair.code);
    await codeInput.press('Enter');
    const marked = phone.getByRole('checkbox', {name: markedLessonTitle, exact: true});
    await marked.check();
    const challenge = phone.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/pairings/send' && response.status() === 409);
    await send.click();
    const pending = await challenge;
    assert.equal(new URL(pending.url()).search, '');
    assert.equal(pending.headers()['cache-control'], 'private, no-store');
    const selection = pending.request().postDataJSON();
    const warning = await pending.json();
    assert.match(warning.confirm_own, /^[A-Za-z0-9_-]{43}$/);
    assert.equal(warning.marks[0].lesson, selection.lessons[0]);
    assert.ok(warning.marks[0].red.some(mark => mark.id === 'phone-number'));
    const dialog = phone.getByRole('dialog', {name: 'Review before sending'});
    await dialog.getByText(/Possible phone number/).waitFor();
    assert.equal((await (await boardPost('/poll', {pair: nextPair.pair})).json()).state, 'paired');
    assert.ok(!(await dialog.innerHTML()).includes(warning.confirm_own));
    const sent = phone.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/pairings/send' && response.status() === 204);
    await dialog.getByRole('button', {name: 'Play it on my board anyway'}).click();
    const confirmedSend = await sent;
    assert.deepEqual(confirmedSend.request().postDataJSON(), {...selection, confirm_own: warning.confirm_own});
    const result = await (await boardPost('/poll', {pair: nextPair.pair})).json();
    assert.equal(result.state, 'sent');
    assert.equal(result.lessons[0].lesson.seal.kid, 'pair-browser');
    assert.equal(result.lessons[0].lesson.title, markedLessonTitle);
    await phone.getByRole('button', {name: 'Stop', exact: true}).click();
    await phone.getByText('Pairing ended.', {exact: true}).waitFor();
    results.checks.lesson_phone_confirms_own_marked_revision = true;
  } finally {
    await phone.close();
    await board.close();
    await page.bringToFront();
  }

  const privateTitle = 'Browser book rewrite export fixture';
  await page.goto(`${base}/make-a-lesson?lang=en`);
  await page.locator('#cart-reply').fill(`LESSON\nTitle: ${privateTitle}\nWORDS\nleaf\nseed\nroot\nEND LESSON`);
  await page.locator('#lesson-source').selectOption('book-rewritten');
  await page.getByRole('button', {name: 'Save lesson', exact: true}).click();
  await page.locator('[data-cart-saved]').getByText('Saved in My lessons.').waitFor();
  await page.goto(`${base}/dashboard/lessons?lang=en`);
  await page.locator('.cart-row').filter({hasText: privateTitle}).locator('[data-lesson-share]').click();
  await share.locator('[data-share-private]').waitFor();
  const privateFile = share.locator('[data-share-file]');
  assert.equal(await privateFile.isVisible(), false);
  assert.equal(await share.locator('[data-share-link]').isVisible(), false);
  assert.equal(await privateFile.evaluate(button => {
    const fetch = window.fetch;
    let requests = 0;
    window.fetch = () => { requests++; return Promise.reject(new Error('Unexpected request')); };
    try { button.click(); } finally { window.fetch = fetch; }
    return requests;
  }), 0);
  await share.locator('[data-lesson-share-close]').click();
  results.checks.private_provenance_has_no_signed_file_or_link_action = true;
}
