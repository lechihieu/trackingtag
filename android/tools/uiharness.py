#!/usr/bin/env python3
"""Chạy giao diện app trên máy tính để soi lỗi JavaScript mà không cần điện thoại.

Phục vụ assets/ui qua HTTP, gắn một bản giả của window.Native gọi thẳng core.py.
Dùng: python3 uiharness.py [cổng]
"""
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
UI = os.path.abspath(os.path.join(ROOT, "..", "app", "src", "main", "assets", "ui"))
PY = os.path.abspath(os.path.join(ROOT, "..", "app", "src", "main", "python"))
sys.path.insert(0, PY)

DATA = os.environ.get("FT_DATA") or os.path.join(ROOT, ".harness-data")
os.makedirs(DATA, exist_ok=True)

import core   # noqa: E402
import store  # noqa: E402

print("init:", core.init(DATA), flush=True)

SHIM = r"""
<script>
/* Bản giả của cầu nối Kotlin, chỉ dùng khi chạy thử trên máy tính. */
window.__harness = {errors: [], calls: []};
window.onerror = function (m, src, line, col) {
  window.__harness.errors.push(m + ' @' + (src || '').split('/').pop() + ':' + line + ':' + col);
};
window.addEventListener('unhandledrejection', function (e) {
  window.__harness.errors.push('promise: ' + (e.reason && e.reason.message || e.reason));
});
window.Native = {
  call: function (id, fn, argsJson) {
    window.__harness.calls.push(fn);
    fetch('/py', {method: 'POST', body: JSON.stringify({fn: fn, args: JSON.parse(argsJson)})})
      .then(function (r) { return r.text(); })
      .then(function (t) { window.__reply(id, t); })
      .catch(function (e) { window.__reply(id, JSON.stringify({ok: false, error: String(e)})); });
  },
  sysInfo: function () {
    return JSON.stringify({notifications: true, batteryExempt: true, scheduled: true,
      scheduleMinutes: 30, lastWorkerAt: Date.now() - 600000,
      version: '1.0-harness', python: '3.11', sdk: 37, model: 'harness'});
  },
  login: function (s) { window.__harness.calls.push('login:' + s); },
  loginVault: function (u) { window.__harness.calls.push('loginVault'); },
  setSchedule: function (m) { window.__harness.calls.push('setSchedule:' + m); },
  requestBattery: function () {}, requestNotif: function () {},
  openBgSettings: function () {}, testNotification: function () {},
  openUrl: function (u) { window.__harness.calls.push('openUrl'); },
  log: function (m) { console.log('[ui]', m); }
};
window.__hsay = function (m) { window.__harness.steps.push(m); };
window.__harness.steps = [];
window.__hreport = function () {
  fetch('/report', {method: 'POST', body: JSON.stringify(window.__harness)});
};
</script>
"""


WIDTH = """
<script>
(async function(){
  const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
  await sleep(1500);
  const de=document.documentElement, b=document.body;
  const out=[];
  out.push('viewport='+window.innerWidth+' htmlScroll='+de.scrollWidth+' bodyScroll='+b.scrollWidth);
  const vw=window.innerWidth;
  document.querySelectorAll('*').forEach(el=>{
    const r=el.getBoundingClientRect();
    if(r.right>vw+1.5||r.width>vw+1.5){
      out.push(`${el.tagName.toLowerCase()}${el.id?'#'+el.id:''}${el.className&&typeof el.className==='string'?'.'+el.className.trim().split(/\s+/).slice(0,2).join('.'):''} w=${r.width.toFixed(0)} right=${r.right.toFixed(0)}`);
    }
  });
  document.title='W:'+out.length;
  fetch('/report',{method:'POST',body:JSON.stringify({steps:out,errors:[]})});
})();

</script>
"""


FRAME = """<!DOCTYPE html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:#000;height:100%%}
iframe{width:%(w)spx;height:%(h)spx;border:0;display:block}</style></head>
<body><iframe src="%(src)s"></iframe></body></html>"""


def _frame_page(w, h, src):
    return FRAME % {"w": w, "h": h, "src": src}

SHOT = r"""
<script>
/* Mở sẵn một màn hình rồi dừng, để chụp ảnh. */
(async function () {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const what = '__WHAT__';
  await sleep(1400);
  if (['tags', 'map', 'log', 'set'].includes(what)) {
    document.querySelector('#tabs button[data-v=' + what + ']').click();
    await sleep(2200);
  } else if (what === 'zone') {
    const b = document.querySelector('.tag [data-act=zone]');
    if (b) { b.click(); await sleep(2600); }
  } else if (what === 'hist') {
    const b = document.querySelector('.tag [data-act=hist]');
    if (b) { b.click(); await sleep(1800); }
  } else if (what === 'test') {
    document.querySelector('#tabs button[data-v=set]').click();
    await sleep(500);
    document.querySelector('#btnSelfTest').click();
    await sleep(14000);
    document.querySelector('#busy').classList.add('hidden');
    document.querySelector('#diagOut').scrollIntoView();
    await sleep(500);
  }
  document.title = 'READY';
})();
</script>
"""

DRIVE = r"""
<script>
/* Tự bấm qua các màn hình để lộ lỗi JavaScript. */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const H = window.__harness;
async function drive() {
  try {
    await sleep(1200);
    H.steps.push('thẻ: ' + document.querySelectorAll('#tagList .tag').length + ' thẻ hiện ra');

    for (const v of ['map', 'log', 'set', 'tags']) {
      document.querySelector('#tabs button[data-v=' + v + ']').click();
      await sleep(700);
      const vis = !document.querySelector('#view-' + v).classList.contains('hidden');
      H.steps.push('tab ' + v + (vis ? ' hiện' : ' KHÔNG hiện'));
    }

    document.querySelector('#tabs button[data-v=map]').click();
    await sleep(900);
    H.steps.push('bản đồ: ' + (window.MAP_OK === undefined ?
      (document.querySelectorAll('#map .leaflet-pane').length + ' lớp') : '?'));
    document.querySelector('#btnLayer').click(); await sleep(300);
    document.querySelector('#btnFit').click(); await sleep(300);
    H.steps.push('nút bản đồ xong');

    document.querySelector('#tabs button[data-v=tags]').click();
    await sleep(400);
    const zoneBtn = document.querySelector('.tag [data-act=zone]');
    if (zoneBtn) {
      zoneBtn.click();
      await sleep(1200);
      H.steps.push('hộp vùng ' + (document.querySelector('#zoneSheet').classList.contains('hidden')
        ? 'KHÔNG mở' : 'đã mở'));
      document.querySelector('#zoneName').value = 'Nhà thử';
      document.querySelector('#zoneRadius').value = 220;
      document.querySelector('#zoneRadius').dispatchEvent(new Event('input'));
      await sleep(200);
      H.steps.push('nhãn bán kính = ' + document.querySelector('#zoneRadiusLabel').textContent);
      document.querySelector('#zoneSave').click();
      await sleep(1200);
      H.steps.push('lưu vùng: hộp ' + (document.querySelector('#zoneSheet').classList.contains('hidden')
        ? 'đã đóng' : 'CÒN MỞ') + ', toast = ' + document.querySelector('#toast').textContent);
    } else { H.steps.push('KHÔNG thấy nút đặt vùng'); }

    await sleep(600);
    const hb = document.querySelector('.tag [data-act=hist]');
    if (hb) {
      hb.click(); await sleep(1200);
      H.steps.push('lịch sử: ' + document.querySelector('#histBody').textContent.trim().slice(0, 60));
      document.querySelector('#histCancel').click();
    }

    document.querySelector('#tabs button[data-v=set]').click();
    await sleep(500);
    H.steps.push('cài đặt: chu kỳ = ' + document.querySelector('#setInterval').value +
      ', auth = ' + document.querySelector('#authBody').textContent.replace(/\s+/g, ' ').slice(0, 90));
    document.querySelector('#setInterval').value = '60';
    document.querySelector('#setInterval').dispatchEvent(new Event('change'));
    await sleep(900);
    H.steps.push('đổi chu kỳ: ' + H.calls.filter((c) => c.startsWith('setSchedule')).join(','));

    document.querySelector('#btnDiag').click();
    await sleep(1200);
    H.steps.push('nhật ký kỹ thuật: ' + document.querySelector('#diagOut').textContent
      .replace(/\s+/g, ' ').slice(0, 80));

    document.querySelector('#tabs button[data-v=map]').click();
    await sleep(900);
    H.steps.push('bản đồ sau khi có vùng: ' +
      document.querySelectorAll('#map .leaflet-interactive').length + ' hình vẽ');

    H.steps.push('tên hàm đã gọi: ' + Array.from(new Set(H.calls)).join(' '));
  } catch (e) {
    H.errors.push('drive: ' + (e && e.message || e) + ' | ' + (e && e.stack || '').split('\n')[1]);
  }
  window.__hreport();
}
drive();
</script>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if self.path == "/report":
            body = json.loads(self.rfile.read(n) or b"{}")
            with open(os.path.join(DATA, "report.json"), "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False, indent=2)
            print("=== BÁO CÁO GIAO DIỆN ===", flush=True)
            for s in body.get("steps", []):
                print("  •", s, flush=True)
            errs = body.get("errors", [])
            print(f"  lỗi JS: {len(errs)}", flush=True)
            for e in errs:
                print("  ✕", e, flush=True)
            return self._send(200, "ok")
        if self.path == "/seed":
            body = json.loads(self.rfile.read(n) or b"{}")
            cfg = store.load_config()
            cfg["tags"] = [store._fill_tag(t) for t in body.get("tags", [])]
            store.save_config(cfg)
            return self._send(200, "ok")
        if self.path != "/py":
            return self._send(404, "no")
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
            fn = getattr(core, req["fn"])
            out = fn(*req.get("args", []))
            self._send(200, out, "application/json; charset=utf-8")
        except Exception as e:                       # noqa: BLE001
            traceback.print_exc()
            self._send(200, json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}),
                       "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/frame":
            q = dict(kv.split("=", 1) for kv in self.path.split("?")[1].split("&")) \
                if "?" in self.path else {}
            w = q.pop("w", "412"); h = q.pop("h", "915")
            inner = "/?" + "&".join(f"{k}={v}" for k, v in q.items())
            return self._send(200, _frame_page(w, h, inner), "text/html; charset=utf-8")
        if path in ("/", "/index.html"):
            html = open(os.path.join(UI, "index.html"), encoding="utf-8").read()
            html = html.replace("<script src=\"app.js\"></script>",
                                SHIM + "<script src=\"app.js\"></script>")
            if "drive=1" in self.path:
                html = html.replace("</body>", DRIVE + "</body>")
            if "width=1" in self.path:
                html = html.replace("</body>", WIDTH + "</body>")
            if "shot=" in self.path:
                what = self.path.split("shot=")[1].split("&")[0]
                html = html.replace("</body>", SHOT.replace("__WHAT__", what) + "</body>")
            return self._send(200, html, "text/html; charset=utf-8")
        f = os.path.normpath(os.path.join(UI, path.lstrip("/")))
        if not f.startswith(UI) or not os.path.isfile(f):
            return self._send(404, "không có " + path)
        ctype = ("text/css" if f.endswith(".css")
                 else "application/javascript" if f.endswith(".js")
                 else "application/octet-stream")
        self._send(200, open(f, "rb").read(), ctype + "; charset=utf-8")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8731
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Giao diện thử tại http://127.0.0.1:{port}/  (dữ liệu: {DATA})")
    srv.serve_forever()
