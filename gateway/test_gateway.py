import json, os, subprocess, sys, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
class U(BaseHTTPRequestHandler):
    def do_POST(s):
        time.sleep(0.5); b=json.dumps({"ok":True,"path":s.path}).encode()
        s.send_response(200); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def log_message(s,*a): pass
threading.Thread(target=HTTPServer(("127.0.0.1",18999),U).serve_forever,daemon=True).start()
json.dump({"listen":"127.0.0.1:18800","keys":{"sk-a":{"name":"a","rpm":50}},"routes":{"m":"http://127.0.0.1:18999"},"queue_wait_s":0.2},open("/tmp/gw.json","w"))
env=dict(os.environ,NDN_GATEWAY_CONF="/tmp/gw.json",HOME="/tmp/gwhome")
os.makedirs("/tmp/gwhome/.config/ndn",exist_ok=True)
p=subprocess.Popen([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),"ndn_gateway.py")],env=env); time.sleep(1)
def call(path,key="sk-a",body=None):
    r=urllib.request.Request("http://127.0.0.1:18800"+path,json.dumps(body).encode() if body else None,{"Authorization":"Bearer "+key})
    try: return urllib.request.urlopen(r).status
    except urllib.error.HTTPError as e: return e.code
res={}
def hdr(h):
    r=urllib.request.Request("http://127.0.0.1:18800/v1/models",headers=h)
    try: return urllib.request.urlopen(r).status
    except urllib.error.HTTPError as e: return e.code
res["xapikey"]=hdr({"x-api-key":"sk-a"}); res["lowerbearer"]=hdr({"Authorization":"bearer sk-a "}); res["rawkey"]=hdr({"Authorization":"sk-a"})
import fcntl
os.makedirs("/tmp/gwhome/ndn-studio",exist_ok=True)
lf=open("/tmp/gwhome/ndn-studio/.heavy.lock","w"); fcntl.flock(lf,fcntl.LOCK_EX)
res["lock"]=call("/v1/chat/completions",body={"model":"m"}); fcntl.flock(lf,fcntl.LOCK_UN)
res["unlocked"]=call("/v1/chat/completions",body={"model":"m"})
res["health"]=call("/healthz"); res["nokey"]=call("/v1/models","bad"); res["models"]=call("/v1/models")
res["chat"]=call("/v1/chat/completions",body={"model":"m"}); res["unknown"]=call("/v1/chat/completions",body={"model":"x"})
t=threading.Thread(target=lambda:call("/v1/chat/completions",body={"model":"m"})); t.start(); time.sleep(0.1)
res["busy"]=call("/v1/chat/completions",body={"model":"m"}); t.join()
time.sleep(0.1); [call("/v1/chat/completions",body={"model":"m"}) for _ in range(60)]; res["ratelimit"]=call("/v1/chat/completions",body={"model":"m"})
p.terminate(); print(res)
want={"xapikey":200,"lowerbearer":200,"rawkey":200,"lock":503,"unlocked":200,"health":200,"nokey":401,"models":200,"chat":200,"unknown":404,"busy":503,"ratelimit":429}
print("PASS" if res==want else "FAIL")
