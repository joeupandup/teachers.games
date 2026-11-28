import assert from 'node:assert/strict';

export async function testLessonPreview(browser, cart, base, external) {
  const adminContext = await browser.newContext();
  await adminContext.route('**/*', route => {
    if (new URL(route.request().url()).origin !== base) {
      external.push(route.request().url());
      return route.abort();
    }
    return route.continue();
  });
  try {
    const admin = await adminContext.newPage();
    await admin.goto(base + '/login');
    await admin.locator('#login').fill('operator');
    await admin.locator('#password').fill('LocalFixture!42Password');
    await Promise.all([admin.waitForURL('**/dashboard'), admin.getByRole('button', {name:'Sign in', exact:true}).click()]);
    await admin.goto(base + '/admin/games');
    const fixture = admin.getByRole('row').filter({hasText:'Browser lesson preview sandbox'});
    await fixture.getByText('Lesson readiness', {exact:true}).click();
    await fixture.getByRole('button', {name:'Allow lessons'}).click();
    await fixture.getByText('Lesson readiness', {exact:true}).click();
    await fixture.getByRole('button', {name:'Stop lessons'}).waitFor();

    await cart.goto(base + '/dashboard/lessons?lang=en');
    const row = cart.locator('.cart-row').filter({hasText:'My body'});
    await row.getByRole('button', {name:'Try it in a game'}).click();
    const outer = cart.locator('dialog.lesson-preview iframe');
    await outer.waitFor();
    assert.equal(await outer.getAttribute('sandbox'), null);
    assert.equal(await outer.getAttribute('allow'), 'autoplay');
    assert.equal(await outer.getAttribute('referrerpolicy'), 'no-referrer');
    const wrapper = cart.frameLocator('dialog.lesson-preview iframe');
    const inner = wrapper.locator('iframe');
    await inner.waitFor();
    assert.equal(await inner.getAttribute('sandbox'), 'allow-scripts');
    assert.equal(await inner.getAttribute('allow'), 'autoplay');
    assert.equal(await inner.getAttribute('referrerpolicy'), 'no-referrer');
    assert.match(await inner.getAttribute('src'), /\/play-frame\/browser-lesson-preview-sandbox\/_lesson\/1#classboard=[a-f0-9]{32}$/);
    const game = wrapper.frameLocator('iframe');
    await game.locator('#lesson-title', {hasText:'My body'}).waitFor();
    assert.equal(await game.locator('#question').textContent(), 'What do you see with?');
    assert.equal(await game.locator('#reading').textContent(), 'Teacher reads');
    assert.equal(await outer.evaluate(frame => frame === document.activeElement), true);
    assert.equal(await inner.evaluate(frame => frame === document.activeElement), true);
    await game.getByRole('button', {name:'Next question'}).click();
    assert.equal(await game.locator('#question').textContent(), 'What do you hear with?');
    await cart.locator('dialog.lesson-preview').getByRole('button', {name:'Close'}).click();
    assert.equal(await row.getByRole('button', {name:'Try it in a game'}).evaluate(button => button === document.activeElement), true);
    await cart.goto(base + '/play-frame/browser-lesson-preview-sandbox');
    await cart.locator('#lesson-title', {hasText:'Everyday questions'}).waitFor();
    assert.equal(await cart.locator('#question').textContent(), 'What is your favorite color?');
  } finally {
    await adminContext.close();
  }
}
