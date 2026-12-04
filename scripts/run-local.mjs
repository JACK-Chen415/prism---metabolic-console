#!/usr/bin/env node
/**
 * Cross-platform dispatcher for the local development scripts.
 *
 * Usage:
 *   node scripts/run-local.mjs start [-- <extra args>]
 *   node scripts/run-local.mjs stop  [-- <extra args>]
 *
 * Windows delegates to the PowerShell scripts; macOS and Linux use the
 * POSIX shell scripts. Extra arguments are forwarded verbatim, so
 * `npm run dev:local -- --skip-seed` works on every platform.
 */

import { spawn } from 'node:child_process';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const action = process.argv[2];
const extraArgs = process.argv.slice(3).filter(arg => arg !== '--');

const isWindows = process.platform === 'win32';

const targets = {
  start: {
    // Use the explicit .exe name: CreateProcess does not apply PATHEXT.
    win32: { command: 'powershell.exe', args: ['-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path.join(scriptDir, 'start-local.ps1')] },
    posix: { command: 'bash', args: [path.join(scriptDir, 'start-local.sh')] },
  },
  stop: {
    win32: { command: 'powershell.exe', args: ['-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', path.join(scriptDir, 'stop-local.ps1')] },
    posix: { command: 'bash', args: [path.join(scriptDir, 'stop-local.sh')] },
  },
};

if (!action || !targets[action]) {
  console.error('Usage: node scripts/run-local.mjs <start|stop> [-- extra args]');
  process.exit(2);
}

const target = isWindows ? targets[action].win32 : targets[action].posix;

const child = spawn(target.command, [...target.args, ...extraArgs], {
  stdio: 'inherit',
  cwd: path.resolve(scriptDir, '..'),
  // The PowerShell scripts are Windows-only; never try to run them elsewhere.
  shell: false,
});

child.on('error', error => {
  console.error(`[prism-local] Failed to run ${target.command}: ${error.message}`);
  if (!isWindows && action === 'start') {
    console.error('[prism-local] On macOS/Linux you can also run ./scripts/start-local.sh directly.');
  }
  process.exit(1);
});

child.on('exit', code => process.exit(code ?? 1));
