// The Game Well has an address of its own. This is the small page at the old one. A browser keeps what it has saved for
// each address apart, so this page packs it: the medals, the passport and the settings of this browser. For a teacher
// who is signed in, the server adds a pass that is good for five minutes. The parcel travels behind the # of the
// address, where no server and no log sees it. The Well opens it (GameWell/world/js/core/arrive.js) and takes it out.
(function () {
  var door = document.getElementById('door').dataset, WEEK = 6048e5;
  function saved(name) { try { return localStorage.getItem(name); } catch (blocked) { return null; } }
  function parcel() {
    var pack = {}, kept = {}, names = [], room = 48000;
    if (door.pass) pack.pass = door.pass;
    if (/^#play=/.test(location.hash)) pack.hash = location.hash.slice(0, 200);
    try {
      for (var i = 0; i < localStorage.length; i++) if (/^(tg3dg?|gw)\./.test(localStorage.key(i))) names.push(localStorage.key(i));
    } catch (blocked) { /* A browser that saves nothing has nothing to bring. */ }
    // The small ones first, so that one very large page of a teacher's own never leaves the medals behind.
    names.map(function (name) { return [name, String(saved(name))]; })
      .sort(function (a, b) { return a[1].length - b[1].length; })
      .forEach(function (row) { if ((room -= row[0].length + row[1].length) >= 0) { kept[row[0]] = row[1]; pack.kept = kept; } });
    var bytes = new TextEncoder().encode(JSON.stringify(pack)), text = '';
    for (var n = 0; n < bytes.length; n++) text += String.fromCharCode(bytes[n]);
    return '#arrive=' + btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function go() { location.replace(door.to + (door.pack ? parcel() : location.hash)); }
  // A school's filter may not know the new address yet. Then the Well opens here, as it always did.
  function stay() { location.replace(door.stay + location.hash); }
  if (Date.now() - Number(saved('well.reached')) < WEEK) { go(); return; }
  var limit = new AbortController(), timer = setTimeout(function () { limit.abort(); }, 5000);
  fetch(door.here, { mode: 'cors', credentials: 'omit', cache: 'no-store', signal: limit.signal }).then(function (answer) {
    clearTimeout(timer);
    if (!answer.ok) throw Error('closed');
    try { localStorage.setItem('well.reached', String(Date.now())); } catch (blocked) { /* It is asked again next time. */ }
    go();
  }).catch(stay);
})();
