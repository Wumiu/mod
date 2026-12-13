/* Pure path-rewriting rules for Blood Root save sandboxing.
 * Matches only data\save[1-4]?.(sav|ini) so config/system/game assets stay
 * native, and stays strictly idempotent against A->W / kernel forwarding. */
(function(root){
  'use strict';
  const SAVE_FILE_RE=/^(?:save[1-4]?\.(?:sav|ini))$/i;
  const DATA_SAVE_RE=/(?:^|\\)data\\(save[1-4]?\.(?:sav|ini))$/i;

  function normalizeWindowsPath(raw){
    if(typeof raw!=='string'||!raw||raw.indexOf('\0')>=0)return null;
    let s=raw.trim();
    if(!s)return null;
    let longPrefix='';
    if(s.startsWith('\\\\?\\')||s.startsWith('\\\\.\\')){
      longPrefix=s.slice(0,4);
      s=s.slice(4);
    }else if(s.startsWith('//?/')||s.startsWith('//./')){
      longPrefix='\\\\'+s.slice(2,3)+'\\';
      s=s.slice(4);
    }
    s=s.replace(/\//g,'\\');
    const unc=!longPrefix&&s.startsWith('\\\\');
    if(unc)s=s.slice(2);
    s=s.replace(/\\{2,}/g,'\\');
    // Collapse redundant "\.\" segments without touching ".." traversal.
    const parts=s.split('\\');
    const collapsed=[];
    for(let i=0;i<parts.length;i++){
      const part=parts[i];
      if(i>0&&part==='.')continue;
      collapsed.push(part);
    }
    while(collapsed.length>1&&collapsed[0]==='.'&&collapsed[1]!=='')collapsed.shift();
    s=collapsed.join('\\');
    if(unc)s='\\\\'+s;
    if(s.length>1&&s.endsWith('\\')&&!(s.length===3&&s[1]===':'))s=s.slice(0,-1);
    return {longPrefix,path:s,full:longPrefix+s};
  }

  function isInsideDir(pathNoPrefix,dirNoPrefix){
    if(!pathNoPrefix||!dirNoPrefix)return false;
    const a=pathNoPrefix.toLowerCase();
    let b=dirNoPrefix.toLowerCase();
    while(b.endsWith('\\')&&!(b.length===3&&b[1]===':'))b=b.slice(0,-1);
    return a===b||a.startsWith(b+'\\');
  }

  function extractSaveFilename(rawPath){
    const norm=normalizeWindowsPath(rawPath);
    if(!norm)return null;
    const m=DATA_SAVE_RE.exec(norm.path);
    if(!m)return null;
    const filename=m[1];
    return SAVE_FILE_RE.test(filename)?filename:null;
  }

  function rewritePath(rawPath,sandboxDir){
    if(typeof sandboxDir!=='string'||!sandboxDir)throw new Error('sandboxDir is required');
    const rawNorm=normalizeWindowsPath(rawPath);
    const boxNorm=normalizeWindowsPath(sandboxDir);
    if(!rawNorm||!boxNorm)return null;
    if(isInsideDir(rawNorm.path,boxNorm.path))return null;
    const filename=extractSaveFilename(rawPath);
    if(!filename)return null;
    const prefix=boxNorm.longPrefix||rawNorm.longPrefix||'';
    const base=boxNorm.path.endsWith('\\')?boxNorm.path.slice(0,-1):boxNorm.path;
    return prefix+base+'\\'+filename;
  }

  function rewriteAnsiPath(rawPath,sandboxDir,relativeSandboxDir,maxBytes){
    const abs=rewritePath(rawPath,sandboxDir);
    if(abs===null)return null;
    if(Number.isInteger(maxBytes)&&maxBytes>0&&typeof relativeSandboxDir==='string'&&relativeSandboxDir){
      // Conservative UTF-8 / DBCS byte count check: non-ASCII characters take 2 bytes in ACP.
      let estBytes=0;
      for(let i=0;i<abs.length;i++)estBytes+=abs.charCodeAt(i)>0x7f?2:1;
      if(estBytes>maxBytes){
        const rel=rewritePath(rawPath,relativeSandboxDir);
        if(rel!==null)return rel;
      }
    }
    return abs;
  }

  const api={SAVE_FILE_RE,normalizeWindowsPath,isInsideDir,extractSaveFilename,rewritePath,rewriteAnsiPath};
  root.SaveRedirectCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
