"""Explicit origin of the isolated VPTUTQ QA site. Never infer links from request headers."""
import re
from typing import NamedTuple

_SLOT = re.compile(r"show-([0-9a-f]{16})[.](.+)")
_SITE = re.compile(r"vptutq-qa(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?[.]localhost")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_URL = re.compile(r"(https?)://([a-z0-9.-]+)(?::([1-9][0-9]{0,4}))?/?", re.ASCII)


def is_qa_site(site, conf):
    if not isinstance(site, str) or conf.get("vptutq_demo") is not True:
        return False
    # Only an absent binding has the historic-site compatibility behavior.
    # An explicit binding (including an invalid or empty one) must never fall back.
    if "vptutq_qa_site" not in conf:
        return site == "vptutq.localhost"
    return bool(site == conf.get("vptutq_qa_site")
                and (site == "vptutq.localhost" or _SITE.fullmatch(site)))


class QAOrigin(NamedTuple):
    scheme: str
    host: str
    port: str

    @property
    def authority(self):
        return self.host + (":" + self.port if self.port else "")

    @property
    def loopback(self):
        return self.host in ("localhost", "127.0.0.1") or self.host.endswith(".localhost")

    def slot_origin(self, slot):
        if not isinstance(slot, str) or not re.fullmatch(r"[0-9a-f]{16}", slot):
            raise ValueError("Invalid QA slot")
        host = "localhost" if self.host == "127.0.0.1" else self.host
        return self.scheme + "://show-" + slot + "." + host + (":" + self.port if self.port else "")


def _parse(raw):
    if not isinstance(raw, str) or len(raw) > 260:
        return None
    match = _URL.fullmatch(raw)
    if not match:
        return None
    scheme, host, port = match.groups()
    labels = host.split(".")
    if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        return None
    if port and (int(port) > 65535 or int(port) == 8085):
        return None
    if _SLOT.fullmatch(host):
        return None
    origin = QAOrigin(scheme, host, "" if scheme == "https" and port == "443" else port or "")
    if origin.loopback:
        return origin if port and int(port) > 1023 else None
    if scheme != "https" or len(labels) < 2 or not labels[-1].isalpha():
        return None
    return origin


def configured(site, conf):
    if not is_qa_site(site, conf):
        return None
    expected = _parse(conf.get("vptutq_qa_origin"))
    if not expected or expected != _parse(conf.get("host_name")):
        return None
    return expected if expected.loopback or conf.get("vptutq_qa_https_enabled") is True else None


def current():
    import frappe
    return configured(frappe.local.site, frappe.conf)


def reserved(host):
    return _SLOT.fullmatch((host or "").lower())


def match_slot(origin, request):
    if not origin or not request or request.scheme != origin.scheme:
        return None
    host = (request.host or "").lower()
    match = reserved(host)
    if match and origin.slot_origin(match[1]) == origin.scheme + "://" + host:
        return match
    return None


def local_mock_request(origin, request):
    # Legacy fixture bootstrap and cleanup remain local-only; never inspect forwarded headers.
    return bool(origin and origin.loopback and request and request.scheme == origin.scheme
                and (request.host or "").lower() == origin.authority)
