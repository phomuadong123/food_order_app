"""Authorized single-record official exports. Keep source and group identifiers private."""
import frappe
from . import api as a, identity, reporting as old, report_access as r
from . import official_workbook as wb
from food_order_app import organization_catalog as org
from . import linked_scope
MAX_MEMBERSHIPS=200000

def _admin(user):
    if identity.role(user)!="Admin":identity.deny()

def _exact_id(v):
    return a.checked(r.d.identifier,v)

def _groups(rows,user):
    actors=sorted({row["report_actor"]for row in rows if type(row.get("report_actor"))is str and row["report_actor"]})
    groups={actor:[]for actor in actors};count=0
    for chunk,marks in old._chunks(actors):
        vals=frappe.db.sql(f"""SELECT gm.zalo_user AS actor,gg.name AS group_id,gg.group_title
          FROM `tabVPTUTQ Group Member` gm INNER JOIN `tabVPTUTQ Guest Group` gg ON gg.name=gm.guest_group
          WHERE gm.zalo_user IN ({marks}) AND COALESCE(gg.archived,0)=0
          AND (gg.creator_zalo=%s OR gg.visibility='Shared')
          ORDER BY gm.zalo_user,gg.name LIMIT %s""",(*chunk,user.name,MAX_MEMBERSHIPS-count+1),as_dict=True)
        count+=len(vals)
        if count>MAX_MEMBERSHIPS:a.fail("Báo cáo vượt giới hạn nhóm khách mời. Vui lòng đối soát.")
        for v in vals:
            if v["actor"]not in groups:identity.deny()
            groups[v["actor"]].append((v["group_id"],v["group_title"]))
    for row in rows:
        actor=row.pop("report_actor",None);row["groups"]=groups.get(actor,[])
    return rows

def event_data(user,event_id):
    _admin(user);event_id=_exact_id(event_id)
    filters=old._filter(user,kind="event",event_id=event_id)
    parents=frappe.db.sql("""SELECT name,title,organizer,starts_on,ends_on,venue FROM `tabVPTUTQ Event`
        WHERE name=%s LIMIT 2""",(event_id,),as_dict=True)
    if len(parents)!=1:identity.deny()
    meta=parents[0]
    where,params=old._event_where(filters,user.name)
    total=frappe.db.sql(f"SELECT COUNT(*) {old._EVENT_SOURCE} WHERE {where}",params)[0][0]
    if total>old.MAX_EXPORT_ROWS:a.fail("Báo cáo vượt giới hạn xuất tệp. Vui lòng thu hẹp bộ lọc.")
    raw=frappe.db.sql(f"SELECT {old._EVENT_COLUMNS},eg.zalo_user AS report_actor {old._EVENT_SOURCE} WHERE {where} {old._EVENT_SORT} LIMIT %s",(*params,total+1),as_dict=True)
    if len(raw)!=total:a.fail("Dữ liệu báo cáo đã thay đổi. Vui lòng tải lại.")
    rows=[]
    for item in raw:
        data=old._event_public(item)
        rows.append({**data,"report_actor":item["report_actor"],"state":data["response_state"]})
    return {"title":meta["title"],"organizer":meta["organizer"],"venue":meta["venue"],"start":meta["starts_on"],"end":meta["ends_on"]},_groups(rows,user)

def meal_data(user,conference_id,meal_id):
    _admin(user);conference_id,meal_id=_exact_id(conference_id),_exact_id(meal_id)
    linked_scope.require(user,conference_id,"read")
    filters=old._filter(user,kind="meal")
    where,params=old._meal_where(filters,user.name,identity.role(user))
    selected=frappe.db.sql(f"""SELECT {old._MEAL_META_COLUMNS},c.starts_on AS conference_start,c.ends_on AS conference_end,
       COALESCE(e.organizer,organizer.agency_name,'') AS organizer_name
       {old._MEAL_SOURCE} LEFT JOIN `tabConference Agency` organizer ON organizer.name=c.organizer
       WHERE ({where}) AND c.name=%s AND m.name=%s LIMIT 2""",(*params,conference_id,meal_id),as_dict=True)
    if len(selected)!=1:identity.deny()
    row=selected[0]
    invites=old._invites([conference_id],filters,user.name,role=identity.role(user),include_people=True,official=True)
    seals=old._seals([conference_id],user.name,role=identity.role(user))
    roster=old._roster(selected,invites,seals)
    native={x["invite_id"]:x for x in invites[conference_id]}
    if len(native)!=len(invites[conference_id])or len(roster)!=len(native):a.fail("Dữ liệu báo cáo đã thay đổi. Vui lòng tải lại.")
    rows=[]
    for item in roster:
        inv=native[item["invitation_id"]];note=inv.get("response_note")
        rows.append({**item,"report_actor":inv.get("report_actor"),"state":item["registration_state"]or "Unknown",
                     "note":("Ghi chú phản hồi hội nghị: "+note)if isinstance(note,str)and note else ""})
    state=old._meal_public(dict(row,**{k:v for k,v in seals[conference_id].items()if k!="name"}),old.now_datetime(),invites[conference_id])
    return {"title":row["conference_name"],"event_title":row.get("title"),"organizer":row["organizer_name"],
            "venue":row["venue"],"meal_date":row["meal_date"],"meal_period":row["meal_period"],"start":row["meal_starts_on"],"end":row["meal_ends_on"],
            "conference_start":row["conference_start"],"conference_end":row["conference_end"],"closed_count":state["closed_count"]},_groups(rows,user)

def export_payload(user,body):
    _admin(user)
    if type(body)is not dict or body.get("official_format")not in ("summary","detail"):a.fail("Thông tin yêu cầu không hợp lệ.")
    kind=body.get("kind");variant=body["official_format"]
    if kind=="event":
        a.checked_keys(body,{"kind","official_format","event_id"})
        meta,rows=event_data(user,body["event_id"])
    elif kind=="meal":
        a.checked_keys(body,{"kind","official_format","conference_id","meal_id"})
        meta,rows=meal_data(user,body["conference_id"],body["meal_id"])
    else:a.fail("Thông tin yêu cầu không hợp lệ.")
    try:output=wb.build(kind,variant,meta,rows)
    except wb.ReportInvalid as exc:a.fail(str(exc))
    filename=f"vptutq-{'su-kien'if kind=='event'else'com-hoi-nghi'}-{'tong-hop'if variant=='summary'else'chi-tiet'}.xlsx"
    return filename,output
