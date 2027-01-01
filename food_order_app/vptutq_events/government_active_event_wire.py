"""Ordinary active V2 fixed wire. No public endpoint, no paid fallback/retry."""
import json,time
import requests
from . import owner_pilot_active_contract as c,owner_pilot_active_transport as fixed,government_reply_contract as g,production_oa as prod
from food_order_app import secure_oa,secure_oa_active_text as textwire
TEXT_STEPS=("creator_recap","event_status","reminder_text","summary")
def prepare(token,uid,phase,method,url,*,payload=None,files=None,params=None):
    if (method,url)==("POST",c.UPLOAD_URL):
        if phase!="invitation_file"or payload is not None or params is not None or type(files)is not dict or set(files)!={"file"}:return None
        part=files["file"]
        if type(part)is not tuple or len(part)!=2 or not g.valid_file(*part)or not secure_oa._secret(token):return None
        req=requests.Request("POST",c.UPLOAD_URL,headers={"access_token":token},files=files).prepare()
        ct=req.headers.get("Content-Type","")
        if req.method!="POST"or req.url!=c.UPLOAD_URL or not ct.startswith("multipart/form-data; boundary=")or not isinstance(req.body,bytes)or req.headers.get("Content-Length")!=str(len(req.body))or req.headers.get("access_token")!=token:return None
        b=ct.split("boundary=",1)[1].encode("ascii");head,sep,tail=req.body.partition(b"\r\n\r\n")
        if not sep or b'name="file"; filename="'not in head or req.body.count(b"--"+b)!=2 or tail!=part[1]+b"\r\n--"+b+b"--\r\n":return None
        return req
    if (method,url)==("POST",c.MESSAGE_URL)and phase in TEXT_STEPS:
        if type(payload)is not dict or payload.get("recipient")!={"user_id":uid}or files is not None:return None
        return textwire._prepared(method,url,token,payload=payload,params=params)
    if (method,url)==("GET",c.CONVERSATION_URL):
        if files is not None or payload is not None:return None
        try:
            d=json.loads(params["data"]);need=d["user_id"]==int(uid)and type(d["user_id"])is int
        except (TypeError,ValueError,KeyError):return None
        return textwire._prepared(method,url,token,params=params)if need else None
    if phase=="reminder":phase="confirmation"  # exact native event3 same message shape
    return fixed.prepared(token,uid,phase,method,url,payload=payload,files=files,params=params)
class Wire:
    def __init__(self,fr,settings,token,uid,phase,current):
        self.fr=fr;self.settings=settings;self.token=token;self.uid=uid;self.phase=phase;self.current=current
        self.sent=False;self.uploaded=False;self.quota=None;self.fee_marker=False;self.message_attempt=None;self.upload_attempt=None;self.upload_claimed=False
    def __enter__(self):
        self.session=requests.Session()
        try:
            if not fixed._adapter_ok()or not secure_oa.configure_session(self.fr,self.session,self.settings):raise g.Hold("active_event_adapter")
            self.scope=secure_oa.scope(self.fr)
            if not self.scope or self.session.trust_env is not False or self.session.proxies!={"https":self.scope.proxy}:raise g.Hold("active_event_relay")
            self.adapter=requests.adapters.HTTPAdapter(max_retries=0);self.session.mount("https://",self.adapter)
            return self
        except BaseException:self.session.close();raise
    def __exit__(self,*exc):
        self.token=None;self.session.close()
    def call(self,method,url,*,payload=None,files=None,params=None):
        if not self.current(self.token):raise g.Hold("active_event_current")
        item=prepare(self.token,self.uid,self.phase,method,url,payload=payload,files=files,params=params)
        if item is None or type(self.adapter)is not requests.adapters.HTTPAdapter or self.adapter.max_retries.total!=0 or self.session.get_adapter(item.url)is not self.adapter:raise g.Hold("active_event_wire_guard")
        stamp=fixed.now_ms()
        if url==c.MESSAGE_URL:
            if self.sent or self.fee_marker or not self.quota or self.phase=="invitation_file"and not self.uploaded:raise g.Hold("active_event_no_replay")
            q,observed,mono=self.quota
            if q[0]<1 or not 0<=stamp-observed<=c.MAX_QUOTA_AGE_MS or not 0<=time.monotonic_ns()-mono<=c.MAX_QUOTA_AGE_MS*1_000_000:raise g.Hold("active_event_quota_stale")
            self.sent=True;self.message_attempt=stamp
        elif url==c.UPLOAD_URL:
            if self.upload_claimed or self.sent or self.fee_marker or not self.quota:raise g.Hold("active_event_upload_hold")
            self.upload_claimed=True;self.upload_attempt=stamp
        response=None
        try:
            response=self.adapter.send(item,timeout=(5,15),verify=True,stream=True,cert=None,proxies={"https":self.scope.proxy})
            body=prod._read_json(response)if type(response.status_code)is int and response.status_code==200 else None
            observed=fixed.now_ms();mono=time.monotonic_ns();self.fee_marker=self.fee_marker or c._fee_alert(body)
            return body,stamp,observed,mono
        except Exception:return None,stamp,fixed.now_ms(),time.monotonic_ns()
        finally:
            item.headers.pop("access_token",None)
            if response is not None:
                try:response.close()
                except Exception:pass
    def account(self):
        body,*_=self.call("GET",c.ACCOUNT_URL)
        return not self.fee_marker and c.verified_account(body,self.settings.oa_id)
    def quota_read(self,required=1):
        # Ordinary count is only actual remaining immediate bubbles, no
        # static allowance/minimum/monthly cap. Each wire rechecks fresh.
        if type(required)is not int or not 1<=required<=2:raise g.Hold("active_event_quota_requirement")
        body,_,observed,mono=self.call("POST",c.QUOTA_URL);q=None if self.fee_marker else c.quota(body)
        self.quota=(q,observed,mono)if q and q[0]>=required else None
        return q
    def upload(self,file):
        body,stamp,_,_=self.call("POST",c.UPLOAD_URL,files={"file":file})
        token=None if self.fee_marker else c.upload_token(body);self.uploaded=bool(token);return token,stamp
    def send(self,payload):
        body,stamp,observed,_=self.call("POST",c.MESSAGE_URL,payload=payload)
        return c.ack(body,self.uid),stamp,observed
    def page(self,offset,count):
        body,start,end,_=self.call("GET",c.CONVERSATION_URL,params={"data":json.dumps({"user_id":int(self.uid),"offset":offset,"count":count},separators=(",",":"))})
        if self.fee_marker:
            return {"state":"active_fee_marker","items":[],"short":False,"requested_epoch_ms":start,"observed_epoch_ms":end}
        return prod._conversation_rows(body,count,start,end)

