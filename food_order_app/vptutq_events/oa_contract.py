"""Zalo OA message contract from the owner-supplied specification.

No requests import, network client, token lookup, or active webhook. A reviewed,
authorized deployment can inject a request callable and secret accessor. Unit
tests use a synthetic callable only; API acknowledgment is not an RSVP.
"""
from dataclasses import dataclass, replace
import re
import unicodedata

UPLOAD_URL="https://openapi.zalo.me/v2.0/oa/upload/file"
MESSAGE_URL="https://openapi.zalo.me/v2.0/oa/message"
ACK="acknowledged"
REJECTED="rejected"
UNCERTAIN="uncertain"
CODE=re.compile(r"SK-[A-F0-9]{16}\Z",re.ASCII)
COMMANDS={"THAMDU":"Attend","VANG":"Absent","DUTHAY":"Substitute"}


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class WireResult:
    """Private transport result, never persisted raw; epoch is actual request start."""
    payload:object
    attempted_epoch_ms:int|None=None


@dataclass(frozen=True)
class Outcome:
    state:str
    message_id:str|None=None
    recipient:str|None=None
    message_attempted_epoch_ms:int|None=None
    upload_attempted_epoch_ms:int|None=None
    government_reason:str|None=None
    quota_before:int|None=None
    quota_after:int|None=None


def command_text(code):
    if not isinstance(code,str) or not CODE.fullmatch(code):
        raise ContractError("invalid event code")
    return (f"Vui lòng xác nhận sự kiện {code}. Nếu nút không hiển thị, trả lời "
            f"{code} THAMDU, {code} VANG hoặc "
            f"{code} DUTHAY <Họ tên> | <Đơn vị>. "
            "Dự thay phải ghi đủ họ tên và đơn vị người thay.")


def confirm_message(code):
    return {"text":command_text(code),"attachment":{"type":"template","payload":{"buttons":[
        {"title":"Tham dự","type":"oa.query.show","payload":code+" THAMDU"},
        {"title":"Không tham dự","type":"oa.query.show","payload":code+" VANG"},
        {"title":"Dự thay","type":"oa.query.show","payload":code+" DUTHAY"}]}}}


def parse_command(text,*,expected_code):
    """Exact code grammar; a bare substitute never infers name or unit."""
    if (not isinstance(text,str) or len(text)>330 or any(unicodedata.category(c)=="Cc" for c in text)
            or not isinstance(expected_code,str) or not CODE.fullmatch(expected_code)):
        raise ContractError("invalid command")
    pieces=text.strip().split(maxsplit=2)
    if len(pieces)<2 or pieces[0]!=expected_code or pieces[1] not in COMMANDS:
        raise ContractError("invalid event code or response")
    if len(pieces)==2:
        return {"state":COMMANDS[pieces[1]],"needs_substitute_details":pieces[1]=="DUTHAY"}
    if pieces[1]!="DUTHAY" or pieces[2].count("|")!=1:
        raise ContractError("invalid substitute command")
    name,organization=(value.strip() for value in pieces[2].split("|"))
    if not 1<=len(name)<=140 or not 1<=len(organization)<=140:
        raise ContractError("invalid substitute details")
    try:
        name.encode("utf-8");organization.encode("utf-8")
    except UnicodeEncodeError:
        raise ContractError("invalid substitute details") from None
    return {"state":"Substitute","needs_substitute_details":False,
            "substitute_name":name,"substitute_organization":organization}


def _response(result,*,recipient=None,upload=False):
    # Only explicit provider error is a known reject; absent/malformed success
    # cannot be re-sent safely because the provider may have accepted it.
    if not isinstance(result,dict) or type(result.get("error")) is not int:
        return UNCERTAIN,None
    if result["error"]!=0:
        return REJECTED,None
    data=result.get("data")
    if not isinstance(data,dict):
        return UNCERTAIN,None
    if upload:
        token=data.get("token")
        return (ACK,token) if isinstance(token,str) and 0<len(token)<=4096 else (UNCERTAIN,None)
    mid=data.get("message_id")
    if (data.get("user_id")!=recipient or not isinstance(mid,str) or not 1<=len(mid)<=200
            or any(ord(c)<32 or ord(c)==127 for c in mid)):
        return UNCERTAIN,None
    return ACK,mid


def _wire(result):
    return (result.payload,result.attempted_epoch_ms) if isinstance(result,WireResult) else (result,None)


class InjectedOA:
    """Strict provider wrapper; never creates or configures a live client."""
    def __init__(self,request,access_token):
        if not callable(request) or not callable(access_token):
            raise ContractError("injected transport required")
        self._request=request
        self._access_token=access_token

    def _headers(self):
        secret=self._access_token()
        if not isinstance(secret,str) or not secret or any(c in secret for c in "\r\n"):
            raise ContractError("provider unavailable")
        return {"access_token":secret}

    def send(self,recipient,message):
        attempted=None
        try:
            result,attempted=_wire(self._request("POST",MESSAGE_URL,headers=self._headers(),json={
                "recipient":{"user_id":recipient},"message":message},timeout=15))
            state,message_id=_response(result,recipient=recipient)
            return Outcome(state,message_id,recipient if state==ACK else None,attempted)
        except Exception:
            return Outcome(UNCERTAIN,message_attempted_epoch_ms=attempted)

    def send_file(self,recipient,filename,contents):
        # The token never enters a durable notice, logs, or public output.
        # A known rejected upload/file can be retried explicitly; a potentially
        # accepted message without ACK is uncertain, never auto-retried.
        attempted=None
        try:
            result,attempted=_wire(self._request("POST",UPLOAD_URL,headers=self._headers(),
                                 files={"file":(filename,contents)},timeout=15))
            state,token=_response(result,upload=True)
            if state!=ACK:
                return Outcome(state,upload_attempted_epoch_ms=attempted)
        except Exception:
            return Outcome(UNCERTAIN,upload_attempted_epoch_ms=attempted)
        return replace(self.send(recipient,{"attachment":{"type":"file","payload":{"token":token}}}),
                       upload_attempted_epoch_ms=attempted)
