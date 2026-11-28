'use strict';

window.CBGLessonBoardReview = page => {
  const dialog = page.querySelector('[data-lesson-board-review]');
  if (!dialog) return null;
  const marks = dialog.querySelector('[data-board-review-marks]');
  const labels = dialog.querySelector('[data-board-review-labels]').content;
  const sections = new Map([...labels.querySelectorAll('[data-review-section]')]
    .map(node => [node.dataset.reviewSection, node.textContent]));
  const reasons = new Map([...labels.querySelectorAll('[data-review-reason]')]
    .map(node => [node.dataset.reviewReason, node.textContent]));
  let pending;

  function close() {
    if (dialog.open) dialog.close('cancel');
  }

  function fieldLabel(field) {
    const [, part, ...pieces] = field.split('/');
    const name = sections.get(part) || dialog.dataset.unknownSection;
    const place = pieces.filter(piece => /^\d+$/.test(piece)).map(piece => Number(piece) + 1).join('.');
    return place ? `${name} ${place}` : name;
  }

  function ask(challenge, titleFor) {
    if (pending || !/^[A-Za-z0-9_-]{43}$/.test(challenge?.confirm_own ?? '')
        || !Array.isArray(challenge.marks) || !challenge.marks.length) return Promise.resolve(null);
    marks.replaceChildren();
    for (const mark of challenge.marks) {
      const heading = document.createElement('h3');
      heading.textContent = titleFor(mark.lesson) || dialog.dataset.untitled;
      const list = document.createElement('ul');
      for (const problem of mark.red) {
        const line = document.createElement('li');
        line.textContent = `${fieldLabel(problem.field)} · ${reasons.get(problem.id) || dialog.dataset.unknownReason}`;
        list.append(line);
      }
      marks.append(heading, list);
    }
    dialog.returnValue = 'cancel';
    dialog.showModal();
    return new Promise(resolve => { pending = {resolve, proof: challenge.confirm_own}; });
  }

  dialog.addEventListener('close', () => {
    const request = pending;
    pending = null;
    marks.replaceChildren();
    request?.resolve(dialog.returnValue === 'confirm' ? request.proof : null);
  });
  return {ask, close};
};
