import assert from 'node:assert/strict';

const mixed = [
  'Here are two lessons.', 'LESSON', 'Title: Browser word pairs fixture', 'WORDS',
  'apple | fruit', 'NOTE: Draw this on paper.', 'END LESSON',
  'The second needs a reply.', 'LESSON', 'Title: Browser question fixture', 'QUESTIONS',
  'What is this?', 'NOTE: Add an answer.', 'END LESSON', 'I hope these help.',
].join('\n');

const spellings = [
  {title: String.raw`Title with a \| bar`, word: 'flower'},
  {title: 'Plain title', word: String.raw`flower \| leaves`},
  {title: String.raw`Disk \\ copy`, word: String.raw`left \\\| right | edge`},
];

export async function verifyLessonSharedReader({browser, page, base, external, results}) {
  const anonymous = await browser.newContext();
  try {
    const posts = [];
    await anonymous.route('**/*', route => {
      if (new URL(route.request().url()).origin === base) return route.continue();
      external.push(route.request().url());
      return route.abort();
    });
    const guest = await anonymous.newPage();
    guest.on('request', request => { if (request.method() === 'POST') posts.push(request.url()); });
    await guest.goto(`${base}/make-a-lesson?lang=en`);
    await guest.locator('#cart-reply').fill(mixed);
    await guest.getByRole('button', {name: 'Check it', exact: true}).click();
    await guest.getByRole('heading', {name: 'This text holds 2 lessons', exact: true}).waitFor();
    await guest.getByRole('combobox', {name: 'Choose a lesson', exact: true}).selectOption('1');
    await guest.locator('.cart-problems .cart-flag.is-red').first().waitFor();
    await guest.getByRole('combobox', {name: 'Choose a lesson', exact: true}).selectOption('0');
    const [localFile] = await Promise.all([
      guest.waitForEvent('download'), guest.getByRole('button', {name: 'Download as text', exact: true}).click(),
    ]);
    assert.match(localFile.suggestedFilename(), /Browser word pairs fixture\.lesson\.txt$/);
    assert.deepEqual(posts, []);
    results.checks.lesson_text_candidates_are_reviewable_without_sign_in = true;
  } finally {
    await anonymous.close();
  }

  await page.goto(`${base}/make-a-lesson?lang=en`);
  const reply = page.locator('#cart-reply');
  const check = page.getByRole('button', {name: 'Check it', exact: true});
  async function checkOnPortal() {
    const response = page.waitForResponse(result => new URL(result.url()).pathname.endsWith('/lesson-records/check'));
    await check.click();
    assert.equal((await response).ok(), true);
    await page.locator('[data-cart="check"][aria-busy="true"]').waitFor({state: 'detached'});
  }
  await reply.fill(mixed);
  await checkOnPortal();
  const heading = page.getByRole('heading', {name: 'This text holds 2 lessons', exact: true});
  const choice = page.getByRole('combobox', {name: 'Choose a lesson', exact: true});
  await heading.waitFor();
  assert.deepEqual(await choice.locator('option').allTextContents(), [
    'Browser word pairs fixture', 'Browser question fixture',
  ]);
  await page.locator('.cart-notes li').filter({hasText: 'Draw this on paper.'}).waitFor();
  assert.equal(await page.locator('.cart-problems .cart-flag.is-red').count(), 0);
  await choice.selectOption('1');
  await page.locator('.cart-notes li').filter({hasText: 'Add an answer.'}).waitFor();
  assert.ok(await page.locator('.cart-problems .cart-flag.is-red').count());
  assert.equal(await page.locator('.cart-notes li').filter({hasText: 'Draw this on paper.'}).count(), 0);
  assert.equal(await reply.inputValue(), mixed);
  await choice.selectOption('0');
  await page.getByRole('button', {name: 'Save lesson', exact: true}).click();
  await page.locator('[data-cart-saved]').getByText('Saved in My lessons.').waitFor();
  await heading.waitFor();
  assert.equal(await reply.inputValue(), mixed);
  await page.goto(`${base}/dashboard/lessons?lang=en`);
  await page.locator('.cart-row').filter({hasText: 'Browser word pairs fixture'}).waitFor();
  assert.equal(await page.locator('.cart-row').filter({hasText: 'Browser question fixture'}).count(), 0);
  results.checks.lesson_text_candidates_have_separate_marks_and_save_individually = true;

  await page.goto(`${base}/make-a-lesson?lang=en`);
  for (const {title, word} of spellings) {
    const source = ['LESSON', `Title: ${title}`, 'Taught in: en', 'Meanings in: none', 'WORDS', word, 'END LESSON'].join('\n');
    await reply.fill(source);
    await checkOnPortal();
    await page.locator('.cart-summary').waitFor();
    const [download] = await Promise.all([
      page.waitForEvent('download'), page.getByRole('button', {name: 'Download as text', exact: true}).click(),
    ]);
    assert.match(download.suggestedFilename(), /\.lesson\.txt$/);
    const chunks = [];
    for await (const chunk of await download.createReadStream()) chunks.push(chunk);
    const text = Buffer.concat(chunks).toString('utf8');
    assert.ok(text.includes(`Title: ${title}\n`), text);
    assert.ok(text.includes(`\n${word}\n`), text);
    assert.ok(text.endsWith('END LESSON\n'), text);
    assert.equal(text.includes('\r'), false);
    await page.getByRole('button', {name: 'Copy as text', exact: true}).click();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), text);
    await reply.fill(text);
    await checkOnPortal();
    await page.locator('.cart-summary').waitFor();
    assert.equal(await page.locator('.cart-problems .cart-flag.is-red').count(), 0);
  }
  results.checks.lesson_text_writer_reopens_literal_bars_and_backslashes = true;

  const blocked = ['LESSON', 'Title: Blocked text export fixture', 'WORDS', 'apple', 'https://example.invalid/links', 'END LESSON'].join('\n');
  await reply.fill(blocked);
  await checkOnPortal();
  await page.locator('[data-cart-checked] .cart-flag.is-red').first().waitFor();
  const hold = 'Check the lesson and fix any marked lines before copying or downloading it.';
  const downloaded = [];
  const rememberDownload = file => downloaded.push(file);
  page.on('download', rememberDownload);
  try {
    await page.evaluate(() => navigator.clipboard.writeText('prior clip'));
    await page.getByRole('button', {name: 'Copy as text', exact: true}).click();
    await page.getByText(hold, {exact: true}).waitFor();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'prior clip');
    await page.getByRole('button', {name: 'Download as text', exact: true}).click();
    assert.deepEqual(downloaded, []);
    await page.getByRole('button', {name: 'Save lesson', exact: true}).click();
    await page.locator('[data-cart-saved]').getByText('Saved as a private draft.').waitFor();
    await page.goto(`${base}/dashboard/lessons?lang=en`);
    const drafts = page.locator('details').filter({has: page.getByText('Drafts', {exact: true})});
    if ((await drafts.getAttribute('open')) === null) await drafts.locator('summary').click();
    const row = drafts.locator('.cart-row').filter({hasText: 'Blocked text export fixture'});
    await row.getByRole('button', {name: 'Download as text', exact: true}).click();
    await page.getByText(hold, {exact: true}).waitFor();
    assert.deepEqual(downloaded, []);
    await row.getByRole('button', {name: 'Edit', exact: true}).click();
    await page.waitForFunction(value => document.querySelector('#cart-reply')?.value === value, blocked);
  } finally {
    page.off('download', rememberDownload);
  }
  results.checks.consumer_red_cannot_use_text_export_buttons_but_stays_editable = true;
}
