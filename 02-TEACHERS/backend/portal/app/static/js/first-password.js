const fragment = new URLSearchParams(location.hash.slice(1));
const token = fragment.get('token');
if (token) {
    history.replaceState(null, '', location.pathname);
    if (/^[A-Za-z0-9_-]{43}$/.test(token)) {
        document.querySelector('input[name="token"]').value = token;
    }
}
