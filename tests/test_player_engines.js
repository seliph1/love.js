// Executa o bloco real de resolução de motores de player.html e valida o comportamento.
// Uso: node tests/test_player_engines.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(ROOT, 'player.html'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, 'engines', 'manifest.json'), 'utf8'));

const start = html.indexOf('const params = new URLSearchParams');
const end = html.indexOf('let resolvedEngine = null;');
if (start < 0 || end <= start) {
  console.error('FAIL - bloco de resolução de motores não encontrado em player.html');
  process.exit(1);
}
const block = html.slice(start, end);

let failures = 0;
function check(cond, msg) {
  console.log((cond ? 'ok - ' : 'FAIL - ') + msg);
  if (!cond) failures++;
}

function load(search, fetchImpl) {
  const sandbox = {
    window: { location: { search } },
    console: { warn() {}, log() {}, error() {} },
    URLSearchParams,
    fetch: fetchImpl || (async () => { throw new Error('offline'); }),
  };
  const context = vm.createContext(sandbox);
  return vm.runInContext(
    block + '\n;({ requestedVersion, resolveEngine, loadEngineManifest, FALLBACK_MANIFEST })',
    context
  );
}

(async () => {
  const noVersion = load('');
  check(noVersion.requestedVersion === '', 'sem ?v, requestedVersion fica vazio');

  const def = noVersion.resolveEngine(manifest);
  check(def.id === manifest.default, 'sem ?v resolve para manifest.default (' + manifest.default + ')');
  check(def.runtime === 'love12', 'motor padrão usa runtime love12');

  const production = manifest.engines.filter((e) => !e.localOnly);
  const local = manifest.engines.filter((e) => e.localOnly);
  check(production.length >= 2, 'manifesto declara ao menos dois motores de produção');

  for (const engine of production) {
    const resolved = load('?v=' + encodeURIComponent(engine.id)).resolveEngine(manifest);
    check(resolved.id === engine.id && resolved.dir === engine.dir,
      'v=' + engine.id + ' resolve para ' + engine.dir);
    check(resolved.runtime === engine.runtime,
      'v=' + engine.id + ' usa runtime ' + engine.runtime);
  }

  for (const engine of local) {
    const resolved = load('?v=' + encodeURIComponent(engine.id)).resolveEngine(manifest);
    check(resolved.localOnly === true, 'v=' + engine.id + ' é marcado localOnly');
  }

  let threw = null;
  try {
    load('?v=does-not-exist').resolveEngine(manifest);
  } catch (err) {
    threw = err;
  }
  check(!!threw && /desconhecida/.test(threw.message), 'id desconhecido lança erro claro');
  check(!!threw && manifest.engines.every((e) => threw.message.includes(e.id)),
    'mensagem de erro lista todos os ids disponíveis');

  const offline = await load('').loadEngineManifest();
  check(offline.engines.length === 2 && offline.default === '12.0',
    'falha de rede cai no manifesto embutido');

  const online = await load('', async () => ({ ok: true, json: async () => manifest })).loadEngineManifest();
  check(online === manifest, 'manifesto é carregado quando disponível');

  const notFound = await load('', async () => ({ ok: false, status: 404, json: async () => ({}) })).loadEngineManifest();
  check(notFound.engines.length === 2, 'HTTP 404 cai no manifesto embutido');

  check(/canal local de desenvolvimento/.test(html), 'player.html explica o canal local de desenvolvimento');
  check(!/12-test/.test(html), 'player.html não menciona mais o id antigo 12-test');

  console.log('\nFAILURES: ' + failures);
  process.exit(failures ? 1 : 0);
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
