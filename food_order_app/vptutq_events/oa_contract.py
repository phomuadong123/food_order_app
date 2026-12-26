"""Zalo OA message contract from the owner-supplied specification.

No requests import, network client, token lookup, or active webhook. A reviewed,
authorized deployment can inject a request callable and secret accessor. Unit
tests use a synthetic callable only; API acknowledgment is not an RSVP.
"""
from dataclasses import dataclass
import re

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
class Outcome:
    state:str


def command_text(code):
    if not isinstance(code,str) or not CODE.fullmatch(code):
        raise ContractError("invalid event code")
    return (f"Vui lòng xác nhận sự kiện {code}. Nếu nút không hiển thị, trả lời "
            f"{code} THAMDU, {code} VANG hoặc {code} DUTHAY. "
            "Nếu dự thay, cần bổ sung họ tên và đơn vị người thay.")


def confirm_message(code):
    return {"text":command_text(code),"attachment":{"type":"template","payload":{"buttons":[
        {"title":"Tham dự","type":"oa.query.show","payload":code+" THAMDU"},
        {"title":"Không tham dự","type":"oa.query.show","payload":code+" VANG"},
        {"title":"Dự thay","type":"oa.query.show","payload":code+" DUTHAY"}]}}}


def parse_command(text,*,expected_code):
    """Draft protocol parser, not an activated or authenticated webhook.

    Substitute needs separately verified name and unit; bare DUTHAY is not a
    completed response. The final OA grammar/signature policy is owner-deferred.
    """
    if not isinstance(text,str) or len(text)>100 or not isinstance(expected_code,str) or not CODE.fullmatch(expected_code):
        raise ContractError("invalid command")
    pieces=text.strip().split()
    if len(pieces)!=2 or pieces[0]!=expected_code or pieces[1] not in COMMANDS:
        raise ContractError("invalid event code or response")
    return {"state":COMMANDS[pieces[1]],"needs_substitute_details":pieces[1]=="DUTHAY"}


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
    if data.get("user_id")!=recipient or not isinstance(data.get("message_id"),str) or not data["message_id"]:
        return UNCERTAIN,None
    return ACK,None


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
        try:
            result=self._request("POST",MESSAGE_URL,headers=self._headers(),json={
                "recipient":{"user_id":recipient},"message":message},timeout=15)
            state,_=_response(result,recipient=recipient)
        except Exception:
            state=UNCERTAIN
        return Outcome(state)

    def send_file(self,recipient,filename,contents):
        # The token never enters a durable notice, logs, or public output.
        # A known rejected upload/file can be retried explicitly; a potentially
        # accepted message without ACK is uncertain, never auto-retried.
        try:
            result=self._request("POST",UPLOAD_URL,headers=self._headers(),
                                 files={"file":(filename,contents)},timeout=15)
            state,token=_response(result,upload=True)
            if state!=ACK:
                return Outcome(state)
        except Exception:
            return Outcome(UNCERTAIN)
        return self.send(recipient,{"attachment":{"type":"file","payload":{"token":token}}})
