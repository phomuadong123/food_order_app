"""Additional object authorization ONLY on Phase 2-linked native conferences.

The existing native conference role boundary stays authoritative for unlinked
conferences. A grant never upgrades any business role or a Desk user.
"""
import frappe

from food_order_app.conference import access

LINK="VPTUTQ Event Meal"
EVENT="VPTUTQ Event"
DELEGATE="VPTUTQ Event Delegate"
ASSIGNMENT="VPTUTQ Meal Assignment"


def link(conference,*,lock=False):
    if not conference:
        return None
    return frappe.db.get_value(LINK,{"conference":conference},
        ("name","event","venue_category"),as_dict=True,for_update=lock)


def permissions(user, conference, *, mutation=False, linked=None):
    linked=linked if linked is not None else link(conference,lock=mutation)
    role=access.role(user)
    if not linked:
        old=access.capabilities(user)
        return {"linked":False,"read":old["kitchen"],"edit":old["office"],
                "service":old["kitchen"],"structural":old["office"]}
    if role=="Admin":
        creator=frappe.db.get_value(EVENT,linked.event,"creator_zalo",for_update=mutation)
        delegated=bool(creator and creator!=user.name and frappe.db.get_value(
            DELEGATE,{"event":linked.event,"zalo_user":user.name,"enabled":1},"name",for_update=mutation))
        edit=bool(creator and (creator==user.name or delegated))
        return {"linked":True,"read":bool(creator),"edit":edit,"service":edit,"structural":False}
    assigned=bool(role=="Quản trị bếp" and frappe.db.get_value(
        ASSIGNMENT,{"event_meal":linked.name,"zalo_user":user.name,"enabled":1},"name",for_update=mutation))
    return {"linked":True,"read":assigned,"edit":False,"service":assigned,"structural":False}


def require(user,conference,permission,*,mutation=False):
    scope=permissions(user,conference,mutation=mutation)
    if not scope[permission]:
        frappe.throw("Bạn không có quyền thực hiện thao tác này.",frappe.PermissionError)
    return scope


def visible_conferences(user,names):
    """One bounded look-up per chunk; omit linked but unassigned kitchen rows."""
    if access.role(user)=="Admin":
        return set(names)
    selected=set()
    names=list(dict.fromkeys(names))
    for start in range(0,len(names),250):
        chunk=names[start:start+250]
        marks=", ".join(["%s"]*len(chunk))
        rows=frappe.db.sql(f"""
            SELECT m.conference,CASE WHEN EXISTS(
                SELECT 1 FROM `tabVPTUTQ Meal Assignment` a WHERE a.event_meal=m.name
                AND a.zalo_user=%s AND a.enabled=1) THEN 1 ELSE 0 END AS assigned
            FROM `tabVPTUTQ Event Meal` m WHERE m.conference IN ({marks})
        """, (user.name,*chunk),as_dict=True)
        linked={row.conference:bool(row.assigned) for row in rows}
        selected.update(name for name in chunk if name not in linked or linked[name])
    return selected
