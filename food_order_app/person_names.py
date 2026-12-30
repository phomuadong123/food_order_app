"""Display-only names with explicit provenance, independent from authority.

The inherited Zalo User Map stores provider display text in full_name and
the administrative name in real_name. Never manufacture a real name from
a provider nickname, a technical identifier or a missing historical actor.
"""
from re import fullmatch
import json
import unicodedata

UNKNOWN = "Chưa có họ tên"
UNKNOWN_ACTOR = "Không ghi nhận người thực hiện"
AUTOMATIC = "Tự động"
LEGACY_AUTOMATIC = "Hệ thống (tự động)"
SOURCES = ("real", "zalo", "unknown")


def clean(value):
    return value.strip() if isinstance(value, str) else ""


def validate_real_name(value):
    """Administrative/self-entered profile text, not verified legal identity."""
    if not isinstance(value,str) or len(value)>420 or any(unicodedata.category(x).startswith("C") for x in value):
        raise ValueError("invalid name")
    text=" ".join(unicodedata.normalize("NFC",value).split())
    if len(text)>140 or (text and (not any(unicodedata.category(x).startswith("L") for x in text)
           or any(not (unicodedata.category(x)[0] in ("L","M") or x in " '’.-‐‑") for x in text))):
        raise ValueError("invalid name")
    return text


def get(row, field, default=None):
    if row is None:
        return default
    return row.get(field, default) if hasattr(row,"get") else getattr(row,field,default)


def fields(row):
    real, zalo = clean(get(row,"real_name")), clean(get(row,"full_name"))
    return {"real_name":real,"zalo_name":zalo,
            "display_name":real or ("Tên Zalo: "+zalo if zalo else UNKNOWN),
            "name_source":"real" if real else "zalo" if zalo else "unknown"}


def value(row):
    return fields(row)["display_name"]


def greeting(row):
    """Header-only preferred current name, without provenance labels."""
    info=fields(row)
    return info["real_name"] or info["zalo_name"] or UNKNOWN


def snapshot_values(info):
    # Store unformatted exact source name and a separate provenance value.
    source=info.get("name_source")
    if source=="real" and clean(info.get("real_name")):
        return {"guest_name":clean(info["real_name"]),"guest_name_source":"real"}
    if source=="zalo" and clean(info.get("zalo_name")):
        return {"guest_name":clean(info["zalo_name"]),"guest_name_source":"zalo"}
    if source is None and clean(info.get("full_name")):
        return {"guest_name":clean(info["full_name"]),"guest_name_source":None}
    return {"guest_name":UNKNOWN,"guest_name_source":"unknown"}


def recorded(raw, source=None):
    raw=clean(raw)
    if not raw or source=="unknown":
        return {"display_name":UNKNOWN,"name_source":"unknown"}
    if source=="real":
        return {"display_name":raw,"name_source":"real"}
    if source=="zalo":
        return {"display_name":"Tên Zalo: "+raw,"name_source":"zalo"}
    # A null/unknown legacy source is not evidence that this was a legal name.
    return {"display_name":"Tên ghi nhận trước đây: "+raw,"name_source":"historical"}


def snapshot(row, current=None):
    raw,source=get(row,"guest_name"),get(row,"guest_name_source")
    frozen=recorded(raw,source)
    active=fields(current) if current is not None else None
    preferred=active if active and active["name_source"]!="unknown" else frozen
    return {"display_name":preferred["display_name"],"name_source":preferred["name_source"],
            "recorded_name":frozen["display_name"],"recorded_name_source":frozen["name_source"],
            "recorded_name_if_different":frozen["display_name"] if frozen["name_source"]!="unknown" and frozen["display_name"]!=preferred["display_name"] else ""}


def actor(row):
    info=fields(row)
    if info["name_source"]=="unknown":
        return {"actor_name":UNKNOWN_ACTOR,"actor_name_source":"unknown"}
    return {"actor_name":info["display_name"],"actor_name_source":info["name_source"]}


def native_actor(account, full_name):
    # A framework Guest/System placeholder is not a human witness. An actual
    # Desk account may have a configured full name, but never show its login ID.
    account, name=clean(account),clean(full_name)
    if not account or account.casefold() in ("guest","system","frappe") or not name:
        return {"actor_name":UNKNOWN_ACTOR,"actor_name_source":"unknown"}
    if name.casefold() in ("guest","administrator","system","frappe","frappe user","frappe administrator","admin","quản trị","hệ thống") or "@" in name:
        return {"actor_name":UNKNOWN_ACTOR,"actor_name_source":"unknown"}
    return {"actor_name":name,"actor_name_source":"native"}


def recorded_actor(actor_string, source=None):
    # This is a stored conference audit field, never a client-supplied grant.
    raw=clean(actor_string)
    if raw in (AUTOMATIC,LEGACY_AUTOMATIC):
        return {"actor_name":AUTOMATIC,"actor_name_source":"automatic"}
    if raw.startswith("Zalo: "):
        label,sep,technical=raw[6:].rpartition(" (")
        if not sep or not technical.endswith(")") or not label.strip():
            return {"actor_name":UNKNOWN_ACTOR,"actor_name_source":"unknown"}
        # New strings already carry the canonical display, with a source
        # witness stored in audit details; do not prefix it a second time.
        if source in ("real","zalo"):
            return {"actor_name":label,"actor_name_source":source}
        return {"actor_name":"Tên ghi nhận trước đây: "+label,"actor_name_source":"historical"}
    return None


def _alias(alias):
    if not fullmatch(r"[a-z_][a-z0-9_]*",alias):
        raise ValueError("static SQL alias only")
    return alias


def sql_display(alias, *, unknown=UNKNOWN):
    alias=_alias(alias)
    if unknown not in (UNKNOWN,UNKNOWN_ACTOR):
        raise ValueError("static unknown label only")
    return (f"COALESCE(NULLIF(TRIM({alias}.real_name),''),"
            f"CONCAT('Tên Zalo: ',NULLIF(TRIM({alias}.full_name),'')),'{unknown}')")


def sql_source(alias):
    alias=_alias(alias)
    return (f"CASE WHEN NULLIF(TRIM({alias}.real_name),'') IS NOT NULL THEN 'real' "
            f"WHEN NULLIF(TRIM({alias}.full_name),'') IS NOT NULL THEN 'zalo' ELSE 'unknown' END")


def sql_snapshot(alias):
    alias=_alias(alias)
    return (f"CASE WHEN NULLIF(TRIM({alias}.guest_name),'') IS NULL OR {alias}.guest_name_source='unknown' THEN '{UNKNOWN}' "
            f"WHEN {alias}.guest_name_source='real' THEN {alias}.guest_name "
            f"WHEN {alias}.guest_name_source='zalo' THEN CONCAT('Tên Zalo: ',{alias}.guest_name) "
            f"ELSE CONCAT('Tên ghi nhận trước đây: ',{alias}.guest_name) END")

def audit_name(witness, *, linked, current_name, current_source):
    try:
        info=json.loads(witness) if isinstance(witness,str) else witness
    except (ValueError,TypeError):info=None
    source_set=("real","zalo","unknown") if linked else ("native","unknown")
    if (isinstance(info,dict) and set(info)=={"actor_name","actor_name_source"}
            and info["actor_name_source"] in source_set and isinstance(info["actor_name"],str)
            and 0<len(info["actor_name"])<=190
            and (info["actor_name_source"]!="unknown" or info["actor_name"]==UNKNOWN_ACTOR)):
        return {**info,"actor_name_as_of":"recorded"}
    if current_source in ("real","zalo","native") and clean(current_name):
        return {"actor_name":current_name+" (tên hiện tại)","actor_name_source":current_source,"actor_name_as_of":"current"}
    return {"actor_name":UNKNOWN_ACTOR,"actor_name_source":"unknown","actor_name_as_of":"unknown"}


def transaction_description(value):
    if not isinstance(value,str):return value
    # Existing payment approval references stay in durable ledger text;
    # the display omits the internal document key only for this exact form.
    if value.startswith("Nạp tiền được duyệt bởi "):
        label,sep,reference=value.partition(" - Payment Request: ")
        if sep and reference:
            return label
    return value


def _map_ref(ref):
    if not fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*",ref):
        raise ValueError("static SQL reference only")
    return ref


def _native_condition(alias):
    alias=_alias(alias)
    return (f"NULLIF(TRIM({alias}.name),'') IS NOT NULL AND LOWER(TRIM({alias}.name)) NOT IN ('guest','system','frappe') "
            f"AND NULLIF(TRIM({alias}.full_name),'') IS NOT NULL "
            f"AND LOWER(TRIM({alias}.full_name)) NOT IN ('guest','administrator','system','frappe','frappe user','frappe administrator','admin','quản trị','hệ thống') "
            f"AND LOCATE('@',{alias}.full_name)=0")


def sql_actor(map_alias,user_alias,map_ref):
    map_ref=_map_ref(map_ref);user_alias=_alias(user_alias)
    return (f"CASE WHEN NULLIF(TRIM({map_ref}),'') IS NOT NULL THEN {sql_display(map_alias,unknown=UNKNOWN_ACTOR)} "
            f"WHEN {_native_condition(user_alias)} THEN TRIM({user_alias}.full_name) ELSE '{UNKNOWN_ACTOR}' END")


def sql_actor_source(map_alias,user_alias,map_ref):
    map_ref=_map_ref(map_ref);user_alias=_alias(user_alias)
    return (f"CASE WHEN NULLIF(TRIM({map_ref}),'') IS NOT NULL THEN {sql_source(map_alias)} "
            f"WHEN {_native_condition(user_alias)} THEN 'native' ELSE 'unknown' END")
