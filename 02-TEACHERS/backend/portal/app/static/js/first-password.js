(function () {
  var STORE = "cbg-first-password-token";
  var HOUR = 60 * 60 * 1000;
  var SHAPE = /^[A-Za-z0-9_-]{43}$/;
  var KEPT = /^([A-Za-z0-9_-]{43})\.([0-9]{1,16})$/;
  var field = document.querySelector('input[name="token"]');
  if (!field) return;

  function wellFormed(token) {
    return typeof token === "string" && SHAPE.test(token);
  }

  function clearStore() {
    try { sessionStorage.removeItem(STORE); } catch (err) {}
  }

  // What the tab keeps is plain text: the token, a full stop, and the time it was first kept (milliseconds).
  function kept(raw) {
    var found = KEPT.exec(raw);
    return found ? {token: found[1], at: Number(found[2])} : null;
  }

  function readStore() {
    try {
      var raw = sessionStorage.getItem(STORE);
      if (!raw) return "";
      var saved = kept(raw);
      if (!saved || Date.now() - saved.at > HOUR) {
        clearStore();
        return "";
      }
      return saved.token;
    } catch (err) {
      return "";
    }
  }

  function writeStore(token) {
    try {
      var at = Date.now();
      var saved = kept(sessionStorage.getItem(STORE) || "");
      if (saved && saved.token === token) at = saved.at;
      sessionStorage.setItem(STORE, token + "." + at);
    } catch (err) {}
  }

  function searchParams() {
    try {
      return new URLSearchParams(String(location.search || "").replace(/^\?/, ""));
    } catch (err) {
      return new URLSearchParams();
    }
  }

  function addressWithoutToken() {
    var params = searchParams();
    params.delete("token");
    var query = params.toString();
    return location.pathname + (query ? "?" + query : "");
  }

  var hashToken = "";
  try {
    hashToken = new URLSearchParams(String(location.hash || "").replace(/^#/, "")).get("token") || "";
  } catch (err) {
    hashToken = "";
  }
  var queryHasToken = searchParams().has("token");
  if (hashToken || queryHasToken) {
    try { history.replaceState(null, "", addressWithoutToken()); } catch (err) {}
  }
  if (wellFormed(hashToken)) {
    writeStore(hashToken);
    field.value = hashToken;
  } else if (wellFormed(field.value)) {
    writeStore(field.value);
  } else {
    var kept = readStore();
    if (kept) field.value = kept;
  }
  if (field.form && field.form.addEventListener) {
    field.form.addEventListener("submit", function () { clearStore(); });
  }
}());
