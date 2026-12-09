'use strict';
// Abre linaje en un split al lado del pane actual, en el repo donde esta parado ese pane.
// Si ya hay un pane "Linaje" en la pestana, lo cierra (alterna).
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const ETIQUETA = 'Linaje';
const SCRIPT = path.resolve(__dirname, '..', 'linaje.py');
const win = process.platform === 'win32';

function herdr(args) {
  const r = spawnSync(process.env.HERDR_BIN_PATH || 'herdr', args, {
    encoding: 'utf8', windowsHide: true, timeout: 5000,
  });
  if (r.status !== 0) throw new Error(r.stderr?.trim() || r.error?.message || `Fallo herdr ${args.join(' ')}`);
  return r.stdout.trim() ? JSON.parse(r.stdout).result : null;
}

function raizGit(carpeta) {
  const r = spawnSync('git', ['-C', carpeta, 'rev-parse', '--show-toplevel'], { encoding: 'utf8', windowsHide: true });
  return r.status === 0 && r.stdout.trim() ? path.normalize(r.stdout.trim()) : carpeta;
}

function main() {
  const panes = herdr(['pane', 'list']).panes;
  const origen = panes.find((p) => p.pane_id === process.env.HERDR_PANE_ID) || panes.find((p) => p.focused);
  if (!origen) throw new Error('No encontre el pane actual');

  const abiertos = panes.filter((p) => p.tab_id === origen.tab_id && p.label === ETIQUETA);
  if (abiertos.length) {
    for (const p of abiertos) herdr(['pane', 'close', p.pane_id]);
    return;
  }

  // Si el pane actual esta en un repo, se abre en su raiz; si no, linaje muestra el error.
  const carpeta = raizGit(origen.foreground_cwd || origen.cwd);
  const ancho = herdr(['pane', 'layout', '--pane', origen.pane_id]).layout.panes
    .find((p) => p.pane_id === origen.pane_id)?.rect.width ?? 0;
  const { pane } = herdr([
    'pane', 'split', origen.pane_id, '--direction', ancho >= 100 ? 'right' : 'down', '--cwd', carpeta,
  ]);
  herdr(['pane', 'rename', pane.pane_id, ETIQUETA]);
  // Al salir de linaje el shell se cierra y con el, el pane.
  const cmd = win ? `& python "${SCRIPT}"; exit` : `python3 "${SCRIPT}"; exit`;
  herdr(['pane', 'run', pane.pane_id, cmd]);
}

try {
  main();
} catch (err) {
  console.error(err.message);
  process.exitCode = 1;
}
