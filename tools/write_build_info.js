#!/usr/bin/env node
// Escreve <diretorio>/build-info.json com o commit de origem, a data de build e
// o SHA-256 dos binários do motor. Usado pelo build local e pelo CI para que a
// proveniência de cada build seja rastreável (e comparável via manifest).
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { execSync } = require('child_process');

const target = process.argv[2];
if (!target) {
  console.error('uso: node tools/write_build_info.js <diretorio-do-motor>');
  process.exit(1);
}

const dir = path.resolve(target);
if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) {
  console.error(`[erro] diretório inexistente: ${dir}`);
  process.exit(1);
}

const sha256 = {};
for (const name of ['love.js', 'love.wasm']) {
  const file = path.join(dir, name);
  if (!fs.existsSync(file)) {
    console.warn(`[aviso] ${name} ausente em ${dir}`);
    continue;
  }
  sha256[name] = crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

if (!Object.keys(sha256).length) {
  console.error(`[erro] nenhum binário do motor encontrado em ${dir}`);
  process.exit(1);
}

let commit = null;
try {
  commit = execSync('git rev-parse --short HEAD', {
    cwd: path.resolve(__dirname, '..'),
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'ignore'],
  }).trim() || null;
} catch {
  console.warn('[aviso] não foi possível ler o commit do git; seguindo sem ele.');
}

const info = { commit, builtAt: new Date().toISOString(), sha256 };
fs.writeFileSync(path.join(dir, 'build-info.json'), JSON.stringify(info, null, 2) + '\n');
console.log(`build-info.json escrito em ${dir}${commit ? ` (commit ${commit})` : ''}`);
