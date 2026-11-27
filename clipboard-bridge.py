from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pathlib import Path
import secrets
import threading
import tempfile
import os
import json
from urllib.parse import unquote

inbox = Path.home() / 'Downloads' / 'From Tahoe'
inbox.mkdir(parents=True, exist_ok=True)
token = secrets.token_urlsafe(12)
lock = threading.Lock()
value = b""
mailboxes = {'mac': {}, 'windows': {}}
page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Windows ↔ Tahoe</title>
<style>body{font:17px system-ui;max-width:760px;margin:60px auto;padding:0 18px}textarea{box-sizing:border-box;width:100%;min-height:280px;font:inherit;padding:12px}button{font:inherit;margin:10px 8px 0 0;padding:7px 14px}</style>
<h1>Windows ↔ Tahoe</h1><p>在一边粘贴并发送，在另一边读取后复制。只保留最新一段文本。</p>
<textarea id="text" aria-label="共享文本"></textarea><br>
<button id="send">发送</button><button id="read">读取</button><button id="select">选中全文</button><button id="clear">清空共享文本</button>
<p><label>发送文件到 Windows <input id="file" type="file"></label> <button id="upload">上传</button></p><p id="status" role="status"></p>
<script>
const field=document.querySelector('#text'), status=document.querySelector('#status');
async function sync(method, body) {
  try {
    const response=await fetch('text',{method,body,cache:'no-store'});
    if(!response.ok) throw Error(response.status);
    if(method==='GET') field.value=await response.text();
    status.textContent=method==='GET'?'已读取，选中后按复制。':body?'已发送。':'共享文本已清空。';
  } catch {status.textContent='连接失败，请刷新页面。';}
}
document.querySelector('#send').onclick=()=>sync('POST',field.value);
document.querySelector('#read').onclick=()=>sync('GET');
document.querySelector('#select').onclick=()=>{field.focus();field.select();};
document.querySelector('#upload').onclick=async()=>{
  const file=document.querySelector('#file').files[0];
  if(!file) return;
  status.textContent='上传中…';
  try {
    const response=await fetch('upload',{method:'POST',headers:{'X-File-Name':encodeURIComponent(file.name)},body:file});
    if(!response.ok) throw Error(response.status);
    status.textContent='已保存到 Windows 下载目录的 From Tahoe 文件夹。';
  } catch(error) {status.textContent='上传失败：'+error.message;}
};
document.querySelector('#clear').onclick=()=>{field.value='';sync('POST','');};
</script></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        route = urlsplit(self.path).path
        if route == "/native/setup":
            helper = Path(__file__).with_name("Tahoe-Clipboard-Mac.js")
            self.respond(helper.read_bytes(), "text/plain; charset=utf-8")
        elif route == "/":
            self.send_response(302)
            self.send_header("Location", f"/{token}/")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif route == f"/{token}/":
            self.respond(page.encode(), "text/html; charset=utf-8")
        elif route in (f"/{token}/native/mac", f"/{token}/native/windows"):
            side = route.rsplit("/", 1)[-1]
            with lock:
                message = json.dumps(mailboxes[side])
            self.respond(message.encode(), "application/json")
        elif route == f"/{token}/text":
            with lock:
                self.respond(value, "text/plain; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        global value
        if self.path in (f"/{token}/native/mac", f"/{token}/native/windows"):
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "-1"))
                if not 0 < size <= 1024 * 1024:
                    raise ValueError()
                message = json.loads(self.rfile.read(size))
                if not isinstance(message, dict) or not isinstance(message.get("text"), str):
                    raise ValueError()
            except (ValueError, UnicodeError):
                self.send_error(400)
                return
            side = self.path.rsplit("/", 1)[-1]
            with lock:
                mailboxes[side] = {"id": secrets.token_hex(12), "text": message["text"]}
            self.respond(b"", "text/plain")
            return
        if self.path == f"/{token}/native/upload" and self.headers.get("Sec-Fetch-Site") != "cross-site":
            self.upload(native=True)
            return
        if self.path == f"/{token}/upload" and self.headers.get("Sec-Fetch-Site") != "cross-site":
            self.upload()
            return
        if self.path != f"/{token}/text" or self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 1024 * 1024:
                raise ValueError
        except ValueError:
            self.send_error(413)
            return
        incoming = self.rfile.read(size)
        with lock:
            value = incoming
        self.respond(b"", "text/plain")

    def upload(self, native=False):
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            name = unquote(self.headers.get("X-File-Name", ""))
            if not 0 <= size <= 2 * 1024**3:
                self.send_error(413)
                return
            if not name or name.strip(" .") != name or len(name) > 180 or any(
                ord(ch) < 32 or ch in '<>:"/\\|?*' for ch in name
            ) or os.path.isreserved(name):
                self.send_error(400)
                return
            with tempfile.NamedTemporaryFile(dir=inbox, delete=False) as stream:
                temporary = Path(stream.name)
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise OSError("Incomplete upload")
                    stream.write(chunk)
                    remaining -= len(chunk)
            destination = inbox / name
            with lock:
                if destination.exists():
                    destination = inbox / f"{destination.stem}-{secrets.token_hex(4)}{destination.suffix}"
                temporary.rename(destination)
                if native:
                    mailboxes["windows"] = {"id": secrets.token_hex(12), "file": str(destination)}
            self.respond(b"", "text/plain")
        except (OSError, ValueError):
            self.send_error(400)
        finally:
            if "temporary" in locals():
                temporary.unlink(missing_ok=True)

    def respond(self, data, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

with ThreadingHTTPServer(("127.0.0.1", 18762), Handler) as server:
    (Path(__file__).parent / "clipboard-url.txt").write_text(token, encoding="ascii")
    server.serve_forever()

