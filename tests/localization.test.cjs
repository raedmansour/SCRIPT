const fs=require('node:fs'),assert=require('node:assert/strict'),ts=require('typescript');
require.extensions['.tsx']=(mod,filename)=>mod._compile(ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText,filename);
const ar=require('../src/locales/ar.json'),en=require('../src/locales/en.json');
const {translate,translateDisplay}=require('../src/i18n/index.tsx');
assert.deepEqual(Object.keys(ar).sort(),Object.keys(en).sort());
for(const k of Object.keys(en)) {assert(ar[k].trim());assert.deepEqual([...ar[k].matchAll(/\{(\w+)\}/g)].map(x=>x[1]).sort(),[...en[k].matchAll(/\{(\w+)\}/g)].map(x=>x[1]).sort(),k);}
assert.equal(translate('ar','Dashboard'),'الرئيسية');assert.equal(translate('en','Dashboard'),'Dashboard');
assert.equal(translate('ar','Season {number}',{number:2}),'الموسم 2');
assert.equal(translateDisplay('ar','Simulated export: Silo.S02E08.ar.NOIR.srt'),'تصدير تجريبي: Silo.S02E08.ar.NOIR.srt');
assert.equal(translateDisplay('ar','Demo scan complete · 12 titles checked'),'اكتمل الفحص التجريبي · عدد الأعمال: 12');
assert.equal(translate('ar','Silo.S02E08.ar.NOIR.srt'),'Silo.S02E08.ar.NOIR.srt');
assert.equal(translate('ar','toString'),'toString');
for(const language of ['en','ar']) {
  assert.notEqual(translate(language,'inference_disabled'),'inference_disabled');
  assert.notEqual(translate(language,'client_action_failed'),translate(language,'request_failed'));
  assert.notEqual(translate(language,'client_action_failed'),translate(language,'inference_disabled'));
  for(const code of ['blocked-prerequisites','source_changed','source_changed_requires_cancel','source_superseded','source_file_inaccessible','incompatible_subtitles','selection-invalid'])assert.notEqual(translate(language,code),code);
}
console.log(`PASS ${Object.keys(en).length} matching locale keys, placeholder parity, interpolation, legacy messages and filename preservation`);
