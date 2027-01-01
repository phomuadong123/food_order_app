"""Exact direct active V2 account/quota/upload/message and bounded readback wire.
Private native caller alone provides current-scope closure; no generic endpoint.
Never Session.send, redirect, retry, alternate user/provider, or payload logging.
"""
import ast,inspect,json,textwrap,time
from hashlib import sha256
from urllib.parse import urlsplit,parse_qs
import requests
from food_order_app import secure_oa
from . import government_reply_contract as g,owner_pilot_active_contract as c,production_oa as prod

def now_ms():return time.time_ns()//1_000_000
def _adapter_ok():
    try:
        tree=ast.parse(textwrap.dedent(inspect.getsource(requests.adapters.HTTPAdapter.send)))
        calls=[x for x in ast.walk(tree)if isinstance(x,ast.Call)and isinstance(x.func,ast.Attribute)and x.func.attr=="urlopen"]
        if len(calls)!=1:return False
        kw={x.arg:x.value for x in calls[0].keywords};r=kw.get("retries")
        return (all(isinstance(kw.get(k),ast.Constant)and kw[k].value is False for k in ("redirect","preload_content","decode_content"))
            and isinstance(r,ast.Attribute)and r.attr=="max_retries"and isinstance(r.value,ast.Name)and r.value.id=="self")
    except (OSError,TypeError,SyntaxError,AttributeError,ValueError):return False
def _message_exact(payload,uid,phase):
    try:
        if type(payload)is not dict or set(payload)!={"recipient","message"}or payload["recipient"]!={"user_id":uid}:return False
        m=payload["message"]
        if phase=="invitation_file":return c.file_message(uid,m["attachment"]["payload"]["token"])==payload
        if phase not in c.CHOICES or type(m)is not dict or set(m)!={"text","attachment"}or not isinstance(m["text"],str)or not 1<=len(m["text"])<=g.MAX_TEXT:return False
        a=m["attachment"]
        if type(a)is not dict or set(a)!={"type","payload"}or a["type"]!="template"or type(a["payload"])is not dict or set(a["payload"])!={"buttons"}:return False
        b=a["payload"]["buttons"];choices=c.CHOICES[phase]
        return (type(b)is list and len(b)==len(choices)and all(type(x)is dict and set(x)=={"title","type","payload"}
                and x["title"]==g.CHOICES[k]and x["type"]=="oa.query.show"and isinstance(x["payload"],str)and g.action_hash(x["payload"])
                for x,k in zip(b,choices))and len({x["payload"]for x in b})==len(b))
    except (TypeError,ValueError,KeyError,AttributeError,g.Hold):return False
def prepared(token,uid,phase,method,url,*,payload=None,files=None,params=None):
    if not secure_oa._secret(token)or not isinstance(uid,str)or g.uid(uid)!=uid:return None
    headers={"access_token":token}
    if (method,url)==("GET",c.ACCOUNT_URL):
        if any(x is not None for x in (payload,files,params)):return None
    elif (method,url)==("POST",c.QUOTA_URL):
        if any(x is not None for x in (payload,files,params)):return None
        headers["Content-Type"]="application/json"
    elif (method,url)==("POST",c.UPLOAD_URL):
        if phase!="invitation_file"or payload is not None or params is not None or type(files)is not dict or set(files)!={"file"}:return None
        part=files["file"]
        if type(part)is not tuple or len(part)!=2 or not g.valid_file(*part)or not part[0].lower().endswith(".pdf")or not part[1].startswith(b"%PDF-"):return None
    elif (method,url)==("POST",c.MESSAGE_URL):
        if files is not None or params is not None or not _message_exact(payload,uid,phase):return None
        headers["Content-Type"]="application/json"
    elif (method,url)==("GET",c.CONVERSATION_URL):
        if payload is not None or files is not None or phase!="receive"or type(params)is not dict or set(params)!={"data"}:return None
        try:d=json.loads(params["data"])
        except (ValueError,TypeError):return None
        if type(d)is not dict or set(d)!={"user_id","offset","count"}or d["user_id"]!=int(uid)or type(d["user_id"])is not int or type(d["offset"])is not int or d["offset"]not in (0,5,10,15,20)or d["count"]!=10 or type(d["count"])is not int or params["data"]!=json.dumps(d,separators=(",",":")):return None
    else:return None
    req=requests.Request(method,url,headers=headers,json=payload,files=files,params=params).prepare()
    u=urlsplit(req.url);v=urlsplit(url)
    if (req.method!=method or (u.scheme,u.netloc,u.path,u.fragment)!=(v.scheme,v.netloc,v.path,"")
        or (parse_qs(u.query,keep_blank_values=True,strict_parsing=True)if u.query else {})!=({k:[v]for k,v in params.items()}if params else {})
        or req.headers.get("access_token")!=token or set(k.lower()for k in req.headers)-{"access_token","content-length","content-type"}):return None
    if payload is not None:
        if not isinstance(req.body,bytes)or json.loads(req.body)!=payload or req.headers.get("Content-Length")!=str(len(req.body)):return None
    elif files is not None:
        # Native Requests encoded one exact validated part; check multipart
        # byte structure and exact source bytes, never persist file/token here.
        ct=req.headers.get("Content-Type","")
        if not ct.startswith("multipart/form-data; boundary=")or not isinstance(req.body,bytes)or req.headers.get("Content-Length")!=str(len(req.body)):return None
        boundary=ct.split("boundary=",1)[1].encode("ascii")
        if req.body.count(b"--"+boundary)!=2 or not req.body.startswith(b"--"+boundary+b"\r\n")or not req.body.endswith(b"\r\n--"+boundary+b"--\r\n"):return None
        head,sep,tail=req.body.partition(b"\r\n\r\n")
        if not sep or b'name="file"; filename="'not in head or tail!=files["file"][1]+b"\r\n--"+boundary+b"--\r\n":return None
    elif req.body not in (None,b"","")or req.headers.get("Content-Length")not in (None,"0"):return None
    elif method=="POST"and (req.headers.get("Content-Type")!="application/json"or req.headers.get("Content-Length")!="0"):return None
    return req
class Wire:
    def __init__(self,fr,settings,token,uid,phase,current):
        self.fr=fr;self.settings=settings;self.token=token;self.uid=uid;self.phase=phase;self.current=current
        self.session=None;self.adapter=None;self.calls=[];self.quota=None;self.uploaded=False;self.sent=False;self.last_message_attempt=None;self.last_upload_attempt=None;self.fee_marker_seen=False
    def __enter__(self):
        self.session=requests.Session()
        try:
            if not _adapter_ok()or not secure_oa.configure_session(self.fr,self.session,self.settings):raise g.Hold("active_adapter_guard")
            self.scope=secure_oa.scope(self.fr)
            if not self.scope or self.session.trust_env is not False or self.session.proxies!={"https":self.scope.proxy}:raise g.Hold("active_dedicated_relay")
            self.adapter=requests.adapters.HTTPAdapter(max_retries=0);self.session.mount("https://",self.adapter)
            if self.adapter.max_retries.total!=0:raise g.Hold("active_adapter_retries")
            return self
        except BaseException:
            self.session.close();raise
    def __exit__(self,*exc):
        self.token=None
        self.session.close()
    def call(self,method,url,*,payload=None,files=None,params=None):
        # The callback rechecks native exact row/owner/account lock/token after
        # every prior commit/read. No provider request on stale or unknown gate.
        if not self.current(self.token):raise g.Hold("active_current_scope")
        item=prepared(self.token,self.uid,self.phase,method,url,payload=payload,files=files,params=params)
        if item is None or self.session.get_adapter(item.url)is not self.adapter or type(self.adapter)is not requests.adapters.HTTPAdapter or self.adapter.max_retries.total!=0:raise g.Hold("active_wire_guard")
        if url==c.MESSAGE_URL:
            if self.fee_marker_seen or self.sent or not self.quota or (self.phase=="invitation_file"and not self.uploaded):raise g.Hold("active_no_replay")
            q,stamp,mono=self.quota;wall=now_ms();elapsed=time.monotonic_ns()-mono
            if q[0]<c.MIN_FREE_REMAIN or not 0<=wall-stamp<=c.MAX_QUOTA_AGE_MS or not 0<=elapsed<=c.MAX_QUOTA_AGE_MS*1_000_000:raise g.Hold("active_quota_stale")
            self.sent=True
        if url==c.UPLOAD_URL:
            if self.uploaded or self.sent or self.calls.count(c.UPLOAD_URL):raise g.Hold("active_no_replay")
        response=None;stamp=now_ms();self.calls.append(url);body=None
        if url==c.MESSAGE_URL:self.last_message_attempt=stamp
        if url==c.UPLOAD_URL:self.last_upload_attempt=stamp
        try:
            response=self.adapter.send(item,timeout=(5,15),verify=True,stream=True,cert=None,proxies={"https":self.scope.proxy})
            if type(response.status_code)is int and response.status_code==200:
                body=prod._read_json(response)
            # Capture immediately after complete body read, never after close.
            observed=now_ms();mono=time.monotonic_ns()
            return body,stamp,observed,mono
        except Exception:
            return None,stamp,now_ms(),time.monotonic_ns()
        finally:
            item.headers.pop("access_token",None)
            if response is not None:
                try:response.close()
                except Exception:pass
    def check_account(self):
        body,*_=self.call("GET",c.ACCOUNT_URL)
        self.fee_marker_seen=self.fee_marker_seen or c._fee_alert(body)
        return not self.fee_marker_seen and c.verified_account(body,self.settings.oa_id)
    def check_quota(self):
        body,_,observed,mono=self.call("POST",c.QUOTA_URL);self.fee_marker_seen=self.fee_marker_seen or c._fee_alert(body);q=None if self.fee_marker_seen else c.quota(body)
        self.quota=(q,observed,mono)if q and q[0]>=c.MIN_FREE_REMAIN else None
        return q
    def upload(self,filename,data):
        body,stamp,_,_=self.call("POST",c.UPLOAD_URL,files={"file":(filename,data)})
        self.fee_marker_seen=self.fee_marker_seen or c._fee_alert(body);token=None if self.fee_marker_seen else c.upload_token(body);self.uploaded=bool(token)
        return token,stamp
    def send(self,payload):
        body,stamp,observed,_=self.call("POST",c.MESSAGE_URL,payload=payload)
        return c.ack(body,self.uid),stamp,observed
    def page(self,offset,count):
        body,stamp,observed,_=self.call("GET",c.CONVERSATION_URL,params={"data":json.dumps({"user_id":int(self.uid),"offset":offset,"count":count},separators=(",",":"))})
        return prod._conversation_rows(body,count,stamp,observed)

