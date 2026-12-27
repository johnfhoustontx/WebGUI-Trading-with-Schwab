import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdirSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { PostError } from './errors.js';
import { imageType } from './images.js';

/** What Windows calls each browser. `default` is whichever one Windows opens links with. */
export const BROWSERS = { edge: 'msedge', chrome: 'chrome', default: '' };

const COMPOSE = 'https://x.com/intent/tweet';
const KEEP_MS = 24 * 3600_000;
const TIMEOUT_MS = 30_000;

export const composeUrl = (text) => (text ? `${COMPOSE}?text=${encodeURIComponent(text)}` : COMPOSE);

// Fixed text: the link and the file names arrive as environment variables, so
// nothing a caller sends is ever run. No double quotes, which Windows would need
// escaped. One PNG or JPEG goes on the clipboard as a picture; anything else goes
// as copied files, because Windows cannot decode WEBP and holds one picture only.
export const SCRIPT = `
$ErrorActionPreference = 'Stop'
if ($env:X_POSTER_IMAGES) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $files = $env:X_POSTER_IMAGES.Split('|')
  $data = New-Object System.Windows.Forms.DataObject
  if ($files.Count -eq 1 -and $files[0] -notlike '*.webp') {
    $data.SetImage([System.Drawing.Image]::FromFile($files[0]))
  } else {
    $list = New-Object System.Collections.Specialized.StringCollection
    $list.AddRange([string[]]$files)
    $data.SetFileDropList($list)
  }
  [System.Windows.Forms.Clipboard]::SetDataObject($data, $true, 10, 100)
}
if ($env:X_POSTER_BROWSER) {
  Start-Process -FilePath $env:X_POSTER_BROWSER -ArgumentList '--new-window', $env:X_POSTER_URL
} else {
  Start-Process $env:X_POSTER_URL
}
`;

function runPowerShell(env) {
  const exe = path.win32.join(process.env.SystemRoot ?? 'C:\\Windows', 'System32\\WindowsPowerShell\\v1.0\\powershell.exe');
  return new Promise((resolve, reject) => {
    execFile(exe, ['-NoProfile', '-NonInteractive', '-STA', '-Command', SCRIPT],
      { env: { ...process.env, ...env }, windowsHide: true, timeout: TIMEOUT_MS },
      (err, _stdout, stderr) => (err ? reject(new Error(stderr.trim().split('\n')[0] || err.message)) : resolve()));
  });
}

/** Opens X's own compose window, filled in, or `url` when it is given. The person presses Post; this never does. */
export class Browser {
  constructor(dir, { browser = 'edge', platform = process.platform, run = runPowerShell } = {}) {
    Object.assign(this, { outbox: path.join(dir, 'outbox'), program: BROWSERS[browser], platform, run });
  }

  async open({ text, images, url = composeUrl(text) }) {
    if (this.platform !== 'win32') {
      throw new PostError('unsupported', 'browser mode works on Windows only; run x-poster on the PC where you are signed in', 501);
    }
    const files = this.#save(images);
    try {
      await this.run({ X_POSTER_URL: url, X_POSTER_BROWSER: this.program, X_POSTER_IMAGES: files.join('|') });
    } catch (err) {
      throw new PostError('browser_failed', `could not open the compose window: ${err.message}`, 500);
    }
    return files;
  }

  /** Kept for a day, so an image can still be attached by hand. */
  #save(images) {
    if (!images.length) return [];
    mkdirSync(this.outbox, { recursive: true, mode: 0o700 });
    for (const name of readdirSync(this.outbox)) {
      const old = path.join(this.outbox, name);
      if (Date.now() - statSync(old).mtimeMs > KEEP_MS) rmSync(old, { recursive: true, force: true });
    }
    const dir = path.join(this.outbox, randomUUID());
    mkdirSync(dir);
    return images.map(({ data }, i) => {
      const file = path.join(dir, `image-${i + 1}.${imageType(data)}`);
      writeFileSync(file, data);
      return file;
    });
  }
}
