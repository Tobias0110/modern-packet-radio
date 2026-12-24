# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""One-page local web UI of pmft (task 0041), standard library http.server.

GET /                  the page (status, progress, rate, mode, SNR, times, file list, send form with the long-transfer warning)
GET /api/state         JSON snapshot of the station
GET /files/<name>      download of a received file (always as attachment, application/octet-stream, nosniff; exact names of the list only)
POST /api/send?dest=CALL&name=FILE&deflate=auto|on|off     body = the file (browser upload, at most the sender limit)
POST /api/accept | reject | confirm | abort | abort_rx | autoaccept       JSON body

Safety: binds to 127.0.0.1 by default (--web-host 0.0.0.0 makes it reachable from a phone on the same network; then anybody there can use it
to send and receive: use a trusted network). Every POST needs the random token that is embedded in the served page (custom header
X-Pmft-Token), so another web page in the user's browser cannot drive it; the Host header must match the bound address when it is a loopback
address (DNS rebinding). The page builds all text with textContent: names come from the radio and are never interpreted as HTML.
"""
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import protocol as P
from .engine import norm_call

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>pmft - packet modem file transfer</title>
<style>
:root{--bg:#f4f6f8;--card:#fff;--fg:#1b2733;--mut:#5d6b78;--acc:#0b6bcb;--ok:#1a7f37;--warn:#b35900;--bad:#c62828;--line:#d8dee4}
@media (prefers-color-scheme:dark){:root{--bg:#10161c;--card:#1a232c;--fg:#e6edf3;--mut:#9aa7b4;--acc:#58a6ff;--ok:#3fb950;--warn:#e3a008;--bad:#ff6b6b;--line:#2c3947}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.4 system-ui,sans-serif}
header{padding:12px 16px;display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;border-bottom:1px solid var(--line);background:var(--card)}
h1{font-size:1.15rem;margin:0}main{max-width:900px;margin:0 auto;padding:12px 16px 40px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:12px 0}
h2{font-size:1rem;margin:0 0 8px}.mut{color:var(--mut);font-size:.9rem}.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button.p{background:var(--acc);color:#fff;border-color:var(--acc)}button.d{border-color:var(--bad);color:var(--bad)}
input[type=text],select{font:inherit;padding:8px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);min-width:0}
.bar{height:14px;background:var(--line);border-radius:7px;overflow:hidden;margin:6px 0}.bar>i{display:block;height:100%;background:var(--acc)}
.job{border-top:1px solid var(--line);padding:10px 0}.job:first-of-type{border-top:0}
.st{font-weight:600}.st.done{color:var(--ok)}.st.failed,.st.rejected,.st.aborted{color:var(--bad)}.st.confirm{color:var(--warn)}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:4px 12px;font-size:.92rem}.kv b{display:block;color:var(--mut);font-weight:400;font-size:.8rem}
.warn{border:2px solid var(--warn);border-radius:8px;padding:8px 10px;margin:8px 0;color:var(--warn)}.warn button{margin-right:8px}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:4px 6px;border-top:1px solid var(--line);word-break:break-all}
</style></head><body>
<header><h1>pmft</h1><span id="call" class="mut"></span><span id="tnc" class="mut"></span><span id="hint" class="mut"></span></header>
<main>
<section id="offers" hidden><h2>Incoming offers</h2><div id="offerlist"></div></section>
<section><h2>Send a file</h2>
<div class="row"><input type="file" id="file"><input type="text" id="dest" placeholder="Destination callsign" size="14" autocapitalize="characters">
<select id="defl"><option value="auto">compress if it helps</option><option value="off">no compression</option><option value="on">always compress</option></select>
<button class="p" id="send">Send</button></div>
<div id="est" class="mut" style="margin-top:6px"></div></section>
<section><h2>Transfers</h2><div id="jobs" class="mut">none</div></section>
<section><h2>Received files (quarantine folder)</h2><div id="files" class="mut">none</div>
<p class="mut">Files are never opened or executed by this program. Download them only if you trust the sender.</p></section>
<section><h2>Settings</h2><div class="row"><span class="mut">Auto-accept callsigns:</span><input type="text" id="auto" placeholder="OE3ABC, OE1XYZ-5" size="28"><button id="setauto">Set</button></div></section>
</main>
<script>
const TOKEN="__TOKEN__";let S=null;
const $=id=>document.getElementById(id);
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e};
const fb=n=>n<1024?n+" B":n<1048576?(n/1024).toFixed(1)+" kB":(n/1048576).toFixed(2)+" MB";
const fs=s=>s==null?"unknown":s<60?Math.round(s)+" s":s<3600?Math.floor(s/60)+" min "+String(Math.round(s%60)).padStart(2,"0")+" s":Math.floor(s/3600)+" h "+Math.round(s%3600/60)+" min";
const fr=b=>b==null?"-":b<10000?(b/1000).toFixed(2)+" kbit/s":(b/1000).toFixed(1)+" kbit/s";
const MODES=["QPSK 1/2","QPSK 3/4","16-QAM 1/2","16-QAM 2/3","16-QAM 3/4","16-QAM 5/6","64-QAM 1/2","64-QAM 2/3","64-QAM 3/4","64-QAM 5/6","64-QAM 7/8"];
const RATES=["28.3","14.15","7.075"];
async function post(path,body,raw){const r=await fetch(path,{method:"POST",headers:{"X-Pmft-Token":TOKEN,"Content-Type":raw?"application/octet-stream":"application/json"},body:raw?body:JSON.stringify(body||{})});
 let j={};try{j=await r.json()}catch(e){}if(!r.ok)alert(j.error||("error "+r.status));return j}
function kv(box,k,v){const d=el("div");d.appendChild(el("b",null,k));d.appendChild(document.createTextNode(v));box.appendChild(d)}
function render(){
 if(!S)return;$("call").textContent="station "+S.call;$("tnc").textContent="TNC: "+(S.tnc||"")+(S.tnc_hw===false?" (plain KISS, rate measured)":"");
 $("hint").textContent=S.hint_bps?"current rate about "+fr(S.hint_bps):"";
 const of=$("offerlist");of.textContent="";$("offers").hidden=!S.offers.length;
 S.offers.forEach(o=>{const d=el("div","job");d.appendChild(el("div","st",o.src+" wants to send \""+o.orig_name+"\" ("+fb(o.size)+(o.deflate?", compressed "+fb(o.stored):"")+")"));
  d.appendChild(el("div","mut","Will be saved as \""+o.name+"\" in the quarantine folder."));
  const r=el("div","row");const a=el("button","p","Accept");a.onclick=()=>post("/api/accept",{id:o.id});const n=el("button","d","Reject");n.onclick=()=>post("/api/reject",{id:o.id});r.append(a,n);d.appendChild(r);of.appendChild(d)});
 const jb=$("jobs");jb.textContent="";const all=[...S.jobs.map(j=>j),...S.receiving];
 if(!all.length&&!S.finished.length)jb.textContent="none";
 all.forEach(j=>{const d=el("div","job");const t=j.kind==="send"?"to "+j.dest:"from "+j.src;
  const h=el("div");h.appendChild(el("span","st "+j.state,j.state));h.appendChild(document.createTextNode("  "+(j.kind==="send"?"send ":"receive ")+j.name+" ("+fb(j.size)+") "+t));d.appendChild(h);
  if(j.detail)d.appendChild(el("div","mut",j.detail));
  const b=el("div","bar");const i=el("i");i.style.width=Math.round(100*j.progress)+"%";b.appendChild(i);d.appendChild(b);
  const g=el("div","kv");kv(g,"progress",Math.round(100*j.progress)+" %");kv(g,"rate",fr(j.goodput_bps)+(j.kind==="send"&&!j.measured&&j.goodput_bps?" (estimate)":""));
  if(j.kind==="send"){kv(g,"elapsed",fs(j.elapsed_s));kv(g,"remaining",j.state==="sending"||j.state==="confirm"?fs(j.remaining_s):"-");
   kv(g,"mode",j.mode!=null?(MODES[j.mode]||j.mode)+" @ "+(RATES[j.rate]||"?")+" ksym/s":"unknown");kv(g,"SNR",j.sinr_db!=null?j.sinr_db.toFixed(1)+" dB":"unknown");
   kv(g,"frames / repeated",j.frames+" / "+j.retx);}
  else{kv(g,"elapsed",fs(j.elapsed_s));kv(g,"blocks",j.blocks+" / "+j.nblocks);kv(g,"duplicates",j.dups)}
  d.appendChild(g);
  if(j.state==="confirm"&&j.warn){const w=el("div","warn");w.appendChild(el("div",null,"Long transfer: estimated "+fs(j.warn.estimate_s)+" in total (more than "+fs(j.limit_s)+"), about "+fs(j.warn.remaining_s)+" still to go at "+fr(j.warn.goodput_bps)+". Continue or abort?"));
   const c=el("button","p","Continue");c.onclick=()=>post("/api/confirm",{job:j.id,go:true});const a=el("button","d","Abort");a.onclick=()=>post("/api/confirm",{job:j.id,go:false});w.append(c,a);d.appendChild(w)}
  const act=["offering","confirm","sending","receiving"].includes(j.state);
  if(act){const a=el("button","d","Abort");a.onclick=()=>j.kind==="send"?post("/api/abort",{job:j.id}):post("/api/abort_rx",{src:j.src,tid:j.tid});d.appendChild(a)}
  jb.appendChild(d)});
 S.finished.slice(0,5).forEach(f=>{const d=el("div","job mut");d.textContent="received from "+f.src+": "+f.name+" ("+fb(f.size)+", "+fs(f.seconds)+") - "+f.state+(f.state!=="done"?": "+f.detail:"");jb.appendChild(d)});
 const fl=$("files");fl.textContent="";if(S.files.length){const t=el("table");S.files.forEach(f=>{const r=el("tr");const a=el("a");a.href="/files/"+encodeURIComponent(f.name);a.textContent=f.name;const c=el("td");c.appendChild(a);r.appendChild(c);r.appendChild(el("td",null,fb(f.size)));r.appendChild(el("td",null,new Date(f.mtime*1000).toLocaleString()));t.appendChild(r)});fl.appendChild(t)}else fl.textContent="none";
 if(document.activeElement!==$("auto"))$("auto").value=S.auto_accept.join(", ");
 est()}
function est(){
 const f=$("file").files[0];if(!f||!S){$("est").textContent="";return}
 const h=S.hint_bps;let t=h?f.size*8/h:null;const e=$("est");
 e.className=t!=null&&t>S.limit_s?"warn":"mut";
 e.textContent=fb(f.size)+": "+(t!=null?"estimated transfer time about "+fs(t)+" at "+fr(h)+(t>S.limit_s?" - more than "+fs(S.limit_s)+", you will be asked to confirm.":"."):"the transfer time is not known yet; it is measured on the first blocks and you are asked if it exceeds "+fs(S.limit_s)+".")}
$("file").onchange=est;
$("send").onclick=async()=>{const f=$("file").files[0],d=$("dest").value.trim();if(!f||!d){alert("Choose a file and enter the destination callsign.");return}
 const h=S&&S.hint_bps;if(h&&f.size*8/h>S.limit_s&&!confirm("This transfer is estimated at "+fs(f.size*8/h)+" (more than "+fs(S.limit_s)+"). Send anyway?"))return;
 const r=await post("/api/send?dest="+encodeURIComponent(d)+"&name="+encodeURIComponent(f.name)+"&deflate="+$("defl").value,f,true);if(r.ok){$("file").value="";est();poll()}};
$("setauto").onclick=()=>post("/api/autoaccept",{calls:$("auto").value});
async function poll(){try{const r=await fetch("/api/state");S=await r.json();render()}catch(e){$("tnc").textContent="no connection to the program"}}
poll();setInterval(poll,1000);
</script></body></html>
"""


def make_handler(station, token, allowed_hosts, send_limit):
    node = station.node

    class H(BaseHTTPRequestHandler):
        server_version = "pmft"

        def log_message(self, *a):
            pass

        def _host_ok(self):
            if allowed_hosts is None:
                return True
            return (self.headers.get("Host") or "").lower() in allowed_hosts

        def _send(self, code, body, ctype="application/json", extra=()):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "bad host"})
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE.replace("__TOKEN__", token), "text/html; charset=utf-8",
                                  [("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")])
            if u.path == "/api/state":
                return self._send(200, station.snapshot())
            if u.path.startswith("/files/"):
                name = unquote(u.path[7:])
                if name not in {f["name"] for f in node.quarantine.list_files()}:
                    return self._send(404, {"error": "not found"})
                path = os.path.join(node.quarantine.root, name)
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._send(404, {"error": "not found"})
                return self._send(200, data, "application/octet-stream",
                                  [("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))])
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Pmft-Token") != token:
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > send_limit + 1024:
                return self._send(413, {"error": "too large"})
            body = self.rfile.read(n) if n else b""
            try:
                if u.path == "/api/send":
                    q = parse_qs(u.query)
                    dest, name = (q.get("dest") or [""])[0], (q.get("name") or ["file"])[0]
                    mode = (q.get("deflate") or ["auto"])[0]
                    j = node.send_bytes(body, name, dest, {"auto": None, "on": True, "off": False}.get(mode))
                    return self._send(200, {"ok": True, "job": j.id})
                d = json.loads(body or b"{}")
                if u.path == "/api/accept":
                    ok = node.accept(str(d.get("id")))
                elif u.path == "/api/reject":
                    ok = node.reject(str(d.get("id")))
                elif u.path == "/api/confirm":
                    ok = node.confirm(int(d.get("job")), bool(d.get("go")))
                elif u.path == "/api/abort":
                    ok = node.abort(int(d.get("job")))
                elif u.path == "/api/abort_rx":
                    ok = node.abort_rx(str(d.get("src")), int(str(d.get("tid")), 16))
                elif u.path == "/api/autoaccept":
                    with node.lock:
                        node.cfg.auto_accept = frozenset(norm_call(c) for c in str(d.get("calls", "")).replace(";", ",").split(",") if c.strip())
                    ok = True
                else:
                    return self._send(404, {"error": "not found"})
                return self._send(200, {"ok": bool(ok)})
            except (ValueError, OSError, TypeError) as e:
                return self._send(400, {"error": str(e)})

    return H


class WebUI:
    def __init__(self, station, host="127.0.0.1", port=8080):
        self.token = secrets.token_urlsafe(16)
        send_limit = station.node.cfg.max_send
        self.httpd = ThreadingHTTPServer((host, port), None)
        self.port = self.httpd.server_address[1]
        allowed = None
        if host in ("127.0.0.1", "localhost", "::1"):
            allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}"}
        self.httpd.RequestHandlerClass = make_handler(station, self.token, allowed, send_limit)
        self.host = host
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="pmft-web")
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
