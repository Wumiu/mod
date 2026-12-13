const {test}=require('node:test'),assert=require('node:assert/strict');
const Core=require('../tools/save_redirect_core.js');

const SANDBOX='D:\\game2\\blood root\\mod\\_mod_state\\saves\\slot-1\\host';
const REL_SANDBOX='_mod_state\\saves\\slot-1\\host';

test('redirects relative and absolute save*.sav / save*.ini paths across slashes and casing',()=>{
 const cases=[
  ['data\\save.sav',SANDBOX+'\\save.sav'],
  ['data/save2.sav',SANDBOX+'\\save2.sav'],
  ['.\\data\\save3.sav',SANDBOX+'\\save3.sav'],
  ['.\\data\\.\\save4.sav',SANDBOX+'\\save4.sav'],
  ['DATA\\SAVE.INI',SANDBOX+'\\SAVE.INI'],
  ['data/save4.ini',SANDBOX+'\\save4.ini'],
  ['D:\\game2\\blood root\\mod\\data\\save.sav',SANDBOX+'\\save.sav'],
  ['\\\\?\\D:\\游戏\\blood root\\mod\\data\\save2.sav','\\\\?\\'+SANDBOX+'\\save2.sav'],
 ];
 for(const [input,expected] of cases){
  assert.equal(Core.rewritePath(input,SANDBOX),expected,'failed for '+input);
 }
});

test('never redirects config.ini, system.ini, text.ini, assets or unrecognized files',()=>{
 const untouched=[
  '',null,undefined,'data\\config.ini','data\\system.ini','data/text.ini',
  'D:\\game2\\blood root\\mod\\data\\config.ini','D:\\game2\\blood root\\mod\\data\\system.ini',
  'Blood root.dat','Modules\\cypher.mfx','data\\save5.sav','data\\save.sav.bak',
  'data\\sub\\save.sav','data\\save0.sav','other\\save.sav','data\\save.sav\0extra',
 ];
 for(const input of untouched){
  assert.equal(Core.rewritePath(input,SANDBOX),null,'unexpected rewrite for '+String(input));
 }
});

test('rewritePath is strictly idempotent against already-sandboxed paths',()=>{
 const already=[
  SANDBOX+'\\save.sav',
  SANDBOX.replace(/\\/g,'/')+'/save2.sav',
  SANDBOX.toUpperCase()+'\\SAVE3.SAV',
  '\\\\?\\'+SANDBOX+'\\save.ini',
  'C:\\project\\data\\sandbox\\host\\save.sav',
 ];
 for(const input of already.slice(0,4)){
  assert.equal(Core.rewritePath(input,SANDBOX),null,'double-rewrote '+input);
 }
 // Even if sandbox itself sits under a parent folder named data, it is never rewritten again.
 assert.equal(Core.rewritePath(already[4],'C:\\project\\data\\sandbox\\host'),null);
});

test('rewriteAnsiPath falls back to relativeSandboxDir only when absolute path exceeds maxBytes',()=>{
 const longBox='D:\\very\\deep\\目录\\'+'nested\\'.repeat(12)+'folder\\structure\\blood root\\mod\\_mod_state\\saves\\slot-1\\host';
 assert.equal(
  Core.rewriteAnsiPath('data\\save.sav',longBox,REL_SANDBOX,126),
  REL_SANDBOX+'\\save.sav'
 );
 // Double check: DBCS estimation counts non-ASCII chars as 2 bytes.
 const cjkNearLimit='D:\\'+'中'.repeat(58)+'\\slot-1\\host';
 assert.equal(
  Core.rewriteAnsiPath('data\\save.sav',cjkNearLimit,REL_SANDBOX,126),
  REL_SANDBOX+'\\save.sav'
 );
 // When well inside limit, keep the absolute sandbox path.
 assert.equal(
  Core.rewriteAnsiPath('data\\save.sav',SANDBOX,REL_SANDBOX,126),
  SANDBOX+'\\save.sav'
 );
});
