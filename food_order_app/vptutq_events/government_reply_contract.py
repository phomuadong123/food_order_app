"""Pure, injectable Government OA V2 reactive-reply contract.

No Frappe, requests, credentials or live provider are imported here. Only the
private production worker may supply a fixed authorized transport.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import re
import unicodedata
from urllib.parse import urlsplit

REPLY_URL = "https://openapi.zalo.me/v2.0/oa/message"
QUOTA_URL = "https://openapi.zalo.me/v2.0/oa/quota/message"
UPLOAD_URL = "https://openapi.zalo.me/v2.0/oa/upload/file"
ACCOUNT_URL = "https://openapi.zalo.me/v2.0/oa/getoa"
MODE = "zalo-v2-government-reply"
MAX_AGE_MS = (48 * 60 - 10) * 60 * 1000
MAX_FILE = 5_000_000
MAX_TEXT = 2000
HEADER = "VĂN PHÒNG TỈNH ỦY TỈNH TUYÊN QUANG"
HEX = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
TOKEN = re.compile(r"#VPT1\.[A-Za-z0-9_-]{32,64}\Z", re.ASCII)
REF = re.compile(r"[A-Z2-7]{12,20}\Z", re.ASCII)
CHOICES = {'THAMDU': 'Tham dự', 'VANG': 'Không tham dự', 'DUTHAY': 'Dự thay', 'DONGY': 'Đăng ký cơm', 'KHONGDONGY': 'Không đăng ký'}
_LEGACY_MEAL_CHOICES = {'DONGY': 'Đồng ý', 'KHONGDONGY': 'Không đồng ý'}
EVENT_CHOICES = ("THAMDU","VANG","DUTHAY")
MEAL_CHOICES = ("DONGY","KHONGDONGY")

class Hold(ValueError):
    """Safe localized machine category, never provider content."""

def digest(value):
    return sha256(value.encode("utf8")).hexdigest()

def uid(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",value,re.ASCII):
        return None
    return value if int(value)<=9223372036854775807 else None

def mid(value):
    if type(value) is int:
        value = str(value)
    if (not isinstance(value,str) or not 1<=len(value)<=200 or value!=value.strip()
            or not value.isascii() or any(ord(c)<33 or ord(c)>126 for c in value)):
        return None
    return value

def epoch(value):
    return type(value) is int and 1_000_000_000_000<=value<=9_999_999_999_999

def provider_error(payload):
    return payload.get("error") if isinstance(payload,dict) and type(payload.get("error")) is int else None

def same_account(payload, oa_id):
    if provider_error(payload)!=0 or not isinstance(payload.get("data"),dict):
        return False
    info=payload["data"]
    # Exact documented getoa fields; never infer Govt from follower support.
    return uid(info.get("oa_id"))==oa_id and type(info.get("oa_type")) is int and info["oa_type"]==4

def normalized_request(value):
    if (not isinstance(value,str) or len(value)>300 or
            any(unicodedata.category(c).startswith("C") for c in value)):
        return None
    return " ".join(unicodedata.normalize("NFC",value).split()).casefold()

def request_texts(title, *, meal=False, unique=False):
    title=normalized_request(title)
    if not title:
        raise Hold("gov_request_scope")
    prefix="xem đăng ký cơm" if meal else "xem giấy mời"
    return (prefix+" "+title,prefix) if unique else (prefix+" "+title,)

@dataclass(frozen=True)
class ReplyContext:
    account: str
    oa: str
    recipient: str
    incoming_id: str
    occurred_ms: int
    observed_ms: int
    purpose_key: str

    @property
    def incoming_hash(self):
        return digest(self.incoming_id)

    def valid(self, now_ms):
        return (isinstance(self.account,str) and HEX.fullmatch(self.account)
                and uid(self.oa)==self.oa and uid(self.recipient)==self.recipient
                and mid(self.incoming_id)==self.incoming_id
                and all(epoch(x) for x in (self.occurred_ms,self.observed_ms,now_ms))
                and self.occurred_ms<=self.observed_ms<=now_ms
                and now_ms-self.occurred_ms<=MAX_AGE_MS
                and isinstance(self.purpose_key,str) and HEX.fullmatch(self.purpose_key))

def select_reply(pages, *, account, oa, recipient, purpose_key, allowed_texts, after_ms, now_ms):
    """Newest exact requested purpose only; no generic hello or foreign token."""
    if (uid(oa)!=oa or uid(recipient)!=recipient or not epoch(after_ms) or not epoch(now_ms)
            or after_ms>now_ms or not allowed_texts):
        raise Hold("gov_request_scope")
    seen=set();matches=[]
    for page in pages:
        if (not isinstance(page,dict) or page.get("state")!="ok" or
                not isinstance(page.get("items"),list) or len(page["items"])>10
                or not epoch(page.get("observed_epoch_ms"))):
            raise Hold("gov_context_unavailable")
        observed=page["observed_epoch_ms"]
        if observed>now_ms:
            raise Hold("gov_context_time")
        for row in page["items"]:
            if (not isinstance(row,dict) or mid(row.get("message_id"))!=row.get("message_id")
                    or row["message_id"] in seen or not epoch(row.get("time"))):
                raise Hold("gov_context_ambiguous")
            seen.add(row["message_id"])
            if (type(row.get("src")) is not int or row["src"]!=1 or row.get("from_id")!=recipient
                    or row.get("to_id")!=oa or row.get("type")!="text"):
                continue
            if (after_ms<=row["time"]<=observed and now_ms-row["time"]<=MAX_AGE_MS
                    and normalized_request(row.get("message")) in allowed_texts):
                matches.append(ReplyContext(account,oa,recipient,row["message_id"],row["time"],observed,purpose_key))
    if not matches:
        raise Hold("gov_no_relevant_reply")
    matches.sort(key=lambda x:x.occurred_ms,reverse=True)
    if len(matches)>1 and matches[0].occurred_ms==matches[1].occurred_ms:
        raise Hold("gov_context_ambiguous")
    if not matches[0].valid(now_ms):
        raise Hold("gov_context_time")
    return matches[0]

def read_quota(payload, incoming_id, remaining):
    if type(remaining) is not int or not 1<=remaining<=7:
        raise Hold("gov_quota_invalid")
    if provider_error(payload)!=0 or not isinstance(payload.get("data"),dict):
        raise Hold("gov_quota_unavailable")
    data=payload["data"]
    if (data.get("message_id")!=incoming_id or data.get("type")!="reply"
            or type(data.get("total")) is not int or data["total"]!=8
            or type(data.get("remain")) is not int or not 0<=data["remain"]<=8):
        raise Hold("gov_quota_invalid")
    if data["remain"]<remaining+1:
        raise Hold("gov_quota_insufficient")
    return data["remain"]

@dataclass(frozen=True)
class Result:
    state: str
    reason: str
    message_id: str|None = None
    recipient: str|None = None
    attempted_ms: int|None = None
    upload_ms: int|None = None
    quota_before: int|None = None
    quota_after: int|None = None

def ack(payload, context, prior, attempted, *, upload_ms=None, previous_ids=()):
    error=provider_error(payload)
    if error is None:
        return Result("uncertain","gov_response_unknown",attempted_ms=attempted,upload_ms=upload_ms,quota_before=prior)
    if error!=0:
        return Result("rejected","gov_provider_rejected",attempted_ms=attempted,upload_ms=upload_ms,quota_before=prior)
    data=payload.get("data")
    if not isinstance(data,dict):
        return Result("uncertain","gov_response_unknown",attempted_ms=attempted,upload_ms=upload_ms,quota_before=prior)
    message_id=mid(data.get("message_id")); q=data.get("quota")
    if (uid(data.get("user_id"))!=context.recipient or not message_id
            or message_id==context.incoming_id or message_id in previous_ids
            or not isinstance(q,dict) or q.get("type")!="reply" or type(q.get("total")) is not int
            or q["total"]!=8 or type(q.get("remain")) is not int or q["remain"]!=prior-1):
        return Result("uncertain","gov_response_unverified",attempted_ms=attempted,upload_ms=upload_ms,quota_before=prior)
    return Result("acknowledged","gov_provider_ack",message_id,context.recipient,attempted,upload_ms,prior,q["remain"])

def valid_file(filename, data):
    if (not isinstance(filename,str) or not 1<=len(filename)<=140 or filename!=filename.strip()
            or any(unicodedata.category(c).startswith("C") for c in filename)
            or "/" in filename or "\\" in filename or "." not in filename
            or not isinstance(data,bytes) or not 0<len(data)<=MAX_FILE):
        return False
    extension=filename.rsplit(".",1)[-1].lower()
    # Byte signatures for formats with a standardized fixed magic. CSV must
    # be bounded text without NUL; full document safety/ACL remains native.
    if extension=="pdf": return data.startswith(b"%PDF-")
    if extension=="doc": return data.startswith(bytes.fromhex("D0CF11E0A1B11AE1"))
    if extension=="docx": return data.startswith(b"PK\x03\x04")
    if extension=="csv":
        try: value=data.decode("utf-8-sig")
        except UnicodeDecodeError:return False
        return bool(value.strip()) and "\x00" not in value
    return False

def safe_field(value, maximum=500):
    if not isinstance(value,str):return ""
    raw=" ".join(unicodedata.normalize("NFC",value).split())
    if (len(raw)>maximum or any(unicodedata.category(c).startswith("C") for c in raw)
            or re.search(r"https?://|www\.",raw,re.I) or "<" in raw or ">" in raw):
        return ""
    return raw

def safe_name(value):
    raw=safe_field(value,140)
    if (not raw or not any(unicodedata.category(c).startswith("L") for c in raw)
            or any(unicodedata.category(c)[0] not in ("L","M") and c not in " '.-’" for c in raw)):
        return ""
    return raw

def safe_link(link):
    try:
        u=urlsplit(link)
        return (isinstance(link,str) and 1<=len(link)<=700 and u.scheme=="https" and bool(u.hostname)
                and not u.username and not u.password and not u.fragment and not u.port
                and u.path in ("/su-kien","/xac-nhan-com-hoi-nghi","/api/method/food_order_app.api.start_conference_vote")
                and bool(u.query) and not any(c.isspace() for c in link))
    except (ValueError,TypeError,AttributeError):return False

def time_line(start,end=None):
    if not isinstance(start,datetime) or start.tzinfo is not None:
        raise Hold("gov_time_invalid")
    if end is None:return start.strftime("%H:%M ngày %d/%m/%Y")
    if not isinstance(end,datetime) or end.tzinfo is not None or end<=start:
        raise Hold("gov_time_invalid")
    if start.date()==end.date():
        return f"{start:%H:%M} – {end:%H:%M} ngày {start:%d/%m/%Y}"
    return f"{start:%H:%M %d/%m/%Y} – {end:%H:%M %d/%m/%Y}"

def render_text(*, title, start, end, cutoff, real_name="", venue="", summary="", organizer="",
                link, reference, mode="event", has_file=False, meal_line=False, reminder=False, meal_label=None,
                file_name=None,pilot_test=False,display_title=None):
    title=safe_field(title,140)
    shown=safe_field(display_title,140) if display_title is not None else title
    if not title or not shown or not safe_link(link) or not isinstance(reference,str) or not REF.fullmatch(reference) or type(has_file)is not bool or type(pilot_test)is not bool:
        raise Hold("gov_template_invalid")
    name=safe_name(real_name)
    greeting="Kính gửi đồng chí "+name+"," if name else "Kính gửi đồng chí,"
    meal=mode=="meal"
    if mode not in ("event","meal"):raise Hold("gov_template_invalid")
    heading="THÔNG BÁO ĐĂNG KÝ CƠM HỘI NGHỊ" if meal else "THÔNG BÁO NHẮC LỊCH HỘI NGHỊ" if reminder else "THÔNG BÁO MỜI DỰ HỘI NGHỊ"
    intro=("Văn phòng Tỉnh ủy thông báo đăng ký dùng cơm hội nghị như sau:" if meal else
           "Văn phòng Tỉnh ủy trân trọng nhắc lịch hội nghị sau:" if reminder else
           "Văn phòng Tỉnh ủy trân trọng kính mời đồng chí tham dự hội nghị sau:")
    lines=[HEADER,"",heading,""]
    if pilot_test:lines.extend(["NỘI DUNG KIỂM THỬ – Chỉ gửi đến tài khoản đã được chỉ định; không phải giấy mời hoặc thông báo chính thức.",""])
    lines.extend([greeting,"",intro,"• Hội nghị: "+shown])
    label=safe_field(meal_label,140)
    if meal and label:lines.append("• Bữa ăn: "+label)
    # Standalone child may have only native day and meal period. The label
    # contains both; never invent a clock time. Linked native child has exact
    # start/end and must show both the meal label and the time.
    if start is not None:lines.append("• Thời gian: "+time_line(start,end))
    elif not meal or not label or end is not None:raise Hold("gov_time_invalid")
    if safe_field(venue,500):lines.append("• Địa điểm: "+safe_field(venue,500))
    if safe_field(organizer,140):lines.append("• Đơn vị chủ trì: "+safe_field(organizer,140))
    # Native worker supplies this only from the exact validated private file.
    # If display normalization would change the name, do not claim a fake name.
    if has_file and not meal and type(file_name)is str and file_name and safe_field(file_name,140)==file_name and "/" not in file_name and "\\" not in file_name:
        lines.append("• Tệp đính kèm: "+file_name)
    tail=["• Hạn đăng ký: "+time_line(cutoff) if meal else "• Hạn xác nhận tham dự: "+time_line(cutoff),"",
          "Kính đề nghị đồng chí xác nhận việc đăng ký dùng cơm trước thời hạn nêu trên." if meal else
          "Kính đề nghị đồng chí xem giấy mời đã gửi ở trên và xác nhận phương án tham dự trước thời hạn nêu trên." if has_file else
          "Kính đề nghị đồng chí xác nhận phương án tham dự trước thời hạn nêu trên."]
    if not meal:
        tail.append("Trường hợp cử người dự thay, kính đề nghị cung cấp họ tên và đơn vị công tác của người dự thay.")
    if not meal and meal_line:
        tail.append("Việc đăng ký dùng cơm hội nghị thực hiện riêng cho từng bữa theo thông báo tương ứng.")
    tail.extend(["",("Phản hồi trên máy tính: COM "+reference+" DONGY/KHONGDONGY") if meal else
                 ("Phản hồi trên máy tính: PHANHOI "+reference+" THAMDU/VANG; hoặc DUTHAY "+reference+" <Họ tên> | <Đơn vị>"),
                 "Xem chi tiết: "+link,"","Trân trọng!"])
    optional=safe_field(summary,500)
    if optional and len("\n".join(lines+["• Nội dung: "+optional]+tail))<=MAX_TEXT:
        lines.append("• Nội dung: "+optional)
    output="\n".join(lines+tail)
    if len(output)>MAX_TEXT:raise Hold("gov_text_limit")
    return output

def action_hash(token):
    if not isinstance(token,str) or not TOKEN.fullmatch(token):
        raise Hold("gov_action_invalid")
    return digest(token)

def desktop_hash(reference,choice):
    if not isinstance(reference,str) or not REF.fullmatch(reference) or choice not in CHOICES:
        raise Hold("gov_action_invalid")
    return digest("gov-desktop-v1:"+reference+":"+choice)

def parse_action(text):
    """Only exact action payloads/reference commands; no bare yes/no."""
    if not isinstance(text,str) or len(text)>512 or any(unicodedata.category(c).startswith("C") for c in text):
        return None
    if TOKEN.fullmatch(text):
        return {"token_hash":action_hash(text),"desktop_hash":None,"choice":None,"details":None}
    # Explicit desktop/follow-up reference is not a bearer credential.
    parts=text.strip().split(maxsplit=2)
    if len(parts)!=3 or not REF.fullmatch(parts[1]):
        return None
    command,reference,rest=parts
    if command=="PHANHOI" and rest in ("THAMDU","VANG") or command=="COM" and rest in MEAL_CHOICES:
        return {"token_hash":None,"desktop_hash":desktop_hash(reference,rest),"choice":rest,"details":None}
    if command=="DUTHAY" and rest.count("|")==1:
        name,org=(v.strip() for v in rest.split("|"))
        if not safe_name(name) or not safe_field(org,140):return None
        return {"token_hash":None,"desktop_hash":desktop_hash(reference,"DUTHAY"),"choice":"DUTHAY","details":(name,org)}
    return None

def redacted_message(text, bindings, *, mode, kind):
    allowed=EVENT_CHOICES if kind=="event" else MEAL_CHOICES if kind=="meal" else ()
    if (not isinstance(text,str) or not 1<=len(text)<=MAX_TEXT or mode not in ("oa.query.hide","oa.query.show")
            or not isinstance(bindings,dict) or tuple(bindings)!=allowed
            or any(not isinstance(v,str) or not HEX.fullmatch(v) for v in bindings.values())):
        raise Hold("gov_template_invalid")
    return {"text":text,"attachment":{"type":"template","payload":{"buttons":[
        {"title":CHOICES[choice],"type":mode,"payload":{"binding_hash":bindings[choice]}} for choice in allowed]}}}

def materialize_message(message, resolve, *, mode):
    if not isinstance(message,dict) or set(message)!={"text","attachment"}:
        raise Hold("gov_template_invalid")
    at=message["attachment"];text=message["text"]
    if (not isinstance(text,str) or not 1<=len(text)<=MAX_TEXT or not isinstance(at,dict)
            or set(at)!={"type","payload"} or at["type"]!="template" or not isinstance(at["payload"],dict)
            or set(at["payload"])!={"buttons"}):
        raise Hold("gov_template_invalid")
    buttons=at["payload"]["buttons"]
    if not isinstance(buttons,list) or len(buttons) not in (2,3):
        raise Hold("gov_template_invalid")
    expected=EVENT_CHOICES if len(buttons)==3 else MEAL_CHOICES
    actual=[]
    for button,choice in zip(buttons,expected):
        if (not isinstance(button,dict) or set(button)!={"title","type","payload"}
                or button["title"] not in (CHOICES[choice],_LEGACY_MEAL_CHOICES.get(choice,CHOICES[choice])) or button["type"]!=mode
                or mode not in ("oa.query.hide","oa.query.show") or not isinstance(button["payload"],dict)
                or set(button["payload"])!={"binding_hash"}):
            raise Hold("gov_template_invalid")
        binding=button["payload"]["binding_hash"]
        if not isinstance(binding,str) or not HEX.fullmatch(binding):raise Hold("gov_template_invalid")
        token=resolve(binding,choice)
        if not isinstance(token,str) or action_hash(token)!=binding:raise Hold("gov_binding_invalid")
        actual.append({"title":button["title"],"type":mode,"payload":token})
    return {"text":text,"attachment":{"type":"template","payload":{"buttons":actual}}}

class ReplyTransport:
    """A scoped adapter with fresh free quota before every actual POST.

    request receives only fixed endpoint/payload and returns (JSON, epoch_ms).
    No live network is provided by this pure module. Own context and durable
    ownership must already be established by the worker before invocation.
    """
    def __init__(self, request, clock, context, approved):
        if not callable(request) or not callable(clock) or not callable(approved):
            raise Hold("gov_transport_unapproved")
        self.request=request;self.clock=clock;self.context=context;self.approved=approved

    def quota(self, remaining):
        if not self.approved() or not self.context.valid(self.clock()):
            raise Hold("gov_context_expired")
        payload,_=self.request("POST",QUOTA_URL,json={"message_id":self.context.incoming_id})
        if not self.approved() or not self.context.valid(self.clock()):
            raise Hold("gov_context_expired")
        return read_quota(payload,self.context.incoming_id,remaining)

    def send(self,message,*,remaining,previous_ids=(),upload_ms=None):
        try:prior=self.quota(remaining)
        except Hold as e:return Result("held",str(e),upload_ms=upload_ms)
        except Exception:return Result("held","gov_quota_unavailable",upload_ms=upload_ms)
        if not self.approved() or not self.context.valid(self.clock()):
            return Result("held","gov_context_expired",upload_ms=upload_ms,quota_before=prior)
        attempted=self.clock()
        try:
            payload,stamp=self.request("POST",REPLY_URL,json={"recipient":{"message_id":self.context.incoming_id},"message":message})
            return ack(payload,self.context,prior,stamp if epoch(stamp) else attempted,upload_ms=upload_ms,previous_ids=previous_ids)
        except Exception:
            return Result("uncertain","gov_response_unknown",attempted_ms=attempted,upload_ms=upload_ms,quota_before=prior)

    def send_file(self,filename,data,*,remaining,previous_ids=()):
        if not valid_file(filename,data):return Result("held","gov_file_invalid")
        try:
            prior=self.quota(remaining)
            if not self.approved() or not self.context.valid(self.clock()):
                return Result("held","gov_context_expired",quota_before=prior)
        except Hold as e:return Result("held",str(e))
        except Exception:return Result("held","gov_quota_unavailable")
        started=self.clock()
        try:
            payload,stamp=self.request("POST",UPLOAD_URL,files={"file":(filename,data)})
            started=stamp if epoch(stamp) else started
            error=provider_error(payload)
            if error is not None and error!=0:
                return Result("rejected","gov_upload_rejected",upload_ms=started,quota_before=prior)
            token=payload.get("data",{}).get("token") if error==0 and isinstance(payload.get("data"),dict) else None
            if (not isinstance(token,str) or not 1<=len(token)<=4096 or
                    any(ord(c)<33 or ord(c)>126 for c in token)):
                return Result("uncertain","gov_upload_unknown",upload_ms=started,quota_before=prior)
        except Exception:
            return Result("uncertain","gov_upload_unknown",upload_ms=started,quota_before=prior)
        return self.send({"attachment":{"type":"file","payload":{"token":token}}},
                         remaining=remaining,previous_ids=previous_ids,upload_ms=started)
