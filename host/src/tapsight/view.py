"""tapsight view: mirrors the device screen in a browser tab; click to tap,
drag to swipe, hold to long-press. Serves on 127.0.0.1 only."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .device import Device, TapsightError

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>tapsight view</title>
<style>
body{margin:0;background:#15171c;color:#c9ced8;font:14px system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;gap:12px;padding:24px}
#screen{image-rendering:pixelated;border-radius:10px;box-shadow:0 0 0 1px #2b2f38,0 12px 40px #0008;cursor:crosshair;touch-action:none;user-select:none}
#bar{display:flex;gap:16px;align-items:center}
button{background:#262a33;color:#e6e9ef;border:1px solid #3a3f4b;border-radius:6px;padding:6px 12px;cursor:pointer}
#status{min-width:22em;text-align:center;opacity:.8}
</style></head><body>
<img id="screen" draggable="false" alt="device screen">
<div id="bar"><span>zoom</span><button data-z="1">1x</button><button data-z="2">2x</button><button data-z="3">3x</button>
<button id="pause">pause</button><button id="save">save PNG</button></div>
<div id="status">connecting...</div>
<script>
const img=document.getElementById('screen'),st=document.getElementById('status');
let zoom=2,paused=false,busy=false,info=null;
function setZoom(z){zoom=z;if(info){img.style.width=info.width*z+'px';img.style.height=info.height*z+'px';}}
document.querySelectorAll('[data-z]').forEach(b=>b.onclick=()=>setZoom(+b.dataset.z));
document.getElementById('pause').onclick=e=>{paused=!paused;e.target.textContent=paused?'resume':'pause';};
document.getElementById('save').onclick=()=>{const a=document.createElement('a');a.href=img.src;a.download='screen.png';a.click();};
async function loop(){
  if(!paused&&!busy){
    try{const r=await fetch('/shot.png?t='+Date.now());
      if(r.ok){const b=await r.blob();const old=img.src;img.src=URL.createObjectURL(b);if(old)URL.revokeObjectURL(old);
        st.textContent=(r.headers.get('X-Shot-Ms')||'?')+' ms per picture';}
      else st.textContent=await r.text();}catch(e){st.textContent='no connection to tapsight';}
  }
  setTimeout(loop,150);
}
function pt(e){const r=img.getBoundingClientRect();return[Math.round((e.clientX-r.left)/zoom),Math.round((e.clientY-r.top)/zoom)];}
let down=null;
img.onpointerdown=e=>{down={p:pt(e),t:Date.now()};img.setPointerCapture(e.pointerId);};
img.onpointerup=async e=>{if(!down)return;const p=pt(e),ms=Date.now()-down.t,[x,y]=down.p;down=null;
  const far=Math.hypot(p[0]-x,p[1]-y)>8;let q;
  if(far)q=`swipe?x1=${x}&y1=${y}&x2=${p[0]}&y2=${p[1]}&ms=${Math.max(120,Math.min(ms,2000))}`;
  else if(ms>=500)q=`long_press?x=${x}&y=${y}&ms=${ms}`;else q=`tap?x=${x}&y=${y}`;
  busy=true;st.textContent=q.split('?')[0]+'...';
  try{const r=await fetch('/'+q,{method:'POST'});st.textContent=await r.text();}finally{busy=false;}};
fetch('/info').then(r=>r.json()).then(i=>{info=i;document.title='tapsight view: '+(i.board||'device');setZoom(zoom);loop();})
  .catch(()=>st.textContent='no device');
</script></body></html>
"""


def make_server(device: Device, host: str = "127.0.0.1", port: int = 8722) -> ThreadingHTTPServer:
    lock = threading.Lock()
    info = device.hello()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: Optional[dict] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self) -> bool:
            # Only answer to localhost names, so another web page can't reach
            # the device through DNS rebinding.
            name = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if name not in ("127.0.0.1", "localhost", "[::1]"):
                self._send(421, b"wrong host", "text/plain")
                return False
            return True

        def do_GET(self) -> None:
            if not self._host_ok():
                return
            path = urlparse(self.path).path
            if path == "/":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif path == "/info":
                body = json.dumps({"width": info.width, "height": info.height, "board": info.board, "firmware": info.firmware})
                self._send(200, body.encode(), "application/json")
            elif path == "/shot.png":
                try:
                    with lock:
                        f = device.screenshot()
                    self._send(200, f.png(), "image/png", {"X-Shot-Ms": "%.0f" % f.total_ms})
                except TapsightError as e:
                    self._send(503, str(e).encode(), "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:
            if not self._host_ok():
                return
            # Same-origin only: a page on another site can't drive the device.
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                self._send(403, b"forbidden", "text/plain")
                return
            u = urlparse(self.path)
            q = {k: int(v[0]) for k, v in parse_qs(u.query).items() if v and v[0].lstrip("-").isdigit()}
            try:
                with lock:
                    if u.path == "/tap":
                        device.tap(q["x"], q["y"])
                    elif u.path == "/long_press":
                        device.long_press(q["x"], q["y"], q.get("ms", 0))
                    elif u.path == "/swipe":
                        device.swipe(q["x1"], q["y1"], q["x2"], q["y2"], q.get("ms", 0))
                    else:
                        self._send(404, b"not found", "text/plain")
                        return
                self._send(200, ("%s done" % u.path[1:].replace("_", " ")).encode(), "text/plain")
            except KeyError:
                self._send(400, b"missing coordinates", "text/plain")
            except TapsightError as e:
                self._send(503, str(e).encode(), "text/plain")

    return ThreadingHTTPServer((host, port), Handler)


def serve(device: Device, host: str = "127.0.0.1", port: int = 8722, open_browser: bool = True) -> None:
    srv = make_server(device, host, port)
    url = "http://%s:%d/" % (host, srv.server_address[1])
    print("tapsight view: %s (Ctrl+C to stop)" % url)
    if open_browser:
        import webbrowser

        threading.Thread(target=lambda: (time.sleep(0.3), webbrowser.open(url)), daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
