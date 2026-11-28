'use strict';

(() => {
  const ink = '#172744';
  const blue = '#2f63f0';
  const gold = '#f7a21b';
  const green = '#26735a';
  const redRoof = '#ad3a4f';

  function path(ctx, points, color, closed = true) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (const point of points.slice(1)) ctx.lineTo(...point);
    if (closed) {
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
    }
    ctx.strokeStyle = closed ? ink : color;
    ctx.stroke();
  }

  function oval(ctx, x, y, width, height, color) {
    ctx.beginPath();
    ctx.ellipse(x, y, width, height, 0, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.strokeStyle = ink;
    ctx.stroke();
  }

  function shape(ctx, name) {
    const points = {
      square: [[37, 37], [123, 37], [123, 123], [37, 123]],
      triangle: [[80, 25], [137, 125], [23, 125]],
      rectangle: [[19, 46], [141, 46], [141, 114], [19, 114]],
      diamond: [[80, 20], [138, 80], [80, 140], [22, 80]],
    };
    const sides = {pentagon: 5, hexagon: 6, star: 10};
    if (Object.hasOwn(points, name)) {
      path(ctx, points[name], blue);
    } else if (Object.hasOwn(sides, name)) {
      const vertices = Array.from({length: sides[name]}, (_, index) => {
        const angle = index * 2 * Math.PI / sides[name] - Math.PI / 2;
        const radius = name === 'star' && index % 2 ? 25 : 57;
        return [80 + radius * Math.cos(angle), 80 + radius * Math.sin(angle)];
      });
      path(ctx, vertices, blue);
    } else if (name === 'circle' || name === 'oval') {
      oval(ctx, 80, 80, 54, name === 'circle' ? 54 : 35, blue);
    } else if (name === 'heart') {
      ctx.beginPath();
      ctx.moveTo(80, 130);
      ctx.bezierCurveTo(12, 89, 17, 44, 47, 42);
      ctx.bezierCurveTo(62, 41, 72, 47, 80, 58);
      ctx.bezierCurveTo(88, 47, 98, 41, 113, 42);
      ctx.bezierCurveTo(143, 44, 148, 89, 80, 130);
      ctx.fillStyle = blue;
      ctx.fill();
      ctx.strokeStyle = ink;
      ctx.stroke();
    }
  }

  function clock(ctx, hour, minute) {
    if (!/^(?:[1-9]|1[0-2])$/.test(hour) || !/^[0-5][0-9]$/.test(minute)) return;
    oval(ctx, 80, 80, 67, 67, '#fbf8f2');
    ctx.font = 'bold 14px system-ui';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = ink;
    for (let numeral = 1; numeral <= 12; numeral++) {
      const angle = numeral * Math.PI / 6;
      ctx.fillText(String(numeral), 80 + 52 * Math.sin(angle), 80 - 52 * Math.cos(angle));
    }
    function hand(turns, length, width) {
      const angle = turns * 2 * Math.PI;
      ctx.lineWidth = width;
      path(ctx, [[80, 80], [80 + length * Math.sin(angle), 80 - length * Math.cos(angle)]], ink, false);
    }
    hand((Number(hour) + Number(minute) / 60) / 12, 29, 5);
    hand(Number(minute) / 60, 43, 3);
  }

  function place(ctx, name) {
    const coordinates = {in: [80, 99], on: [80, 69], under: [80, 123], 'next-to': [127, 99],
      behind: [106, 77], 'in-front-of': [104, 110], between: [80, 103]};
    if (!Object.hasOwn(coordinates, name)) return;
    const [x, y] = coordinates[name];
    const ball = () => oval(ctx, x, y, 13, 13, gold);
    function box(left, top, width, height) {
      ctx.fillStyle = '#dce7ff';
      ctx.fillRect(left, top, width, height);
      ctx.strokeStyle = ink;
      ctx.strokeRect(left, top, width, height);
    }
    path(ctx, [[13, 138], [147, 138]], ink, false);
    if (name === 'behind') ball();
    if (name === 'between') {
      box(20, 79, 32, 58);
      box(108, 79, 32, 58);
    } else if (name === 'under') {
      path(ctx, [[42, 136], [42, 87], [118, 87], [118, 136]], ink, false);
      box(32, 76, 96, 11);
    } else {
      box(43, 82, 72, 48);
    }
    if (name !== 'behind') ball();
  }

  const diagrams = {
    plant(ctx) {
      path(ctx, [[10, 108], [150, 108], [150, 148], [10, 148]], '#debf94');
      path(ctx, [[79, 52], [79, 114], [57, 135]], green, false);
      path(ctx, [[79, 114], [103, 136]], green, false);
      path(ctx, [[79, 91], [48, 69], [39, 70], [48, 89]], green);
      path(ctx, [[79, 80], [109, 60], [120, 61], [108, 79]], green);
      for (const [x, y] of [[80, 27], [99, 44], [80, 61], [61, 44]]) oval(ctx, x, y, 13, 13, gold);
      oval(ctx, 80, 44, 10, 10, '#fbedb6');
    },
    face(ctx) {
      oval(ctx, 32, 81, 11, 15, '#ebbf97');
      oval(ctx, 128, 81, 11, 15, '#ebbf97');
      oval(ctx, 80, 79, 47, 59, '#ebbf97');
      oval(ctx, 61, 65, 9, 5, '#fff');
      oval(ctx, 99, 65, 9, 5, '#fff');
      oval(ctx, 61, 65, 3, 3, ink);
      oval(ctx, 99, 65, 3, 3, ink);
      path(ctx, [[79, 70], [74, 89], [84, 89]], ink, false);
      path(ctx, [[64, 106], [78, 112], [94, 106]], ink, false);
    },
    body(ctx) {
      oval(ctx, 80, 29, 15, 19, '#ebbf97');
      path(ctx, [[61, 49], [99, 49], [123, 81], [112, 92], [96, 72], [96, 103],
        [91, 147], [80, 147], [77, 108], [73, 147], [60, 147], [61, 72], [46, 92], [35, 81]], blue);
    },
    house(ctx) {
      path(ctx, [[34, 65], [126, 65], [126, 138], [34, 138]], '#fff1d9');
      path(ctx, [[22, 68], [80, 23], [138, 68]], redRoof);
      path(ctx, [[70, 100], [91, 100], [91, 138], [70, 138]], '#ebbf97');
      for (const left of [45, 100]) {
        path(ctx, [[left, 81], [left + 15, 81], [left + 15, 98], [left, 98]], '#dce7ff');
      }
    },
  };

  function showPins(ctx, pinData) {
    if (!pinData) return;
    const pins = JSON.parse(pinData);
    ctx.font = 'bold 10px system-ui';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const location = percent => Math.max(9, Math.min(151, percent * 1.6));
    pins.forEach(([xPercent, yPercent], index) => {
      const x = location(xPercent);
      const y = location(yPercent);
      oval(ctx, x, y, 8, 8, 'white');
      ctx.fillStyle = ink;
      ctx.fillText(String(index + 1), x, y);
    });
  }

  for (const canvas of document.querySelectorAll('canvas[data-lesson-source-picture]')) {
    const [prefix, kind, first, second] = canvas.dataset.lessonSourcePicture.split(':');
    if (prefix !== 'drawn') continue;
    const ctx = canvas.getContext('2d');
    if (!ctx) continue;
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    if (kind === 'shape') shape(ctx, first);
    else if (kind === 'clock') clock(ctx, first, second);
    else if (kind === 'place') place(ctx, first);
    else if (kind === 'diagram' && Object.hasOwn(diagrams, first)) {
      diagrams[first](ctx);
      showPins(ctx, canvas.dataset.lessonPicturePins);
    }
  }
})();
