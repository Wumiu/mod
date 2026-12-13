/* Early-launch Win32 file/INI save redirector for Blood root.exe.
 * Requires CONFIG = { sandbox_dir, relative_sandbox_dir, role, coop_slot }
 * and SaveRedirectCore loaded before this file. Runs in an independent Frida
 * spawn session so map travel attach/detach never interrupts file sandboxing. */
(function(root){
  'use strict';
  if(typeof CONFIG!=='object'||!CONFIG||!CONFIG.sandbox_dir)throw new Error('save redirect CONFIG.sandbox_dir required');
  const Core=root.SaveRedirectCore;
  if(!Core)throw new Error('SaveRedirectCore must be loaded before native_save_redirect.js');

  const stats={redirects:0,hooked:0,recent:[]};
  const hooks=[];
  const seenAddrs=new Set();

  function findExport(modName,fnName){
    const mod=Process.findModuleByName(modName);
    return mod?mod.findExportByName(fnName):null;
  }

  let MultiByteToWideChar=null;
  let WideCharToMultiByte=null;
  function ensureCodePageFns(){
    if(!MultiByteToWideChar){
      const addr=findExport('kernel32.dll','MultiByteToWideChar')||findExport('kernelbase.dll','MultiByteToWideChar');
      if(addr)MultiByteToWideChar=new NativeFunction(addr,'int',['uint','uint32','pointer','int','pointer','int'],{abi:'stdcall',traps:'none'});
    }
    if(!WideCharToMultiByte){
      const addr=findExport('kernel32.dll','WideCharToMultiByte')||findExport('kernelbase.dll','WideCharToMultiByte');
      if(addr)WideCharToMultiByte=new NativeFunction(addr,'int',['uint','uint32','pointer','int','pointer','int','pointer','pointer'],{abi:'stdcall',traps:'none'});
    }
  }

  function readAcpString(p){
    if(p.isNull())return null;
    try{
      let len=0,ascii=true;
      for(;len<4096;len++){
        const b=p.add(len).readU8();
        if(b===0)break;
        if(b>=0x80)ascii=false;
      }
      if(len===0)return '';
      if(len>=4096)return null;
      if(ascii)return p.readUtf8String(len);
      ensureCodePageFns();
      if(!MultiByteToWideChar)return p.readAnsiString(len);
      const needed=MultiByteToWideChar(0,0,p,-1,NULL,0);
      if(needed<=0)return null;
      const wide=Memory.alloc(needed*2);
      if(MultiByteToWideChar(0,0,p,-1,wide,needed)<=0)return null;
      return wide.readUtf16String();
    }catch(error){
      return null;
    }
  }

  function allocAcpString(str){
    if(/^[\x00-\x7f]*$/.test(str)){
      return {ptr:Memory.allocUtf8String(str),byteLength:str.length,lossy:false};
    }
    ensureCodePageFns();
    if(!WideCharToMultiByte){
      return {ptr:Memory.allocAnsiString(str),byteLength:str.length*2,lossy:false};
    }
    const wide=Memory.allocUtf16String(str);
    const usedDefault=Memory.alloc(4);
    usedDefault.writeU32(0);
    const needed=WideCharToMultiByte(0,0,wide,-1,NULL,0,NULL,usedDefault);
    if(needed<=0)return {ptr:Memory.allocAnsiString(str),byteLength:str.length*2,lossy:true};
    const out=Memory.alloc(needed);
    usedDefault.writeU32(0);
    WideCharToMultiByte(0,0,wide,-1,out,needed,NULL,usedDefault);
    return {ptr:out,byteLength:needed-1,lossy:usedDefault.readU32()!==0};
  }

  function recordRedirect(fnName,fromPath,toPath){
    stats.redirects++;
    const dot=toPath.lastIndexOf('\\');
    const name=dot>=0?toPath.slice(dot+1):toPath;
    stats.recent.push({fn:fnName,file:name,from:fromPath});
    if(stats.recent.length>32)stats.recent.shift();
  }

  function hookApi(fnName,wide,argIndices,maxBytes){
    for(const modName of ['kernelbase.dll','kernel32.dll']){
      const addr=findExport(modName,fnName);
      if(!addr)continue;
      const key=addr.toString();
      if(seenAddrs.has(key))continue;
      seenAddrs.add(key);
      try{
        const h=Interceptor.attach(addr,{
          onEnter(args){
            this._bufs=[];
            for(let k=0;k<argIndices.length;k++){
              const idx=argIndices[k];
              const arg=args[idx];
              if(!arg||arg.isNull())continue;
              let raw=null;
              try{raw=wide?arg.readUtf16String():readAcpString(arg);}catch(error){raw=null;}
              if(!raw)continue;
              let rewritten=wide
                ?Core.rewritePath(raw,CONFIG.sandbox_dir)
                :Core.rewriteAnsiPath(raw,CONFIG.sandbox_dir,CONFIG.relative_sandbox_dir||'',maxBytes||0);
              if(!rewritten)continue;
              let buf=null;
              if(wide){
                buf=Memory.allocUtf16String(rewritten);
              }else{
                let encoded=allocAcpString(rewritten);
                if(encoded.lossy){
                  for(const fallbackDir of [CONFIG.relative_sandbox_dir||'',CONFIG.short_sandbox_dir||'']){
                    if(!fallbackDir||!/^[\x00-\x7f]*$/.test(fallbackDir))continue;
                    const alt=Core.rewritePath(raw,fallbackDir);
                    if(alt){rewritten=alt;encoded=allocAcpString(alt);break;}
                  }
                }
                buf=encoded.ptr;
              }
              this._bufs.push(buf);
              args[idx]=buf;
              recordRedirect(fnName,raw,rewritten);
            }
          }
        });
        hooks.push(h);
        stats.hooked=hooks.length;
      }catch(error){}
    }
  }

  function installAllHooks(){
    ensureCodePageFns();
    hookApi('CreateFileW',true,[0],0);
    hookApi('CreateFileA',false,[0],0);
    hookApi('OpenFile',false,[0],126);
    hookApi('GetFileAttributesW',true,[0],0);
    hookApi('GetFileAttributesA',false,[0],0);
    hookApi('GetFileAttributesExW',true,[0],0);
    hookApi('GetFileAttributesExA',false,[0],0);
    hookApi('SetFileAttributesW',true,[0],0);
    hookApi('SetFileAttributesA',false,[0],0);
    hookApi('DeleteFileW',true,[0],0);
    hookApi('DeleteFileA',false,[0],0);
    hookApi('CopyFileW',true,[0,1],0);
    hookApi('CopyFileA',false,[0,1],0);
    hookApi('MoveFileW',true,[0,1],0);
    hookApi('MoveFileA',false,[0,1],0);
    hookApi('MoveFileExW',true,[0,1],0);
    hookApi('MoveFileExA',false,[0,1],0);
    hookApi('FindFirstFileW',true,[0],0);
    hookApi('FindFirstFileA',false,[0],0);
    hookApi('FindFirstFileExW',true,[0],0);
    hookApi('FindFirstFileExA',false,[0],0);
    hookApi('GetPrivateProfileStringW',true,[5],0);
    hookApi('GetPrivateProfileStringA',false,[5],0);
    hookApi('WritePrivateProfileStringW',true,[3],0);
    hookApi('WritePrivateProfileStringA',false,[3],0);
    hookApi('GetPrivateProfileIntW',true,[3],0);
    hookApi('GetPrivateProfileIntA',false,[3],0);
  }

  installAllHooks();
  if(!Process.findModuleByName('kernelbase.dll')||!Process.findModuleByName('kernel32.dll')){
    const ldrAddr=findExport('ntdll.dll','LdrLoadDll');
    if(ldrAddr){
      let ldrHook=null;
      ldrHook=Interceptor.attach(ldrAddr,{
        onLeave(){
          const hasKb=!!Process.findModuleByName('kernelbase.dll');
          const hasK32=!!Process.findModuleByName('kernel32.dll');
          if(hasKb||hasK32){
            installAllHooks();
            if(hasKb&&hasK32&&ldrHook){
              const h=ldrHook;ldrHook=null;
              try{h.detach();}catch(error){}
            }
          }
        }
      });
      hooks.push(ldrHook);
      stats.hooked=hooks.length;
    }
  }

  if(typeof rpc!=='undefined'&&rpc){
    rpc.exports={
      stats(){
        return {
          redirects:stats.redirects,
          hooked:stats.hooked,
          recent:stats.recent.slice(),
          sandbox_dir:CONFIG.sandbox_dir,
          role:CONFIG.role,
          coop_slot:CONFIG.coop_slot
        };
      }
    };
  }
  if(typeof send==='function'){
    send({
      kind:'save_redirect_ready',
      role:CONFIG.role,
      coop_slot:CONFIG.coop_slot,
      sandbox_dir:CONFIG.sandbox_dir,
      hooked:stats.hooked
    });
  }
})(globalThis);
