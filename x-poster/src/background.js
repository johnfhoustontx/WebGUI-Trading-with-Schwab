import { execFile } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, renameSync, rmSync, statSync } from 'node:fs';
import { connect, createServer } from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const TASK = 'x-poster watcher';
const LOG_BYTES = 1_000_000;
const PIPE = process.platform === 'win32' ? '\\\\.\\pipe\\x-poster-watch' : '\0x-poster-watch';

/** Appends to a file that is started again at 1 MB, keeping one old copy. */
export function fileLog(file) {
  mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  return (line) => {
    try {
      if (existsSync(file) && statSync(file).size > LOG_BYTES) renameSync(file, `${file}.old`);
      appendFileSync(file, `${new Date().toLocaleString()}  ${line.replaceAll('\u0007', '')}\n`);
    } catch { /* a full disk must not stop the watcher */ }
  };
}

/**
 * Holds the one-watcher-at-a-time pipe, which Windows frees by itself when the
 * process ends. Resolves false when another watcher has it.
 */
export function claim({ status, stop, pipe = PIPE }) {
  return new Promise((resolve, reject) => {
    const server = createServer((socket) => {
      socket.on('error', () => {});
      socket.once('data', (data) => {
        const stopping = data.toString() === 'stop';
        socket.end(stopping ? 'stopping' : status(), () => { if (stopping) stop(); });
      });
    });
    server.on('error', (err) => (err.code === 'EADDRINUSE' || err.code === 'EACCES' ? resolve(false) : reject(err)));
    server.listen(pipe, () => { server.unref(); resolve(server); });
  });
}

/** Asks the running watcher for `status` or to `stop`; null when none is running. */
export function ask(what, pipe = PIPE) {
  return new Promise((resolve) => {
    const socket = connect(pipe, () => socket.write(what));
    let answer = '';
    socket.setTimeout(5000, () => { socket.destroy(); resolve(answer || null); });
    socket.on('data', (d) => { answer += d; });
    socket.on('error', () => resolve(null));
    socket.on('close', () => resolve(answer || null));
  });
}

// A task that repeats every 2 minutes and never starts a second copy: it starts the
// watcher after sign-in, and again if it ever stops. No administrator rights needed.
// No double quotes, which Windows would need escaped: [char]34 stands in for them.
export const INSTALL = `
$ErrorActionPreference = 'Stop'
$q = [string][char]34
$arguments = '//B //Nologo ' + (($env:X_POSTER_VBS, $env:X_POSTER_NODE, $env:X_POSTER_WATCH | ForEach-Object { $q + $_ + $q }) -join ' ')
$action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\\wscript.exe') -Argument $arguments
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 2)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $env:X_POSTER_TASK -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $env:X_POSTER_TASK
`;

export const UNINSTALL = `
$ErrorActionPreference = 'Stop'
if (Get-ScheduledTask -TaskName $env:X_POSTER_TASK -ErrorAction SilentlyContinue) {
  Unregister-ScheduledTask -TaskName $env:X_POSTER_TASK -Confirm:$false
}
`;

function powershell(script, env) {
  if (process.platform !== 'win32') throw new Error('running in the background works on Windows only');
  const exe = path.join(process.env.SystemRoot ?? 'C:\\Windows', 'System32\\WindowsPowerShell\\v1.0\\powershell.exe');
  return new Promise((resolve, reject) => {
    execFile(exe, ['-NoProfile', '-NonInteractive', '-Command', script],
      { env: { ...process.env, X_POSTER_TASK: TASK, ...env }, windowsHide: true, timeout: 60_000 },
      (err, _out, stderr) => (err ? reject(new Error(stderr.trim().split('\n')[0] || err.message)) : resolve()));
  });
}

/** The first version started a visible window from the Startup folder. */
function removeOldStartup() {
  if (process.env.APPDATA) {
    rmSync(path.join(process.env.APPDATA, 'Microsoft/Windows/Start Menu/Programs/Startup/x-poster-watch.cmd'), { force: true });
  }
}

export async function install(watchScript) {
  await powershell(UNINSTALL, {});
  await ask('stop');
  removeOldStartup();
  await powershell(INSTALL, {
    X_POSTER_VBS: fileURLToPath(new URL('./run-hidden.vbs', import.meta.url)),
    X_POSTER_NODE: process.execPath,
    X_POSTER_WATCH: watchScript,
  });
}

export async function uninstall() {
  await powershell(UNINSTALL, {});
  removeOldStartup();
  await ask('stop');
}
