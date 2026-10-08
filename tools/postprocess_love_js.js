/**
 * tools/postprocess_love_js.js
 * 
 * Pós-processador para o runtime JavaScript gerado pelo Emscripten para o LÖVE 12:
 * 1. Proteção de ponteiro nulo para getWasmTableEntry (evita TypeError: getWasmTableEntry(...) is not a function).
 * 2. Síntese de evento 'keypress' e desduplicação de timestamps para suporte robusto a love.textinput e atalhos.
 */

const fs = require('fs');
const path = require('path');

function postProcess(filePath) {
  if (!fs.existsSync(filePath)) {
    console.error(`[ERRO] Arquivo não encontrado: ${filePath}`);
    process.exit(1);
  }

  let code = fs.readFileSync(filePath, 'utf8');
  let modified = false;

  // 1. Patch: getWasmTableEntry
  const originalTableEntry = 'var getWasmTableEntry=funcPtr=>{var func=wasmTableMirror[funcPtr];if(!func){wasmTableMirror[funcPtr]=func=wasmTable.get(funcPtr)}return func};';
  const safeTableEntry = 'var getWasmTableEntry=funcPtr=>{if(!funcPtr)return()=>{};var func=wasmTableMirror[funcPtr];if(!func){try{if(wasmTable&&typeof wasmTable.get==="function"){func=wasmTable.get(funcPtr);wasmTableMirror[funcPtr]=func;}}catch(e){}}return(typeof func==="function")?func:((...args)=>{console.warn("[LÖVE Wasm Table] Call to unmapped funcPtr:",funcPtr);});};';

  if (code.includes(originalTableEntry)) {
    code = code.replace(originalTableEntry, safeTableEntry);
    console.log('[OK] Patch getWasmTableEntry aplicado.');
    modified = true;
  } else if (code.includes('var getWasmTableEntry=funcPtr=>{if(!funcPtr)return()=>{};')) {
    console.log('[INFO] getWasmTableEntry já possui a proteção de ponteiro nulo.');
  } else {
    console.warn('[AVISO] Padrão de getWasmTableEntry não reconhecido.');
  }

  // 2. Patch: Keyboard Event Handler
  const keyHandlerPattern = /stringToUTF8\(e\.locale\|\|"",keyEventData\+128,32\);if\(getWasmTableEntry\(callbackfunc\)\(eventTypeId,keyEventData,userData\)\)e\.preventDefault\(\)\};/;
  const patchedKeyHandler = 'stringToUTF8(e.locale||"",keyEventData+128,32);if(eventTypeId===1&&!e._synthetic&&e.timeStamp&&e.timeStamp===JSEvents.lastSyntheticKeyTime)return;if(eventTypeId===2&&e.timeStamp&&e.timeStamp===JSEvents.lastKeydownTime)return;if(eventTypeId===2)JSEvents.lastKeydownTime=e.timeStamp;if(eventTypeId===3&&e.timeStamp&&e.timeStamp===JSEvents.lastKeyupTime)return;if(eventTypeId===3)JSEvents.lastKeyupTime=e.timeStamp;var consumed=getWasmTableEntry(callbackfunc)(eventTypeId,keyEventData,userData);if(eventTypeId===2&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&e.key&&e.key.length===1&&e.key!==\'Enter\'){JSEvents.lastSyntheticKeyTime=e.timeStamp;try{var kp=new KeyboardEvent(\'keypress\',{key:e.key,charCode:e.key.charCodeAt(0),keyCode:e.keyCode,which:e.which,bubbles:false,cancelable:true});kp._synthetic=true;eventHandler.target.dispatchEvent(kp)}catch(err){}e.preventDefault()}else if(consumed)e.preventDefault()};';

  if (keyHandlerPattern.test(code)) {
    code = code.replace(keyHandlerPattern, patchedKeyHandler);
    console.log('[OK] Patch de eventos de teclado (keypress / textinput) aplicado.');
    modified = true;
  } else if (code.includes('JSEvents.lastSyntheticKeyTime')) {
    console.log('[INFO] Eventos de teclado já contêm o patch de sintetização.');
  } else {
    console.warn('[AVISO] Padrão de manipulador de teclado não encontrado.');
  }

  if (modified) {
    fs.writeFileSync(filePath, code, 'utf8');
    console.log(`[SUCESSO] ${filePath} pós-processado com sucesso.`);
  } else {
    console.log(`[INFO] Nenhuma modificação necessária para ${filePath}.`);
  }
}

const targetFile = process.argv[2] || path.join(__dirname, '..', 'build_love12', 'cmake_out', 'love', 'love.js');
postProcess(path.resolve(targetFile));

