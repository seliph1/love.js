#!/usr/bin/env node
// Escreve <diretorio>/build-info.json com os commits de origem (repositório
// love.js e, quando informados, love2d/love e love2d/megasource), a data de
// build e o SHA-256 dos binários do motor. Usado pelo build local e pelo CI
// para que a proveniência de cada build seja rastreável (e comparável via
// manifest).
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { execSync } = require('child_process');

const argv = process.argv.slice(2);
let target = null;
let loveDir = null;
let megasourceDir = null;

for (let i = 0; i < argv.length; i++) {
  const arg = argv[i];
  if (arg === '--love' && i + 1 < argv.length) {
    loveDir = argv[++i];
  } else if (arg === '--megasource' && i + 1 < argv.length) {
    megasourceDir = argv[++i];
  } else if (!arg.startsWith('--') && !target) {
    target = arg;
  } else {
    console.error('uso: node tools/write_build_info.js <diretorio-do-motor> [--love <dir>] [--megasource <dir>]');
    process.exit(1);
  }
}

if (!target) {
  console.error('uso: node tools/write_build_info.js <diretorio-do-motor> [--love <dir>] [--megasource <dir>]');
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

function readGitCommit(repoDir, label) {
  if (!repoDir) return null;
  const abs = path.resolve(repoDir);
  if (!fs.existsSync(abs)) {
    console.warn(`[aviso] repositório ${label} não encontrado em ${abs}; seguindo sem commit.`);
    return null;
  }
  try {
    return execSync('git rev-parse --short HEAD', {
      cwd: abs,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim() || null;
  } catch {
    console.warn(`[aviso] não foi possível ler o commit git de ${label}; seguindo sem ele.`);
    return null;
  }
}

const repoRoot = path.resolve(__dirname, '..');
const commit = readGitCommit(repoRoot, 'love.js');
const loveCommit = readGitCommit(loveDir, 'love2d/love');
const megasourceCommit = readGitCommit(megasourceDir, 'love2d/megasource');

const info = {
  commit,
  loveCommit,
  megasourceCommit,
  builtAt: new Date().toISOString(),
  sha256,
};
fs.writeFileSync(path.join(dir, 'build-info.json'), JSON.stringify(info, null, 2) + '\n');
const summary = [
  commit && `repo=${commit}`,
  loveCommit && `love=${loveCommit}`,
  megasourceCommit && `megasource=${megasourceCommit}`,
].filter(Boolean).join(', ');
console.log(`build-info.json escrito em ${dir}${summary ? ` (${summary})` : ''}`);
