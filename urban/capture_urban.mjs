import {spawn} from 'node:child_process';
import {mkdir, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {setTimeout as pause} from 'node:timers/promises';

const [exe, url, output, debugPort, readyFile] = process.argv.slice(2);
const folder = resolve(output);
await mkdir(folder,{recursive:true});
const browser = spawn(exe,['--headless=new','--disable-background-timer-throttling',
  '--no-first-run','--no-default-browser-check','--disable-extensions',
  '--remote-debugging-address=127.0.0.1',`--remote-debugging-port=${debugPort}`,
  `--user-data-dir=${resolve(folder,'browser-profile')}`,'about:blank'],{windowsHide:true,stdio:'ignore'});
let socket;
const frames=[];
async function waitJson(address, attempts=90){
  for(let i=0;i<attempts;i++){
    try {const r=await fetch(address,{signal:AbortSignal.timeout(1500)});if(r.ok)return await r.json();}catch{}
    await pause(250);
  }
  throw Error('Local service unavailable: '+address);
}
try {
  const tabs = await waitJson(`http://127.0.0.1:${debugPort}/json/list`);
  const page = tabs.find(tab=>tab.type==='page');
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
  let serial=0;
  const waiting=new Map();
  socket.onmessage=({data})=>{
    const message=JSON.parse(data);
    const request=waiting.get(message.id);
    if(!request)return;
    waiting.delete(message.id);
    message.error?request.reject(Error(message.error.message)):request.resolve(message.result);
  };
  const call=(method,params={})=>new Promise((resolve,reject)=>{
    const id=++serial;
    waiting.set(id,{resolve,reject});
    socket.send(JSON.stringify({id,method,params}));
  });
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
  await waitJson(url+'/state');
  await call('Page.navigate',{url});
  for(let i=0;i<40;i++){
    const loaded=await call('Runtime.evaluate',{expression:"!!document.querySelector('#assist')",returnByValue:true});
    if(loaded.result.value)break;
    if(i===39)throw Error('Dashboard did not load');
    await pause(250);
  }
  await call('Runtime.evaluate',{expression:`
    document.querySelector('#radio').before(document.querySelector('#assist'));
    const style=document.createElement('style');
    style.textContent='main{padding:12px 34px}h1{font-size:30px}.stats{margin:10px 0}.metric{padding:8px 19px}.media{aspect-ratio:16/7.5}.bar,.legend{padding:9px 16px}.commands,.radio{margin-top:8px;padding:8px 16px}.commands p,#assist p,#assist ol{margin:3px 0}#task{font-size:13px}#assist-timeline{font-size:12px}#radio{display:none}.option{padding:7px}.decisions{margin-top:5px}';
    document.head.append(style);
    const chapter=document.createElement('div');
    chapter.id='video-chapter';
    chapter.style='position:fixed;right:220px;top:24px;background:#18384a;color:#b2f2e4;padding:9px 14px;border-radius:6px';
    document.body.append(chapter);
  `});
  let completed=0;
  let started=false;
  const epoch=performance.now();
  for(let i=0;i<2500;i++){
    const latest=await waitJson(url+'/state',8);
    if(latest.status==='error')throw Error(latest.notice);
    const title=latest.status==='complete'?'03 · 全部降落':latest.status==='landing'?'03 · 全覆盖与降落':latest.assistance?'02 · 自主交接与跨区支援':latest.wait_decision?'02 · 候选不可行，保持待命':'01 · 起飞前规划与分区搜索';
    await call('Runtime.evaluate',{expression:`document.querySelector('#video-chapter').textContent=${JSON.stringify(title)}`});
    if(!started && readyFile){
      const camera=await call('Runtime.evaluate',{expression:"!document.querySelector('#camera').hidden && document.querySelector('#camera').naturalWidth>0",returnByValue:true});
      if(!camera.result.value){await pause(200);continue;}
    }
    const shot=await call('Page.captureScreenshot',{format:'jpeg',quality:84});
    const name=String(i).padStart(4,'0')+'.jpg';
    await writeFile(resolve(folder,name),Buffer.from(shot.data,'base64'));
    frames.push({name,status:latest.status,seconds:latest.seconds,wall:(performance.now()-epoch)/1000,
      handoff:latest.assistance?.seconds??null,done:latest.assistance?.completed??null,
      wait:latest.wait_decision?.seconds??null});
    if(!started && readyFile)await writeFile(resolve(readyFile),'preflight captured');
    started=true;
    if(latest.status==='complete' && ++completed>=12)break;
    await pause(readyFile?300:600);
  }
  if(!completed)throw Error('No completed mission recorded');
} finally {
  await writeFile(resolve(folder,'frames.json'),JSON.stringify(frames));
  socket?.close();
  browser.kill();
}
