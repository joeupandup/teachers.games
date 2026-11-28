import assert from 'node:assert/strict';

export async function verifyLessonModeration({browser, teacher, base, results, lessonTitle}) {
  const editorContext = await browser.newContext();
  const visitorContext = await browser.newContext();
  for (const context of [editorContext, visitorContext]) {
    await context.route('**/*', route => new URL(route.request().url()).origin === base ? route.continue() : route.abort());
  }
  const editor = await editorContext.newPage();
  const visitor = await visitorContext.newPage();
  try {
    await teacher.goto(`${base}/dashboard/lessons?lang=en`);
    const candidate = teacher.locator('.cart-row').filter({hasText: lessonTitle});
    await candidate.getByRole('link', {name: 'Add to the library'}).click();
    await teacher.waitForURL('**/dashboard/lesson-listing?lang=en');
    const form = teacher.locator('[data-library-action=listing]');
    await form.locator('[data-listing-preview-title]').getByText(lessonTitle).waitFor();
    const preview = form.getByText('Preview the public lesson', {exact: true});
    await preview.click();
    assert.match(await form.locator('[data-listing-preview-text]').textContent(), /cloud.*rain.*lightning/s);
    await preview.click();
    const publish = form.getByRole('button', {name: 'Submit for review', exact: true});
    for (const [width, height] of [[390, 844], [1366, 768]]) {
      await teacher.setViewportSize({width, height});
      const size = await publish.boundingBox();
      assert.ok(size.y >= 0 && size.y + size.height <= height, `Submit for review stays visible at ${width}×${height}`);
    }
    await form.locator('[name=age_min]').fill('8');
    await form.locator('[name=age_max]').fill('12');
    await form.locator('[name=categories]').selectOption({index: 0});
    await form.locator('[name=rights]').check();
    await form.locator('[name=no_names]').check();
    await form.locator('[name=credit]').check();
    const submitted = teacher.waitForResponse(response => new URL(response.url()).pathname === '/api/community/lesson-records/list');
    await publish.click();
    const submittedResponse = await submitted;
    if (!submittedResponse.ok()) assert.fail(await submittedResponse.text());
    const listing = await submittedResponse.json();
    await teacher.getByText('Submitted for editor review.').waitFor();
    const publicUrl = `${base}/library/lesson/${listing.public_id}`;
    assert.equal((await visitorContext.request.get(publicUrl)).status(), 404);
    const profileApi = `${base}/api/library/creators/browserteacher`;
    assert.deepEqual((await (await visitorContext.request.get(profileApi)).json()).lessons, [], "a pending lesson stays off the portfolio");

    await editor.goto(`${base}/login`);
    await editor.locator('#login').fill('operator');
    await editor.locator('#password').fill('LocalFixture!42Password');
    await Promise.all([editor.waitForURL('**/dashboard'), editor.getByRole('button', {name: 'Sign in', exact: true}).click()]);
    await editor.goto(`${base}/admin/lesson-reviews?lang=en`);
    const review = editor.locator('.lesson-library-submission').filter({hasText: lessonTitle}).first();
    await review.locator('details summary').first().click();
    await review.locator('[name=action]').selectOption('list');
    await review.locator('[name=read]').check();
    const approved = editor.waitForResponse(response => new URL(response.url()).pathname === '/api/admin/lesson-reviews/action');
    await review.getByRole('button', {name: 'Save review'}).click();
    const approval = await approved;
    if (!approval.ok()) assert.fail(await approval.text());
    await visitor.goto(publicUrl);
    await visitor.getByRole('heading', {name: lessonTitle}).waitFor();
    await visitor.getByText('Read by an editor', {exact: true}).waitFor();
    assert.equal(await visitor.locator('.library-entry canvas').count(), 0);
    results.checks.lesson_submission_editor_review_and_anonymous_read = true;
    const published = (await (await visitorContext.request.get(profileApi)).json()).lessons;
    assert.deepEqual(published, [{title: lessonTitle, url: publicUrl}]);
    await visitor.goto(`${base}/teachers/browserteacher?lang=en`);
    const contribution = visitor.locator('.portfolio-lessons').getByRole('link', {name: lessonTitle});
    await contribution.waitFor();
    assert.equal(await visitor.evaluate(() => Boolean(document.querySelector('.corner-collection .gcard')
      .compareDocumentPosition(document.querySelector('.portfolio-lessons')) & Node.DOCUMENT_POSITION_FOLLOWING)), true);
    results.checks.attributed_public_lessons_follow_portfolio_games = true;
    await visitor.goto(publicUrl);

    await editor.goto(publicUrl);
    const tryLesson = editor.getByRole('button', {name: 'Try it in a game', exact: true});
    await tryLesson.click();
    const previewDialog = editor.locator('dialog.lesson-preview[open]');
    const publicGame = editor.frameLocator('dialog.lesson-preview iframe').frameLocator('iframe');
    await publicGame.locator('#lesson-title', {hasText: lessonTitle}).waitFor();
    assert.equal(await publicGame.locator('#question').textContent(), 'cloud');
    await previewDialog.getByRole('button', {name: 'Close', exact: true}).click();
    await editor.locator('dialog.lesson-preview').waitFor({state: 'detached'});
    assert.ok(await tryLesson.evaluate(button => button === document.activeElement));
    results.checks.lesson_library_public_signed_in_preview = true;

    const copyPath = '/api/community/lesson-records/copy-listed';
    const completeCopy = editor.waitForResponse(response => new URL(response.url()).pathname === copyPath);
    await editor.getByRole('button', {name: 'Copy to My lessons', exact: true}).click();
    const copied = await completeCopy;
    if (copied.status() !== 201) assert.fail(await copied.text());
    assert.deepEqual(copied.request().postDataJSON(), {public_id: listing.public_id, version: listing.version});
    await editor.getByText('Copied to My lessons.', {exact: true}).waitFor();
    assert.equal(editor.url(), publicUrl);

    const takeLines = editor.getByRole('button', {name: 'Take lines', exact: true});
    await takeLines.focus();
    await editor.keyboard.press('Enter');
    assert.equal(await takeLines.getAttribute('aria-expanded'), 'true');
    const choose = editor.getByRole('checkbox', {name: 'Take line 1 in Words'});
    await choose.focus();
    await editor.keyboard.press('Space');
    const selectedCopy = editor.waitForResponse(response => new URL(response.url()).pathname === copyPath);
    await editor.getByRole('button', {name: 'Copy selected lines', exact: true}).click();
    const copiedLines = await selectedCopy;
    if (copiedLines.status() !== 201) assert.fail(await copiedLines.text());
    assert.deepEqual(copiedLines.request().postDataJSON(), {public_id: listing.public_id, version: listing.version, lines: ['cards/0']});
    assert.equal(editor.url(), publicUrl);
    results.checks.lesson_library_copy_and_take_lines = true;

    const lineReport = visitor.getByRole('link', {name: 'Report this line', exact: true}).first();
    await lineReport.click();
    assert.equal(new URL(visitor.url()).searchParams.get('line'), 'cards/0');
    await visitor.locator('[name=reason]').selectOption('spelling');
    await visitor.locator('[name=note]').fill('Please review the spelling in the example sentence.');
    await visitor.getByRole('button', {name: 'Send report', exact: true}).click();
    await visitor.getByText('Thank you. Your report has been sent for review.').waitFor();
    assert.equal((await visitorContext.request.get(publicUrl)).status(), 200, 'a visitor report does not remove a lesson');
    await visitor.goto(`${base}/library/rights`);
    await visitor.locator('[name=public_id]').fill(listing.public_id);
    await visitor.locator('[name=contact]').fill('rights-fixture@example.invalid');
    await visitor.locator('[name=details]').fill('Synthetic local rights request for the editor queue.');
    await visitor.getByRole('button', {name: 'Send request', exact: true}).click();
    await visitor.getByText('Your rights request has been sent to the library editors.').waitFor();

    await editor.goto(`${base}/admin/lesson-reviews?lang=en`);
    const rightsReview = editor.locator('form[action$="/lesson-reviews/rights"]').first();
    const removed = editor.waitForResponse(response => new URL(response.url()).pathname === '/api/admin/lesson-reviews/rights');
    await rightsReview.locator('[name=action]').selectOption('takedown');
    await rightsReview.locator('[name=reason]').fill('Synthetic local takedown drill');
    await rightsReview.getByRole('button', {name: 'Save review'}).click();
    const takedown = await removed;
    if (!takedown.ok()) assert.fail(await takedown.text());
    assert.equal((await visitorContext.request.get(publicUrl)).status(), 404);
    assert.deepEqual((await (await visitorContext.request.get(profileApi)).json()).lessons, [], "a taken-down lesson is removed from the portfolio");
    results.checks.lesson_reports_rights_and_takedown = true;
  } finally {
    await editorContext.close();
    await visitorContext.close();
  }
}
