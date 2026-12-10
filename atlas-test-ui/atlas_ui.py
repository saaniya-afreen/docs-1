#!/usr/bin/env python3
"""Atlas test UI. Run:  python3 atlas_ui.py   then open http://localhost:8765
It serves one page and forwards /v1/* calls to https://atlas.oneinbox.ai (the LLM endpoint
does not allow direct browser calls, so the page talks to this local forwarder instead).
Your key is typed in the page and only sent to Atlas. Nothing is stored or logged."""
import os, sys, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

UPSTREAM = "https://atlas.oneinbox.ai"
PORT = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8765))
HOST = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
MAX_BODY = 30 * 1024 * 1024
SKIP = {"transfer-encoding", "connection", "content-encoding", "content-length", "server", "date", "alt-svc", "via"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _proxy(self):
        if not (self.path.startswith("/v1/") or self.path == "/healthz"):
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            self.send_response(413); self.send_header("Content-Length", "0"); self.end_headers(); return
        body = self.rfile.read(n) if n else None
        h = {"User-Agent": "atlas-test-ui"}
        for k in ("Authorization", "Content-Type"):
            if self.headers.get(k):
                h[k] = self.headers[k]
        req = urllib.request.Request(UPSTREAM + self.path, data=body, headers=h, method=self.command)
        try:
            r = urllib.request.urlopen(req, timeout=120)
        except urllib.error.HTTPError as e:
            r = e
        except Exception as e:
            msg = ('{"error":{"code":"proxy_error","message":"%s"}}' % str(e).replace('"', "'")).encode()
            self.send_response(502); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(msg))); self.end_headers(); self.wfile.write(msg); return
        data = r.read()
        self.send_response(r.status if hasattr(r, "status") else r.code)
        for k, v in r.headers.items():
            if k.lower() not in SKIP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            b = PAGE.encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        else:
            self._proxy()

    def do_POST(self):
        self._proxy()


PAGE = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Atlas test UI</title>
<style>
:root{--bg:#f6f5f2;--panel:#fff;--fg:#1c1b19;--mut:#6b6a66;--line:#dcdad3;--acc:#2f5d50;--bad:#b3261e;--ok:#1f7a45}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
header{background:var(--acc);color:#fff;padding:12px 20px;display:flex;flex-wrap:wrap;gap:12px;align-items:center}
header h1{font-size:18px;margin:0 12px 0 0}header input{padding:6px 8px;border-radius:6px;border:0;min-width:300px}
header button{background:#fff;color:var(--acc);border:0;border-radius:6px;padding:6px 12px;cursor:pointer}
#keystat{font-size:13px}
nav{display:flex;gap:4px;padding:12px 20px 0;flex-wrap:wrap}nav button{border:1px solid var(--line);background:#eceae4;padding:8px 14px;border-radius:8px 8px 0 0;cursor:pointer;font:inherit}
nav button.on{background:var(--panel);border-bottom-color:var(--panel);font-weight:600}
main{padding:0 20px 24px}section{display:none;background:var(--panel);border:1px solid var(--line);padding:18px;border-radius:0 8px 8px 8px}section.on{display:block}
label{display:block;font-size:13px;color:var(--mut);margin:10px 0 3px}input,select,textarea{font:inherit;padding:7px 8px;border:1px solid var(--line);border-radius:6px;width:100%;background:#fff}
textarea{min-height:70px}.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}
button.go{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:9px 16px;cursor:pointer;font:inherit;margin:12px 8px 0 0}
button.go.rec{background:var(--bad)}button.sec{background:#fff;color:var(--acc);border:1px solid var(--acc)}
.step{border-left:4px solid var(--acc);background:#faf9f6;padding:8px 12px;margin:10px 0;border-radius:0 6px 6px 0}
.step.err{border-color:var(--bad)}.step h4{margin:0 0 4px;font-size:14px}.step .t{color:var(--mut);font-weight:400;font-size:12px}
pre{background:#f1efe9;padding:8px 10px;border-radius:6px;overflow:auto;max-height:260px;margin:4px 0;font-size:12.5px;white-space:pre-wrap;word-break:break-word}
.you{background:#e8f0ec}.hint{color:var(--mut);font-size:13px}audio{width:100%;margin-top:6px}
#log{max-height:200px}details{margin-top:16px}
</style></head><body>
<header><h1>Atlas test UI</h1><input id="key" type="password" placeholder="Paste your atlas_test_… key" autocomplete="off"><button onclick="checkKey()">Check key</button><span id="keystat"></span></header>
<nav id="tabs"></nav>
<main>
<section id="p-agent"><b>Talk to the voice agent</b> <span class="hint">Speak or type; it listens, thinks (with tools), and talks back.</span>
<div class="row"><div><label>Language you speak</label><select id="a-lang"><option value="en">English</option><option value="ja">Japanese</option><option value="auto">Japanese + English</option></select></div>
<div><label>Model</label><select id="a-model"><option>atlas-llm-junior</option><option>atlas-llm-senior</option></select></div>
<div><label>Agent voice</label><select id="a-voice" class="voices"></select></div>
<div><label>Listen vocabulary (comma separated, optional)</label><input id="a-kw" value="A-1042, B-2001"></div></div>
<label>System prompt (the agent's instructions)</label><textarea id="a-sys">You are a phone agent for an online store. Use the tools when needed. Reply in one or two short, polite sentences in English. Plain text only: no Markdown, no lists, no emoji. If the caller has not given an order number, ask for it. If the caller asks for a person, you must call transfer_to_human.</textarea>
<p class="hint">Mock orders: A-1042 is in transit, arriving tomorrow. B-2001 was delivered yesterday. Anything else is not found.</p>
<button class="go" id="a-rec" onclick="agentRec()">Start recording</button>
<input id="a-text" placeholder="…or type what the caller says, then press Enter" style="margin-top:12px" onkeydown="if(event.key==='Enter')agentText()">
<button class="go sec" onclick="resetAgent()">New call</button>
<div id="a-out"></div></section>

<section id="p-speak"><b>Speak: text to speech</b>
<label>Text</label><textarea id="s-text">Thank you for calling. How can I help you today?</textarea>
<div class="row"><div><label>Voice</label><select id="s-voice" class="voices"></select></div><div><label>Format</label><select id="s-fmt"><option>mp3</option><option>wav</option><option>opus</option></select></div><div><label>Speed (0.25–4)</label><input id="s-speed" value="1"></div></div>
<button class="go" onclick="doSpeak()">Speak</button><div id="s-out"></div></section>

<section id="p-listen"><b>Listen: speech to text</b>
<div class="row"><div><label>Language</label><select id="l-lang"><option value="en">English</option><option value="ja">Japanese</option><option value="auto">Japanese + English</option></select></div>
<div><label>Response format</label><select id="l-fmt"><option>json</option><option>text</option><option>verbose_json</option></select></div>
<div><label>Vocabulary (comma separated)</label><input id="l-kw"></div></div>
<button class="go" id="l-rec" onclick="listenRec()">Start recording</button>
<label>…or upload a file (wav, mp3, ogg)</label><input type="file" id="l-file" accept="audio/*" onchange="listenFile()">
<div id="l-out"></div></section>

<section id="p-chat"><b>Chat: the LLM on its own</b>
<div class="row"><div><label>Model</label><select id="c-model"><option>atlas-llm-junior</option><option>atlas-llm-senior</option></select></div><div><label>Tools</label><select id="c-tools"><option value="0">none</option><option value="1">lookup_order + transfer_to_human</option></select></div></div>
<label>System message</label><textarea id="c-sys">You are a phone agent for an online store. Reply in one or two short sentences. Plain text only.</textarea>
<label>User message</label><textarea id="c-user">When will my order arrive?</textarea>
<button class="go" onclick="doChat()">Send</button><div id="c-out"></div></section>

<details open><summary>Latency this session</summary><div id="lat"><span class="hint">Run any test and timings appear here.</span></div></details>
<details><summary>Raw request log</summary><pre id="log"></pre></details>
</main>
<script>
const $=id=>document.getElementById(id), key=()=>$('key').value.trim();
const VOICES='souta,nanami,ayaka,emi,kaito,sakura,haruto,mei,yuto,ren,hajun,charlotte,emma,claire,olivia,daniel,james,ava,grace,adam,arjun,michael,ethan,weijie,junhao,huiling'.split(',');
document.querySelectorAll('.voices').forEach(s=>VOICES.forEach(v=>s.add(new Option(v))));
$('a-voice').value='emma';
const TABS=[['agent','Voice agent'],['speak','Speak'],['listen','Listen'],['chat','Chat']];
TABS.forEach(([id,n],i)=>{const b=document.createElement('button');b.textContent=n;b.onclick=()=>show(id);b.id='tab-'+id;$('tabs').appendChild(b)});
function show(id){TABS.forEach(([t])=>{$('p-'+t).classList.toggle('on',t===id);$('tab-'+t).classList.toggle('on',t===id)})}show('agent');
$('key').value=sessionStorage.getItem('k')||'';$('key').oninput=()=>sessionStorage.setItem('k',$('key').value);
function log(s){$('log').textContent=new Date().toLocaleTimeString()+'  '+s+'\n'+$('log').textContent}
async function api(path,opt={}){const t0=performance.now();const r=await fetch(path,{...opt,headers:{Authorization:'Bearer '+key(),...(opt.headers||{})}});const t=(performance.now()-t0)/1000;log(`${opt.method||'GET'} ${path} -> ${r.status} (${t.toFixed(2)}s)`);if(r.ok)recLat(path,t);return{r,t}}
async function checkKey(){if(!key()){$('keystat').textContent='Paste a key first';return}const {r}=await api('/v1/models');$('keystat').textContent=r.status===200?'Key works':'Rejected ('+r.status+'). New keys take ~30 s to start working.'}
const LAT={};const LNAME={'/v1/audio/transcriptions':'Listen (STT)','/v1/audio/speech':'Speak (TTS)','/v1/chat/completions':'Chat (LLM)','/v1/models':'Models'};
function pct(a,q){const b=[...a].sort((x,y)=>x-y);return b[Math.min(b.length-1,Math.floor(q*b.length))]}
function recLat(path,t){const k=LNAME[path]||path;(LAT[k]=LAT[k]||[]).push(t);drawLat()}
function drawLat(){const rows=Object.entries(LAT).map(([k,a])=>`<tr><td>${k}</td><td>${a.length}</td><td>${Math.min(...a).toFixed(2)}</td><td>${pct(a,.5).toFixed(2)}</td><td>${pct(a,.95).toFixed(2)}</td><td>${Math.max(...a).toFixed(2)}</td></tr>`).join('');$('lat').innerHTML='<table><tr><th>Endpoint</th><th>Calls</th><th>Min s</th><th>Median s</th><th>p95 s</th><th>Max s</th></tr>'+rows+'</table><p class="hint">Time until the response arrives, measured in your browser (includes the hop through this server). Speak is time to first audio byte.</p>'}
function latLine(label,t,tot){const w=Math.max(1,Math.round(t/tot*30));return label.padEnd(22)+'#'.repeat(w)+' '+t.toFixed(2)+' s'}
function step(box,title,body,cls,t){const d=document.createElement('div');d.className='step '+(cls||'');const h=document.createElement('h4');h.textContent=title+' ';if(t!=null){const s=document.createElement('span');s.className='t';s.textContent=t.toFixed(2)+' s';h.appendChild(s)}d.appendChild(h);if(body!=null){const p=document.createElement('pre');p.textContent=typeof body==='string'?body:JSON.stringify(body,null,2);d.appendChild(p)}box.appendChild(d);d.scrollIntoView({block:'nearest'});return d}
async function jerr(r){const t=await r.text();try{return JSON.stringify(JSON.parse(t),null,2)}catch(e){return t.slice(0,400)}}
// ---- recording -> WAV
let mr,chunks,stream,recBtn,onWav;
async function toggleRec(btn,cb){if(mr&&mr.state==='recording'){mr.stop();return}
 try{stream=await navigator.mediaDevices.getUserMedia({audio:true})}catch(e){alert('Microphone blocked: '+e.message);return}
 chunks=[];mr=new MediaRecorder(stream);mr.ondataavailable=e=>chunks.push(e.data);recBtn=btn;btn.textContent='Stop and send';btn.classList.add('rec');
 mr.onstop=async()=>{stream.getTracks().forEach(t=>t.stop());btn.textContent='Start recording';btn.classList.remove('rec');const ctx=new AudioContext();const buf=await ctx.decodeAudioData(await new Blob(chunks).arrayBuffer());ctx.close();cb(toWav(buf))};mr.start()}
function toWav(buf){const ch=buf.getChannelData(0),n=ch.length,o=new DataView(new ArrayBuffer(44+n*2));const w=(p,s)=>[...s].forEach((c,i)=>o.setUint8(p+i,c.charCodeAt(0)));
 w(0,'RIFF');o.setUint32(4,36+n*2,true);w(8,'WAVEfmt ');o.setUint32(16,16,true);o.setUint16(20,1,true);o.setUint16(22,1,true);o.setUint32(24,buf.sampleRate,true);o.setUint32(28,buf.sampleRate*2,true);o.setUint16(32,2,true);o.setUint16(34,16,true);w(36,'data');o.setUint32(40,n*2,true);
 for(let i=0;i<n;i++){const s=Math.max(-1,Math.min(1,ch[i]));o.setInt16(44+i*2,s<0?s*32768:s*32767,true)}return new Blob([o],{type:'audio/wav'})}
async function listenCall(blob,lang,kw,fmt,name){const f=new FormData();f.append('model','atlas-listen');f.append('language',lang);if(fmt)f.append('response_format',fmt);(kw||'').split(',').map(s=>s.trim()).filter(Boolean).forEach(k=>f.append('keywords[]',k));f.append('file',blob,name||'a.wav');return api('/v1/audio/transcriptions',{method:'POST',body:f})}
async function speakCall(text,voice,fmt,speed){const b={model:'atlas-speak',voice,input:text,response_format:fmt||'mp3'};if(speed)b.speed=+speed;return api('/v1/audio/speech',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)})}
// ---- Speak tab
async function doSpeak(){const o=$('s-out');o.textContent='';const {r,t}=await speakCall($('s-text').value,$('s-voice').value,$('s-fmt').value,$('s-speed').value);
 if(!r.ok){step(o,'Error '+r.status,await jerr(r),'err',t);return}const b=await r.blob();const url=URL.createObjectURL(b);const a=document.createElement('audio');a.controls=true;a.src=url;a.autoplay=true;
 const hdr=['x-atlas-voice','x-atlas-speed','x-atlas-first-audio-ms','x-atlas-model'].map(h=>h+': '+r.headers.get(h)).join('\n');const s=step(o,'Audio ready',hdr+'\nsize: '+b.size+' bytes','',t);s.appendChild(a);const dl=document.createElement('a');dl.href=url;dl.download='speech.'+$('s-fmt').value;dl.textContent='Download';s.appendChild(dl)}
// ---- Listen tab
function listenRec(){toggleRec($('l-rec'),blob=>runListen(blob,'a.wav'))}
function listenFile(){const f=$('l-file').files[0];if(f)runListen(f,f.name)}
async function runListen(blob,name){const o=$('l-out');o.textContent='';const {r,t}=await listenCall(blob,$('l-lang').value,$('l-kw').value,$('l-fmt').value,name);const txt=await r.text();let shown=txt;try{shown=JSON.stringify(JSON.parse(txt),null,2)}catch(e){}step(o,r.ok?'Transcript':'Error '+r.status,shown,r.ok?'':'err',t)}
// ---- Chat tab
const TOOLS=[{type:'function',function:{name:'lookup_order',description:'Look up the status of an order by its order number (format like A-1042)',parameters:{type:'object',properties:{order_id:{type:'string'}},required:['order_id']}}},{type:'function',function:{name:'transfer_to_human',description:'Transfer the caller to a human operator when they ask for one or are upset',parameters:{type:'object',properties:{reason:{type:'string'}},required:['reason']}}}];
async function chatCall(model,messages,tools){const b={model,messages};if(tools)b.tools=TOOLS;return api('/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)})}
async function doChat(){const o=$('c-out');o.textContent='';const {r,t}=await chatCall($('c-model').value,[{role:'system',content:$('c-sys').value},{role:'user',content:$('c-user').value}],$('c-tools').value==='1');
 if(!r.ok){step(o,'Error '+r.status,await jerr(r),'err',t);return}const j=await r.json(),m=j.choices[0];step(o,'Reply (finish: '+m.finish_reason+')',m.message.content||'(no text)','',t);if(m.message.tool_calls)step(o,'Tool calls requested',m.message.tool_calls.map(c=>c.function.name+' '+c.function.arguments).join('\n'));step(o,'Full response',j)}
// ---- Voice agent
const ORDERS={A1042:{status:'in transit',eta:'tomorrow'},B2001:{status:'delivered',eta:'yesterday'}};
function runTool(n,a){if(n==='lookup_order'){const k=String(a.order_id||'').toUpperCase().replace(/[^A-Z0-9]/g,'');return ORDERS[k]||{error:'order not found'}}if(n==='transfer_to_human')return{result:'transferring',queue_wait_seconds:20};return{error:'unknown tool'}}
let hist=[];function resetAgent(){hist=[];$('a-out').textContent=''}
function agentRec(){toggleRec($('a-rec'),async blob=>{const o=$('a-out');const t0=performance.now();const {r,t}=await listenCall(blob,$('a-lang').value,$('a-kw').value,'json','a.wav');if(!r.ok){step(o,'Listen error '+r.status,await jerr(r),'err',t);return}const j=await r.json();const you=step(o,'You said (Listen)',j.text||'(nothing heard)','you',t);agentTurn(j.text,t0,t)})}
function agentText(){const v=$('a-text').value.trim();if(!v)return;$('a-text').value='';const o=$('a-out');step(o,'You typed',v,'you');agentTurn(v,performance.now())}
async function agentTurn(text,t0,tListen){const o=$('a-out');if(!text)return;const parts=[];if(tListen)parts.push(['Listen (STT)',tListen]);if(!hist.length)hist=[{role:'system',content:$('a-sys').value}];hist.push({role:'user',content:text});
 let reply='';for(let i=0;i<4;i++){const {r,t}=await chatCall($('a-model').value,hist,true);if(!r.ok){step(o,'LLM error '+r.status,await jerr(r),'err',t);return}const j=await r.json(),m=j.choices[0].message;
  if(m.tool_calls&&m.tool_calls.length){parts.push(['LLM decides (tool)',t]);step(o,'Agent decides: call a tool',m.tool_calls.map(c=>c.function.name+'('+c.function.arguments+')').join('\n'),'',t);hist.push({role:'assistant',content:m.content||null,tool_calls:m.tool_calls});
   for(const c of m.tool_calls){let args={};try{args=JSON.parse(c.function.arguments)}catch(e){}const res=runTool(c.function.name,args);step(o,'Tool result (mock system)',res);hist.push({role:'tool',tool_call_id:c.id,content:JSON.stringify(res)})}}
  else{reply=(m.content||'').trim();hist.push({role:'assistant',content:reply});parts.push(['LLM writes reply',t]);step(o,'Agent replies',reply,'',t);break}}
 if(!reply)return;const {r,t}=await speakCall(reply,$('a-voice').value,'mp3');if(!r.ok){step(o,'Speak error '+r.status,await jerr(r),'err',t);return}
 const b=await r.blob();const a=document.createElement('audio');a.controls=true;a.src=URL.createObjectURL(b);a.autoplay=true;const s=step(o,'Agent speaks (Speak)','first audio after '+r.headers.get('x-atlas-first-audio-ms')+' ms\nwhole turn so far: '+((performance.now()-t0)/1000).toFixed(1)+' s','',t);s.appendChild(a);parts.push(['Speak first audio',t]);const sum=parts.reduce((x,p)=>x+p[1],0);step(o,'Turn latency (voice to first audio): '+sum.toFixed(2)+' s',parts.map(p=>latLine(p[0],p[1],sum)).join('\n')+'\n(whole turn incl. download: '+((performance.now()-t0)/1000).toFixed(2)+' s)','')}
if(location.protocol==='file:')document.body.insertAdjacentHTML('afterbegin','<p style="background:#fde;padding:8px 20px;margin:0">Open this through atlas_ui.py (http://localhost:8765), not as a file.</p>');
</script></body></html>'''

if __name__ == "__main__":
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print(f"Atlas test UI running on {HOST}:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
