// Exercise the local dashboard in an isolated Chrome profile via DevTools.
import assert from "node:assert/strict";
import {mkdir, readFile, rm, writeFile} from "node:fs/promises";
import {spawn} from "node:child_process";
import {resolve} from "node:path";
import {setTimeout as pause} from "node:timers/promises";
import {randomUUID} from "node:crypto";

const base = process.argv[2] ?? "http://127.0.0.1:8765";
const chromePath = process.env.ARKUS_CHROME ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const profile = resolve(".runtime", "chrome-" + randomUUID());
await mkdir(profile, {recursive:true});
const chrome = spawn(chromePath, ["--headless=new","--disable-background-networking","--disable-component-update",
  "--no-default-browser-check","--disable-default-apps","--no-first-run","--disable-extensions",
  "--disable-features=MediaRouter","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],
  {stdio:"ignore",windowsHide:true});
let socket;
try {
  let port;
  for (let i=0;i<80 && !port;i++) {
    try { port=(await readFile(resolve(profile,"DevToolsActivePort"),"utf8")).split("\n")[0].trim(); }
    catch { await pause(125); }
  }
  assert(port, "Chrome did not open its debugging port.");
  const listing = await fetch("http://127.0.0.1:"+port+"/json/list").then(res=>res.json());
  const tab = listing.find(({type})=>type==="page");
  socket = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((done, fail) => {
    socket.addEventListener("open",done,{once:true});
    socket.addEventListener("error",fail,{once:true});
  });
  const waiting = new Map();
  const exceptions = [];
  let next = 0;
  socket.addEventListener("message",({data})=>{
    const message=JSON.parse(data);
    if (message.method==="Runtime.exceptionThrown") exceptions.push(message.params.exceptionDetails.text);
    if (!message.id) return;
    const handler=waiting.get(message.id);
    waiting.delete(message.id);
    if (message.error) handler.reject(Error(message.error.message));
    else handler.resolve(message.result);
  });
  const cdp = (method,params={}) => new Promise((resolve,reject)=>{
    const id=++next;
    waiting.set(id,{resolve,reject});
    socket.send(JSON.stringify({id,method,params}));
  });
  const js = async (expression) => {
    const data = await cdp("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if (data.exceptionDetails) throw Error(data.exceptionDetails.exception?.description ?? data.exceptionDetails.text);
    return data.result.value;
  };
  const until = async (expression, tries=120) => {
    for (let i=0;i<tries;i++) {
      if (await js(expression)) return;
      await pause(150);
    }
    throw Error("Timed out: "+expression);
  };
  const viewport = (width,height,mobile=false)=>cdp("Emulation.setDeviceMetricsOverride",
    {width,height,deviceScaleFactor:1,mobile});
  const shot = async (name) => {
    const png = await cdp("Page.captureScreenshot",{format:"png",fromSurface:true});
    await writeFile(resolve("screenshots",name+".png"),Buffer.from(png.data,"base64"));
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await viewport(1440,1080);
  await cdp("Page.navigate",{url:base});
  await until("document.querySelectorAll('.template-card').length===6 && [...document.querySelectorAll('.thumb img')].every(image=>image.complete&&image.naturalWidth>0)");
  assert(await js("document.querySelector('h1').textContent.includes('Membuat Segalanya')"));
  await pause(550);
  await shot("dashboard");
  await js("document.querySelector('.template-card').click()");
  await until("!document.querySelector('#editor').hidden");
  await js("document.querySelector('#validate').click()");
  await until("document.querySelector('#editor-status').textContent.startsWith('Valid')");
  await shot("dashboard-editor");
  await js("document.querySelector('#preview-render').click()");
  await until("!document.querySelector('#queue').hidden && !document.querySelector('#video').hidden");
  await until("(async()=>{const [job]=await fetch('/api/jobs').then(r=>r.json());return job.status==='completed'&&document.querySelector('video').getAttribute('src')?.includes(job.id)})()");
  await until("document.querySelector('video').readyState >= 1");
  assert(await js("document.querySelector('video').videoWidth > 0"));
  await js("(async()=>{const v=document.querySelector('video');v.muted=true;await v.play();return true})()");
  await until("document.querySelector('video').currentTime > .25");
  await js("document.querySelector('video').pause()");
  assert(await js("document.querySelector('#download-mp4').getAttribute('href').endsWith('?download=1')"));
  await shot("dashboard-preview");
  const dom = await cdp("DOM.getDocument");
  const fileInput = await cdp("DOM.querySelector",{nodeId:dom.root.nodeId,selector:"#file"});
  await cdp("DOM.setFileInputFiles",{nodeId:fileInput.nodeId,files:[resolve("projects-example/native-title.json")]});
  await until("!document.querySelector('#editor').hidden && JSON.parse(document.querySelector('#json-editor').value).project==='ARKUS Native Title'");
  await js("document.querySelector('#scene-name').value='Edited scene'; document.querySelector('#apply-scene').click()");
  await until("JSON.parse(document.querySelector('#json-editor').value).scenes[0].name==='Edited scene'");
  await js("document.querySelector('#editor-script').click()");
  await until("document.querySelector('#script-dialog').open");
  const scriptInput = await cdp("DOM.querySelector",{nodeId:dom.root.nodeId,selector:"#script-file"});
  await cdp("DOM.setFileInputFiles",{nodeId:scriptInput.nodeId,files:[resolve("projects-example/naskah-layang-layang.md")]});
  await js("document.querySelector('#script-layout').value='portrait'; document.querySelector('#script-voice').value='none'");
  await shot("dashboard-import-script");
  await js("document.querySelector('#script-form').requestSubmit()");
  const kiteTitle = "Bagaimana Layang-Layang Bisa Terbang?";
  await until("!document.querySelector('#script-dialog').open && JSON.parse(document.querySelector('#json-editor').value).project==="+JSON.stringify(kiteTitle));
  assert(await js("JSON.parse(document.querySelector('#json-editor').value).scenes.filter(s=>s.layers.some(l=>l.type==='image')).length === 4"));
  await js("document.querySelector('#pick-assets').click()");
  await until("document.querySelector('#asset-dialog').open && document.querySelector('#picker-assets [data-src^=\"art/kite/\"] img')?.complete");
  assert(await js("document.querySelector('#picker-relevance').textContent.includes('relevan')"));
  await shot("dashboard-media-picker");
  const mediaInput = await cdp("DOM.querySelector",{nodeId:dom.root.nodeId,selector:"#asset-upload-file"});
  await cdp("DOM.setFileInputFiles",{nodeId:mediaInput.nodeId,files:[resolve("assets/art/kite/lift.png")]});
  await until("document.querySelector('#asset-dialog-status').textContent.includes('aset ditambahkan')");
  const upload = await js("document.querySelector('#picker-assets .asset-card').dataset.src");
  assert(upload.startsWith("library/"));
  await js("document.querySelector('#picker-assets .asset-card button').click()");
  await until("!document.querySelector('#asset-dialog').open && JSON.parse(document.querySelector('#json-editor').value).scenes[0].layers.some(l=>l.src==="+JSON.stringify(upload)+")");
  await js("document.querySelector('#preview-render').click()");
  await until("(async()=>{const [job]=await fetch('/api/jobs').then(r=>r.json());return job.name==="+JSON.stringify(kiteTitle)+"&&job.status==='completed'&&document.querySelector('video').getAttribute('src')?.includes(job.id)})()",240);
  await until("document.querySelector('video').videoHeight > document.querySelector('video').videoWidth");
  await js("document.querySelector('a[href=\"#hardware\"]').click()");
  await until("document.querySelectorAll('#benchmark-rows tr').length===10");
  await until("document.querySelectorAll('#native-benchmark-rows tr').length===10");
  await shot("dashboard-benchmark");
  await js("document.querySelector('.native-benchmark').scrollIntoView()");
  await shot("dashboard-native-benchmark");
  await viewport(425,910);
  await js("document.querySelector('a[href=\"#dashboard\"]').click()");
  await until("!document.querySelector('#dashboard').hidden");
  assert(await js("document.documentElement.scrollWidth <= innerWidth"));
  await shot("dashboard-mobile");
  assert.deepEqual(exceptions,[]);
  console.log("PASS · Chrome dashboard, script and JSON import, asset suggestions, upload, asset selection, portrait preview and playback");
} finally {
  socket?.close();
  chrome.kill();
  await rm(profile, {recursive:true, force:true}).catch(() => {});
}
