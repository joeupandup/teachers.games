import assert from 'node:assert/strict';
import {crc32} from 'node:zlib';

function handoff(text) {
  const bytes = Buffer.from(text, 'utf8');
  return `#draft=j.${bytes.toString('base64url')}.${crc32(bytes).toString(16).padStart(8, '0')}`;
}

const recovery = 'This draft couldn’t be opened. Paste the text or open your text file.';

export async function testLessonTextIntake(browser, base, external) {
  const context = await browser.newContext({acceptDownloads: true});
  await context.route('**/*', route => {
    if (new URL(route.request().url()).origin !== base) {
      external.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  const text = '\nLESSON\nTitle: Intake fixture\nAges: 11–13\nLevel: Grade Seven\nSubject: Science\nTaught in: 國語\nMeanings in: none\nWORDS\n雨水\nEND LESSON';
  const received = text.replace('Intake fixture', 'Received intake fixture');
  const chosen = text.replace('Intake fixture', 'Chosen text fixture');
  const dropped = text.replace('Intake fixture', 'Dropped text fixture');
  try {
    await context.addInitScript(() => {
      const fetch = window.fetch;
      window.makerRequestFragments = [];
      window.fetch = (...args) => {
        if (location.pathname.endsWith('/make-a-lesson')) window.makerRequestFragments.push(location.hash);
        return fetch.apply(window, args);
      };
    });
    const page = await context.newPage();
    const posted = [];
    const unexpected = [];
    const privateMarkers = [handoff(text).slice(1), handoff(received).slice(1), 'Intake fixture', 'Received intake fixture']
      .flatMap(value => [value, encodeURIComponent(value)]);
    page.on('request', request => {
      const url = new URL(request.url());
      const isAction = request.method() === 'POST' && url.pathname.startsWith('/api/community/lesson-records');
      if (isAction) posted.push(url.pathname);
      for (const marker of privateMarkers) {
        if ([url.pathname, url.search, request.headers().referer || ''].some(value => value.includes(marker)) ||
            (!isAction && (request.postData() || '').includes(marker))) unexpected.push(url.pathname);
      }
    });
    const box = page.locator('#cart-reply');
    const maker = base + '/make-a-lesson';
    const parked = base + '/?lang=en';
    const direct = await page.goto(maker + handoff(text));
    assert.equal(direct.status(), 200);
    assert.equal(direct.request().redirectedFrom(), null);
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, text);
    assert.equal(new URL(page.url()).hash, '');
    assert.ok(await page.evaluate(() => makerRequestFragments.length > 0 && makerRequestFragments.every(hash => hash === '')));
    assert.equal(await page.locator('[name=ages]:checked').inputValue(), '11–13');
    assert.equal(await page.locator('[name=subject]').inputValue(), 'Science');
    assert.equal(await page.locator('[name=level]').inputValue(), 'Grade Seven');
    assert.equal(await page.locator('[name=words]').inputValue(), '繁體中文');
    assert.equal(await page.locator('[name=meanings]').inputValue(), 'none');
    await page.goto(parked);
    await page.goto(maker + handoff(received));
    const receivedBox = page.getByRole('textbox', {name: 'Received draft', exact: true});
    await receivedBox.waitFor();
    assert.equal(await receivedBox.inputValue(), received);
    assert.equal(await box.inputValue(), text);
    assert.equal(new URL(page.url()).hash, '');
    await page.goto(base + '/login?next=%2Fmake-a-lesson');
    await page.locator('#login').fill('browserteacher');
    await page.locator('#password').fill('LocalFixture!42Password');
    await Promise.all([page.waitForURL('**/make-a-lesson'), page.getByRole('button', {name:'Sign in', exact:true}).click()]);
    await box.waitFor();
    assert.equal(await box.inputValue(), text);
    assert.equal(await receivedBox.inputValue(), received);
    await page.getByRole('button', {name: 'Use received draft', exact: true}).click();
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, received);
    assert.equal(await receivedBox.inputValue(), text);
    await page.getByRole('button', {name: 'Use received draft', exact: true}).click();
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, text);
    await page.locator('[name=level]').fill('Grade Eight');
    await box.press('End');
    await box.press('Space');
    await page.waitForTimeout(700);
    assert.deepEqual(posted, []);
    const editedText = await box.inputValue();
    async function checkExplicitly() {
      const [response] = await Promise.all([
        page.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/lesson-records/check')),
        page.getByRole('button', {name:'Check it', exact:true}).click(),
      ]);
      assert.equal(response.status(), 200);
      await page.locator('.cart-summary').waitFor();
    }
    await checkExplicitly();
    assert.equal(posted.length, 1);

    const good = handoff(received);
    const badCrc = good.slice(0, -1) + (good.endsWith('0') ? '1' : '0');
    for (const bad of [badCrc, `${good}&${good.slice(1)}`, handoff('f').replace('.Zg.', '.Zh.'), handoff('x'.repeat(23988))]) {
      await page.goto(parked);
      await page.goto(maker + bad);
      const notice = page.getByText(recovery, {exact:true});
      await notice.waitFor();
      assert.equal(await notice.count(), 1);
      assert.equal(await box.inputValue(), editedText);
      assert.equal(new URL(page.url()).hash, '');
      assert.equal(posted.length, 1);
    }

    page.once('dialog', dialog => dialog.accept());
    await page.locator('[name=lesson_text_file]').setInputFiles({name:'intake.lesson.txt', mimeType:'text/plain', buffer:Buffer.from(chosen)});
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, chosen);
    await page.locator('.cart-summary').getByRole('heading', {name:'Chosen text fixture', exact:true}).waitFor();
    assert.equal(posted.length, 1);
    assert.equal(await page.locator('[name=level]').inputValue(), 'Grade Seven');
    await checkExplicitly();
    assert.equal(posted.length, 2);
    async function assertDownload(button, title) {
      const [file] = await Promise.all([page.waitForEvent('download'), button.click()]);
      assert.equal(file.suggestedFilename(), `${title}.lesson.txt`);
      const stream = await file.createReadStream();
      const chunks = [];
      for await (const bytes of stream) chunks.push(bytes);
      const content = Buffer.concat(chunks).toString('utf8');
      assert.ok(content.startsWith(`LESSON\nTitle: ${title}\n`));
      assert.match(content, /雨水[\s\S]*END LESSON\n$/);
      assert.equal(content.includes('\r'), false);
    }
    await assertDownload(page.getByRole('button', {name:'Download as text', exact:true}), 'Chosen text fixture');

    page.once('dialog', dialog => dialog.accept());
    await box.evaluate((target, value) => {
      const data = new DataTransfer();
      data.items.add(new File([value], 'intake.md', {type:'text/markdown'}));
      target.dispatchEvent(new DragEvent('drop', {bubbles:true, cancelable:true, dataTransfer:data}));
    }, dropped);
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, dropped);
    await page.locator('.cart-summary').getByRole('heading', {name:'Dropped text fixture', exact:true}).waitFor();
    assert.equal(posted.length, 2);
    assert.equal(await page.locator('[name=level]').inputValue(), 'Grade Seven');
    await page.getByRole('button', {name:'Save lesson', exact:true}).click();
    await page.waitForURL('**/dashboard/lessons/edit?lang=en');
    await page.locator('details.cart-again summary').click();
    assert.equal(await page.locator('[name=ages]:checked').inputValue(), '11–13');
    assert.equal(await page.locator('[name=level]').inputValue(), 'Grade Seven');
    assert.equal(await page.locator('[name=words]').inputValue(), '繁體中文');
    assert.equal(await page.locator('[name=meanings]').inputValue(), 'none');
    await page.goto(base + '/dashboard/lessons?lang=en');
    const row = page.locator('.cart-row').filter({hasText:'Dropped text fixture'});
    await assertDownload(row.getByRole('button', {name:'Download as text', exact:true}), 'Dropped text fixture');

    await page.goto(maker);
    const held = 'LESSON\nTitle: Unit 3\nQUESTIONS\nWhere is Alice Chen? | At home | Outside\nEND LESSON';
    await box.fill(held);
    await page.getByRole('button', {name:'Check it', exact:true}).click();
    await page.getByRole('heading', {name:'Title advice', exact:true}).waitFor();
    assert.equal(await page.locator('.cart-problems .cart-flag.is-red').count(), 0);
    await page.getByText('Review the possible names before sending or sharing.', {exact:true}).waitFor();
    assert.equal(await page.locator('.cart-name-confirm').isVisible(), false);
    const saveHeld = page.getByRole('button', {name:'Save lesson', exact:true});
    assert.equal(await saveHeld.getAttribute('aria-disabled'), 'false');
    await saveHeld.click();
    await page.waitForURL('**/dashboard/lessons/edit?lang=en');
    await page.reload();
    await page.waitForFunction(expected => document.querySelector('#cart-reply')?.value === expected, held);
    await page.getByText('Review the possible names before sending or sharing.', {exact:true}).waitFor();
    assert.deepEqual(unexpected, []);

  } finally {
    await context.close();
  }
}
