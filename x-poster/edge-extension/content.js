// Takes the post out of the address before Business Suite can change it, then asks
// for it back once the composer is open. A sign-in or a redirect in between is fine:
// the post is kept for this tab.
const MARK = '#x-poster=';

(async () => {
  if (location.hash.startsWith(MARK)) {
    const raw = location.hash.slice(MARK.length);
    history.replaceState(history.state, '', location.pathname + location.search);
    try { await chrome.runtime.sendMessage({ keep: JSON.parse(decodeURIComponent(raw)) }); } catch { return; }
  }
  if (location.pathname.startsWith('/latest/composer')) await chrome.runtime.sendMessage({ fill: true });
})();

addEventListener('message', (e) => {
  if (e.source === window && e.data === 'x-poster:done') chrome.runtime.sendMessage({ done: true });
});
