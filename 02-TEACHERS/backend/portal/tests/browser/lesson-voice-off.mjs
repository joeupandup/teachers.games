import assert from 'node:assert/strict';

export async function testLessonVoiceOff(page, base) {
  await page.addInitScript(() => {
    if (!location.pathname.includes('/_lesson/')) return;
    const calls = {speech: 0, media: 0, webAudio: 0};
    window.cbgLessonVoiceProbe = calls;
    if (window.SpeechSynthesis) {
      Object.defineProperty(SpeechSynthesis.prototype, 'speak', {configurable: true, value() { calls.speech++; }});
    }
    Object.defineProperty(HTMLMediaElement.prototype, 'play', {configurable: true, value() {
      calls.media++;
      return Promise.resolve();
    }});
    if (window.AudioBufferSourceNode) {
      Object.defineProperty(AudioBufferSourceNode.prototype, 'start', {configurable: true, value() {
        calls.webAudio++;
      }});
    }
  });

  await assertSilentPreview(page, base, 'My body', ['What do you see with?', 'What do you hear with?', 'What do you count with?']);

  const title = 'Imported reading practice';
  const questions = ['What can the class see?', 'What can the class count?', 'What can the class read?'];
  const source = ['LESSON', `Title: ${title}`, 'Taught in: en', 'QUESTIONS',
    `${questions[0]} | Leaves | Sand`, `${questions[1]} | Stones | Rain`, `${questions[2]} | A story | A sound`, 'END LESSON'].join('\n');
  await page.goto(base + '/make-a-lesson?lang=en');
  const reply = page.locator('#cart-reply');
  if ((await reply.inputValue()).trim()) page.once('dialog', dialog => dialog.accept());
  await page.locator('[name=lesson_text_file]').setInputFiles({name:'imported.lesson.txt', mimeType:'text/plain', buffer:Buffer.from(source)});
  await page.locator('.cart-summary').getByRole('heading', {name: title, exact: true}).waitFor();
  await page.getByRole('button', {name: 'Save lesson', exact: true}).click();
  await page.locator('[data-cart-saved]').getByText('Saved in My lessons.').waitFor();
  await assertSilentPreview(page, base, title, questions);
}

async function assertSilentPreview(page, base, title, questions) {
  await page.goto(base + '/dashboard/lessons?lang=en');
  const lesson = page.locator('.cart-row').filter({hasText: title});
  await lesson.getByRole('button', {name: 'Try it in a game'}).click();
  const wrapper = page.frameLocator('dialog.lesson-preview iframe');
  const game = wrapper.frameLocator('iframe');
  await game.locator('#lesson-title', {hasText: title}).waitFor();
  for (const question of questions) {
    await game.locator('#question', {hasText: question}).waitFor();
    assert.equal(await game.locator('#reading').textContent(), 'Teacher reads');
    assert.deepEqual(await game.locator('body').evaluate(() => window.cbgLessonVoiceProbe),
      {speech: 0, media: 0, webAudio: 0});
    await pressNext(game, question);
  }
  await page.locator('dialog.lesson-preview').getByRole('button', {name: 'Close'}).click();
}

// The game runs in its own process (a sandboxed frame). A click sent to a frame that was drawn a moment ago can
// be lost by the browser before it reaches the game: the lead's dump of 22 Nov 2026 showed the game's page never
// reloaded and no click event arrived. A click that arrives changes the question at once, so Next is pressed
// again only while the same question is still showing.
async function pressNext(game, shown) {
  for (let attempt = 0; attempt < 4; attempt++) {
    await game.getByRole('button', {name: 'Next question'}).click();
    try {
      await game.locator('#question').filter({hasNotText: shown}).waitFor({timeout: 1500});
      return;
    } catch { /* The same question is still showing: the click did not arrive. */ }
  }
  throw new Error('The game did not move on after Next question: ' + shown);
}
