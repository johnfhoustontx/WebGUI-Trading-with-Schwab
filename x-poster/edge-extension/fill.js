/**
 * Runs inside Business Suite's composer. Puts in the text and the image, and says how
 * it went. It never presses Publish. Self-contained: the browser sends its source.
 */
export function fill(text, jpeg, imageUrl) {
  const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
  const until = async (find, ms) => {
    for (const end = Date.now() + ms; ;) {
      const found = find();
      if (found || Date.now() > end) return found;
      await sleep(400);
    }
  };
  const button = (label) => [...document.querySelectorAll('[role=button], button')].find((b) => label.test(b.innerText.trim()));
  const editor = () => document.querySelector('[contenteditable=true][role=combobox], [contenteditable=true][role=textbox]');
  const hasMedia = () => /^\s*\d+ [x×] \d+\s*$/m.test(document.body.innerText);

  const say = (message, good) => {
    const box = document.createElement('div');
    box.id = 'x-poster-note';
    box.textContent = message;
    box.title = 'Click to close';
    Object.assign(box.style, {
      position: 'fixed', top: '12px', left: '50%', transform: 'translateX(-50%)', zIndex: 99999, maxWidth: '640px',
      padding: '12px 18px', borderRadius: '8px', font: '600 14px sans-serif', cursor: 'pointer', userSelect: 'text',
      color: '#fff', background: good ? '#1b6e3c' : '#a3261b', boxShadow: '0 4px 16px #0006',
    });
    box.onclick = () => box.remove();
    document.getElementById(box.id)?.remove();
    document.body.append(box);
  };

  const addText = async () => {
    const box = editor();
    box.focus();
    const data = new DataTransfer();
    data.setData('text/plain', text);
    box.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
    const flat = (s) => s.replace(/\s+/g, '');
    const ok = await until(() => flat(editor()?.innerText ?? '') === flat(text), 5000);
    editor()?.blur(); // closes the hashtag suggestions
    return Boolean(ok);
  };

  /** "Add photo/video" makes a file picker. For that one click it is answered with our image. */
  const addImage = async () => {
    const add = await until(() => button(/^Add photo(\/video)?$/i), 15_000);
    if (!add) return false;
    const file = new File([Uint8Array.from(atob(jpeg), (c) => c.charCodeAt(0))], 'card.jpg', { type: 'image/jpeg' });
    const proto = HTMLInputElement.prototype;
    const real = proto.click;
    let answered = false;
    proto.click = function click() {
      if (this.type !== 'file' || answered) return real.call(this);
      answered = true;
      setTimeout(() => { // the page starts listening only after the click
        const data = new DataTransfer();
        data.items.add(file);
        this.files = data.files;
        // As a browser does. Business Suite listens to the first of the two.
        for (const type of ['input', 'change']) this.dispatchEvent(new Event(type, { bubbles: true }));
      }, 300);
      return undefined;
    };
    try {
      add.click();
      await until(() => answered, 3000);
    } finally {
      proto.click = real;
    }
    return answered && Boolean(await until(hasMedia, 60_000));
  };

  (async () => {
    // A window behind another one may not draw until it is brought forward.
    if (!await until(editor, 20 * 60_000)) return;
    await sleep(1000);
    if (editor().innerText.trim() || hasMedia()) { // someone's draft: never written over
      return say('There was already a draft here, so x-poster left it alone. Close this window and open the post again.', false);
    }
    const imageOk = jpeg ? await addImage() : false; // first, so the link does not grow a preview card instead
    const textOk = await addText();
    window.postMessage('x-poster:done', location.origin);
    if (!textOk) return say('x-poster could not fill in the text. Close this window and open the post again.', false);
    if (!imageOk) {
      return say(`The image is missing, and Instagram needs one: as it is, this goes to Facebook only. ${imageUrl ? `Add it yourself: ${imageUrl}` : 'Add a photo, or publish to Facebook alone.'}`, false);
    }
    if (!await until(() => button(/^Publish$/), 10_000)) {
      return say('Filled in, but it is not going to both Facebook and Instagram. Check "Post to" before you publish.', false);
    }
    return say('Ready for Facebook and Instagram. Check the post, then press Publish.', true);
  })().catch((err) => say(`x-poster stopped: ${err.message}`, false));
}
