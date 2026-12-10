'use strict';
// Corre linaje dentro del pane actual, en la carpeta donde esta parada la terminal.
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const SCRIPT = path.resolve(__dirname, '..', 'linaje.py');
const win = process.platform === 'win32';

function herdr(args) {
  const r = spawnSync(process.env.HERDR_BIN_PATH || 'herdr', args, {
    encoding: 'utf8', windowsHide: true, timeout: 5000,
  });
  if (r.status !== 0) throw new Error(r.stderr?.trim() || r.error?.message || `Fallo herdr ${args.join(' ')}`);
  return r.stdout.trim() ? JSON.parse(r.stdout).result : null;
}

function main() {
  const panes = herdr(['pane', 'list']).panes;
  const origen = panes.find((p) => p.pane_id === process.env.HERDR_PANE_ID) || panes.find((p) => p.focused);
  if (!origen) throw new Error('No encontre el pane actual');

  // Si hay un agente corriendo, el comando se tipearia dentro de el en vez de en el shell.
  if (origen.agent) {
    throw new Error(`Este pane tiene un agente (${origen.agent}) corriendo: abri linaje en un pane con la terminal libre`);
  }

  // Corre linaje en el mismo pane, en la carpeta donde ya esta parada la terminal.
  // Con q vuelve al prompt; si la carpeta no es un repo, linaje lo avisa y vuelve al prompt.
  const cmd = win ? `& python "${SCRIPT}"` : `python3 "${SCRIPT}"`;
  herdr(['pane', 'run', origen.pane_id, cmd]);
}

try {
  main();
} catch (err) {
  console.error(err.message);
  process.exitCode = 1;
}
