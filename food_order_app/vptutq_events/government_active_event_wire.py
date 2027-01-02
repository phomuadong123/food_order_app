"""Ordinary active V2 fixed wire. No public endpoint, no paid fallback/retry."""
import hashlib,json,time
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
def receive_page_reason(body,http_status,count):
    """Only bounded provider status/code and structural categories; no raw body."""
    if http_status is None:return "active_page_transport_exception"
    if http_status!=200:return "active_page_http_"+str(http_status) if type(http_status)is int and 100<=http_status<=599 else "active_page_http_invalid"
    if body is None:return "active_page_http_body_unavailable"
    if not isinstance(body,dict) or type(body.get("error"))is not int:return "active_page_provider_envelope"
    code=body["error"]
    if code!=0:return "active_page_provider_error_"+str(code) if -999999<=code<=999999 else "active_page_provider_error_range"
    if not isinstance(body.get("data"),list) or len(body["data"])>count:return "active_page_provider_data_shape"
    return None

_OPAQUE_OUTGOING_TYPE="vptutq_opaque_outgoing"
def _row_type_category(row):
    if "type" not in row:return "missing"
    kind=row["type"]
    if kind is None:return "null"
    if not isinstance(kind,str):return "nonstring"
    if not kind:return "empty"
    if len(kind)>40:return "long"
    if kind!=kind.strip():return "whitespace"
    if any(ord(x)<32 or ord(x)==127 for x in kind):return "control"
    return "reserved" if kind==_OPAQUE_OUTGOING_TYPE else "other"

def normalize_active_outgoing_rows(body,count,observed,uid,oa_id):
    """Opaque OA-sent malformed type rows are chronology anchors only.
    No inbound row is loosened; no raw type or payload enters an opaque anchor.
    Exact original type and message are bound by full canonical SHA-256.
    """
    rows=body.get("data") if isinstance(body,dict) else None
    if not isinstance(rows,list) or len(rows)>count:return body
    normalized=[]
    for row in rows:
        if not isinstance(row,dict):
            normalized.append(row);continue
        kind=row.get("type");message=row.get("message")
        if (not prod._safe_string(kind,40) and type(row.get("src"))is int and row["src"]==0
                and prod._numeric_uid(row.get("from_id"))==oa_id and prod._numeric_uid(row.get("to_id"))==uid
                and prod._safe_string(row.get("message_id"),200) and type(row.get("time"))is int
                and 1_000_000_000_000<=row["time"]<=observed
                and (message is None or isinstance(message,str)and len(message)<=10000)):
            try:
                anchor=json.dumps(["type" in row,kind,"message" in row,message],sort_keys=True,
                                  ensure_ascii=True,allow_nan=False,separators=(",",":")).encode("ascii")
                # Reserve the synthesized type, and keep the complete digest in
                # the chronology message field. src0 is never a response.
                row=dict(row,type=_OPAQUE_OUTGOING_TYPE,message="sha256:"+hashlib.sha256(anchor).hexdigest())
            except (TypeError,ValueError,UnicodeError):
                pass
        normalized.append(row)
    return dict(body,data=normalized)

def receive_row_failure_reason(body,count,observed):
    """Classify the exact existing parser rejection, never return row content."""
    rows=body.get("data") if isinstance(body,dict) else None
    if not isinstance(rows,list) or len(rows)>count:return "active_page_provider_data_shape"
    seen=set()
    for row in rows:
        if not isinstance(row,dict):return "active_page_row_not_object"
        mid=row.get("message_id");src=row.get("src");t=row.get("time");kind=row.get("type");message=row.get("message")
        if not prod._safe_string(mid,200) or mid in seen:return "active_page_row_message_id"
        if type(src)is not int or src not in (0,1):return "active_page_row_src"
        if prod._numeric_uid(row.get("from_id"))is None or prod._numeric_uid(row.get("to_id"))is None:return "active_page_row_endpoint"
        if type(t)is not int or not 1_000_000_000_000<=t<=observed:return "active_page_row_time"
        if not prod._safe_string(kind,40):
            direction="outgoing" if src==0 else "incoming"
            return "active_page_row_type_"+direction+"_"+_row_type_category(row)
        if message is not None and (not isinstance(message,str)or len(message)>10000):
            return "active_page_row_message_text" if kind=="text" else "active_page_row_message_nontext"
        seen.add(mid)
    return "active_page_provider_row_shape"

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
        receive_page=(self.phase=="receive" and method=="GET" and url==c.CONVERSATION_URL)
        if receive_page:self.receive_page_status=None
        try:
            response=self.adapter.send(item,timeout=(5,15),verify=True,stream=True,cert=None,proxies={"https":self.scope.proxy})
            if receive_page:self.receive_page_status=response.status_code if type(response.status_code)is int and 100<=response.status_code<=599 else 0
            body=prod._read_json(response)if type(response.status_code)is int and response.status_code==200 else None
            observed=fixed.now_ms();mono=time.monotonic_ns();self.fee_marker=self.fee_marker or c._fee_alert(body)
            return body,stamp,observed,mono
        except Exception:
            if receive_page and response is None:self.receive_page_status=None
            return None,stamp,fixed.now_ms(),time.monotonic_ns()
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
            reason="active_page_fee_marker"
        else:reason=receive_page_reason(body,getattr(self,"receive_page_status",None),count)
        if reason:
            return {"state":reason,"items":[],"short":False,"requested_epoch_ms":start,"observed_epoch_ms":end}
        # The internal synthesized marker is never accepted as a provider type.
        if any(isinstance(row,dict)and row.get("type")==_OPAQUE_OUTGOING_TYPE for row in body["data"]):
            direction="outgoing" if any(isinstance(row,dict)and row.get("type")==_OPAQUE_OUTGOING_TYPE and row.get("src")==0 for row in body["data"]) else "incoming"
            return {"state":"active_page_row_type_"+direction+"_reserved","items":[],"short":False,"requested_epoch_ms":start,"observed_epoch_ms":end}
        normalized=normalize_active_outgoing_rows(body,count,end,self.uid,self.settings.oa_id)
        page=prod._conversation_rows(normalized,count,start,end)
        if page["state"]!="ok":page["state"]=receive_row_failure_reason(normalized,count,end)
        return page

