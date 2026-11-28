import assert from 'node:assert/strict';

export async function verifyPrivateLessonSearch({page, results, lessonTitle}) {
  const form = page.locator('[data-lesson-owner-search]');
  const search = form.getByRole('searchbox');
  const lesson = page.locator('.cart-row').filter({hasText: lessonTitle});
  await search.fill('body');
  const searched = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/community/lesson-records/search');
  await search.press('Enter');
  const reply = await searched;
  assert.ok(reply.ok(), await reply.text());
  assert.equal(new URL(reply.url()).search, '');
  assert.deepEqual(reply.request().postDataJSON(), {query: 'body'});
  await form.getByRole('status').getByText('Matches found (1)').waitFor();
  await lesson.waitFor();
  assert.ok(!page.url().includes('body'));
  await form.getByRole('button', {name: 'Clear search'}).click();
  assert.equal(await search.inputValue(), '');
  await page.locator('.cart-row').filter({hasText: 'Browser private contact fixture'}).waitFor();
  results.checks.lesson_owner_search_body_and_clear = true;
}

export async function verifyLessonLibrary({browser, base, results, audit}) {
  const context = await browser.newContext({viewport: {width: 390, height: 844}});
  await context.route('**/*', route => new URL(route.request().url()).origin === base ? route.continue() : route.abort());
  const page = await context.newPage();
  try {
    const categories = page.waitForResponse(response => new URL(response.url()).pathname === '/library/categories.json');
    await page.goto(`${base}/library?lang=zh-TW`);
    assert.equal((await categories).status(), 200);
    await audit(page, 'lesson_library_home_accessibility', 'main');
    const box = page.getByRole('combobox');
    const requests = [];
    function observe(request) {
      if (['fetch', 'xhr'].includes(request.resourceType())) requests.push(request.url());
    }
    page.on('request', observe);
    await box.fill('天');
    const weather = page.getByRole('option', {name: /^天氣/});
    await weather.waitFor();
    assert.deepEqual(requests, [], 'typing a category uses the downloaded taxonomy');
    await box.press('ArrowDown');
    assert.ok(await box.getAttribute('aria-activedescendant'));
    await box.press('Escape');
    assert.equal(await box.getAttribute('aria-expanded'), 'false');
    page.off('request', observe);

    const searchPosts = [];
    await page.route('**/api/lesson-library/search', async route => {
      const request = route.request();
      assert.equal(request.method(), 'POST');
      assert.equal(new URL(request.url()).search, '');
      searchPosts.push(request.postDataJSON());
      await route.fulfill({json: {
        pills: [{key: 'concept:topic:weather', label: 'Weather', facet: 'topic', value: 'weather'}],
        category_matches: [{label: 'Weather', url: '/library/topic/weather'}],
        sections: {exact: 2, close: 7, related: 0},
        close_band_labels: [{label: 'Upper primary', count: 3}],
        results: [
          {id: 'lesson-' + '1'.repeat(32), title: 'Weather words', section: 'exact', summary_text: '17 things to ask'},
          {id: 'lesson-' + '2'.repeat(32), title: 'Cloud facts', section: 'close', missing_label: 'Missing Grade'},
        ],
        filter_options: [{key: 'reviewed', label: 'Editor review', options: [
          {value: 'True', label: 'Read by an editor', count: 3},
        ]}],
      }});
    });
    await page.goto(`${base}/library?lang=en`);
    await box.fill('find weather topics for grade three');
    await box.press('Enter');
    const exact = page.locator('[data-library-tier=exact]');
    const close = page.locator('[data-library-tier=close]');
    await exact.waitFor();
    assert.equal(await exact.locator('[data-library-tier-count]').textContent(), '2');
    assert.equal(await close.locator('[data-library-tier-count]').textContent(), '7');
    assert.match(await close.innerText(), /Missing Grade/);
    assert.match(await close.innerText(), /Upper primary \(3\)/);
    assert.equal(await page.locator('[data-library-category-matches] a').getAttribute('href'), `${base}/library/topic/weather`);
    await audit(page, 'lesson_library_results_accessibility', 'main');
    assert.ok(!page.url().includes('weather'), 'the typed request stays out of the address');
    assert.equal(searchPosts[0].query, 'find weather topics for grade three');
    await page.getByRole('button', {name: 'Search for Weather only'}).click();
    assert.equal(new URL(page.url()).searchParams.get('f.topic'), 'weather');
    const filters = page.locator('[data-library-filters]');
    await filters.locator('summary').click();
    assert.match(await filters.innerText(), /Read by an editor \(3\)/);
    await filters.getByRole('checkbox').check();
    assert.ok(!(await filters.innerText()).includes('(3)'), 'a draft filter choice hides stale counts');
    results.checks.lesson_library_typeahead_and_tiers = true;

    await page.goto(`${base}/library/ready/standard/questions?lang=en`);
    await page.getByRole('heading', {name: 'Everyday questions', level: 1}).waitFor();
    await audit(page, 'lesson_library_detail_accessibility', 'main');
    assert.equal(await page.locator('.library-entry-lines > li').count(), 17);
    assert.equal(await page.locator('.library-entry img, .library-entry canvas').count(), 0);
    assert.equal((await context.request.get(`${base}/library/ready/quiz/animals`)).status(), 404);
    assert.equal((await context.request.get(`${base}/library/lesson/${'d'.repeat(32)}`)).status(), 404);
    results.checks.lesson_library_standard_and_private_paths = true;
  } finally {
    await context.close();
  }
}
