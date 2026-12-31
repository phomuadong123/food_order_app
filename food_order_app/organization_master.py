"""Strict shared master management; existing reference IDs and private data stay intact."""
from io import BytesIO
import re
import frappe
from openpyxl import Workbook
from food_order_app import organization_catalog as org, dashboard_auth, person_names
from food_order_app.conference import access
from food_order_app.vptutq_events import api as events, domain as domain
from food_order_app.pagination import query_page

KINDS=("agency","unit","department","position","ethnicity")
LABELS={"agency":"Cơ quan","unit":"Đơn vị","department":"Phòng ban","position":"Chức vụ","ethnicity":"Dân tộc"}
MESSAGES={
    "stale":"Danh mục đã thay đổi. Vui lòng tải lại.",
    "duplicate_code":"Mã danh mục đã tồn tại.",
    "duplicate_name":"Tên danh mục đã tồn tại trong cùng phạm vi.",
    "active_descendants":"Cần ngừng sử dụng đơn vị hoặc phòng ban trực thuộc trước.",
    "inactive_parent":"Cơ quan hoặc đơn vị cha không hợp lệ hoặc đã ngừng sử dụng.",
    "immutable":"Không được thay đổi mã, loại hoặc cấp cha của danh mục đã tạo.",
    "invalid":"Thông tin danh mục không hợp lệ.",
    "export_limit":"Danh mục quá lớn. Vui lòng lọc trước khi xuất Excel.",
}
REF_TABLES={
    "agency":(("Conference Guest",("agency",)),("Conference Invitation",("agency","agency_ref","unit_ref","department_ref")),("Meal Conference",("organizer",)),("VPTUTQ Event",("organizer_agency",)),("VPTUTQ Event Guest",("agency_ref","unit_ref","department_ref")),("VPTUTQ Guest Profile",("agency_ref","unit_ref","department_ref"))),
    "position":(("Conference Invitation",("job_title_ref",)),("VPTUTQ Event Guest",("job_title_ref",)),("VPTUTQ Guest Profile",("job_title_ref",))),
}
NODE="SELECT n.name AS id,n.agency_code AS code,n.agency_name AS label,COALESCE(n.abbreviation,'') AS abbreviation,COALESCE(n.notes,'') AS notes,COALESCE(n.active,0) AS active,COALESCE(NULLIF(n.catalog_kind,''),'Agency') AS native_kind,COALESCE(n.parent_agency,'') AS parent_id,COALESCE(p.agency_name,'') AS parent_label,COALESCE(a.agency_name,'') AS grand_label,COALESCE(p.catalog_kind,'') AS parent_kind,COALESCE(p.parent_agency,'') AS grand_id FROM `tabConference Agency` n LEFT JOIN `tabConference Agency` p ON BINARY p.name=BINARY n.parent_agency LEFT JOIN `tabConference Agency` a ON BINARY a.name=BINARY p.parent_agency"

def fail(reason="invalid"):
    org.fail(MESSAGES.get(reason,MESSAGES["invalid"]))

def post_request(route):
    access.no_store()
    r=getattr(frappe.local,"request",None)
    if not r or r.path!="/api/method/food_order_app.organization_catalog."+route:
        dashboard_auth._deny()
    user,body=events.post_payload(admin_only=True)
    if access.role(user)!="Admin":dashboard_auth._deny()
    return user,body

def _kind(value):
    if value not in KINDS:fail()
    return value

def _id(value):
    if value=="":return ""
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,140}",value,re.ASCII):fail()
    return value

def _master(kind):
    if kind=="position":return org.TITLE,"position_code","position_name"
    if kind=="ethnicity":return org.ETHNICITY,"ethnicity_code","ethnicity_name"
    return org.AGENCY,"agency_code","agency_name"

def _query(kind,agency_id,unit_id,status,search,parent_id=""):
    kind=_kind(kind);agency_id=_id(agency_id);unit_id=_id(unit_id);parent_id=_id(parent_id)
    if status not in ("all","active","inactive"):fail()
    try:needle=domain.like_term(search)
    except domain.Invalid:fail()
    if kind in ("agency","position","ethnicity") and (agency_id or unit_id or parent_id):fail()
    if kind in ("position","ethnicity"):
        table,code,label=_master(kind);q=f"SELECT name AS id,{code} AS code,{label} AS label,'' AS abbreviation,COALESCE(notes,'') AS notes,COALESCE(active,0) AS active,'{kind.title()}' AS native_kind,'' AS parent_id,'' AS parent_label,'' AS grand_label,'' AS parent_kind,'' AS grand_id FROM `tab{table}` WHERE ({code} LIKE %s ESCAPE '!' OR {label} LIKE %s ESCAPE '!')";params=[needle,needle];active="active"
    else:
        q=NODE+" WHERE COALESCE(NULLIF(n.catalog_kind,''),'Agency')=%s AND (n.agency_code LIKE %s ESCAPE '!' OR n.agency_name LIKE %s ESCAPE '!')";params=[kind.title(),needle,needle];active="n.active"
        if agency_id or unit_id or parent_id:
            nodes=org.tree_nodes()
            if agency_id and (agency_id not in nodes or org._kind(nodes[agency_id])!="Agency"):fail()
            if unit_id:
                try:path=org.lineage(nodes.get(unit_id),nodes.get,enabled=False)
                except org.Invalid:fail()
                if org._kind(path[-1])!="Unit" or agency_id and path[0]["name"]!=agency_id:fail()
            if parent_id:
                if parent_id not in nodes or org._kind(nodes[parent_id]) not in ("Agency","Unit"):fail()
                q+=" AND BINARY n.parent_agency=BINARY %s";params.append(parent_id)
            if agency_id or unit_id:
                ids=org.descendant_ids(nodes,unit_id or agency_id,include_self=bool(unit_id and kind=="unit"),kinds=(kind.title(),))
                clause,args=org.exact_ids("n.name",ids);q+=" AND "+clause;params.extend(args)
    if status!="all":q+=f" AND COALESCE({active},0)=%s";params.append(int(status=="active"))
    return q+" ORDER BY label,id",tuple(params)

def _row_by_id(kind,id):
    if kind in ("position","ethnicity"):
        table,code,label=_master(kind);q=f"SELECT name AS id,{code} AS code,{label} AS label,'' AS abbreviation,COALESCE(notes,'') AS notes,COALESCE(active,0) AS active,'{kind.title()}' AS native_kind,'' AS parent_id,'' AS parent_label,'' AS grand_label,'' AS parent_kind,'' AS grand_id FROM `tab{table}` WHERE BINARY name=BINARY %s"
    else:q=NODE+" WHERE BINARY n.name=BINARY %s AND COALESCE(NULLIF(n.catalog_kind,''),'Agency')=%s"
    rows=frappe.db.sql(q,(id,) if kind in ("position","ethnicity") else (id,kind.title()),as_dict=True)
    if len(rows)!=1:fail()
    return dict(rows[0])

def _revision(row):
    return org._digest(["master-v1",*[row.get(k) for k in ("id","native_kind","code","label","abbreviation","notes","active","parent_id")]])

def _descendants(id,nodes=None):
    # Check every reachable active child, even below corrupt/disabled legacy rows.
    nodes=org.tree_nodes() if nodes is None else nodes;children={}
    for name,row in nodes.items():children.setdefault(row.get("parent_agency"),[]).append(name)
    pending=list(children.get(id,()));seen={id}
    while pending:
        name=pending.pop()
        if name in seen:continue
        seen.add(name)
        if org._enabled(nodes[name]):return True
        pending.extend(children.get(name,()))
    return False

def _usage(kind,id):
    groups=REF_TABLES.get("agency" if kind in ("agency","unit","department") else kind,())
    total=0
    for table,fields in groups:
        q="SELECT COUNT(*) FROM `tab"+table+"` WHERE "+" OR ".join("BINARY `"+f+"`=BINARY %s" for f in fields)
        total+=int(frappe.db.sql(q,tuple(id for _ in fields))[0][0])
    return total

def _present(row,detail=True,nodes=None):
    r=dict(row);kind=r["native_kind"].lower();active=bool(r["active"]);parent=r["parent_id"]
    agency=unit=parent_kind="";ancestry=r["label"];hierarchy_valid=True
    if kind in ("agency","unit","department"):
        node={"name":r["id"],"agency_name":r["label"],"catalog_kind":r["native_kind"],"parent_agency":parent,"active":r["active"]}
        try:
            path=org.lineage(node,nodes.get if nodes is not None else org._node,enabled=False)
            ancestry=" / ".join(x["agency_name"] for x in path)
            if len(path)>1:
                agency=path[0]["name"];parent_kind=org._kind(path[-2]).lower()
                unit=parent if parent_kind=="unit" else ""
        except org.Invalid:
            hierarchy_valid=False;ancestry=" / ".join(x for x in (r.get("grand_label"),r.get("parent_label"),r["label"]) if x)
    item={k:r[k] for k in ("id","code","label","abbreviation","notes","parent_id")}
    item.update(kind=kind,active=active,agency_id=agency,unit_id=unit,parent_kind=parent_kind,ancestry=ancestry,hierarchy_valid=hierarchy_valid,revision=_revision(r),can_edit=True,
                can_disable=not (active and kind in ("agency","unit") and _descendants(r["id"],nodes)))
    if detail and kind!="ethnicity":item["usage_count"]=_usage(kind,r["id"])
    return item

def list_items(kind="agency",agency_id="",unit_id="",status="all",search="",page=1,page_size=25,parent_id=""):
    try:page,size,_=domain.pagination(page,page_size)
    except domain.Invalid:fail()
    q,args=_query(kind,agency_id,unit_id,status,search,parent_id)
    rows,pager=query_page(frappe.db,q,args,page,size)
    nodes=org.tree_nodes() if kind in ("agency","unit","department") else None
    return dict(pager,has_previous=pager["page"]>1,items=[_present(r,nodes=nodes) for r in rows])

def _parent(kind,agency_id="",unit_id="",parent_id=None):
    agency_id=_id(agency_id);unit_id=_id(unit_id)
    if parent_id is not None:
        parent_id=_id(parent_id)
        if agency_id or unit_id:fail()
    else:parent_id=unit_id or agency_id
    if kind not in ("unit","department"):
        if parent_id:fail()
        return ""
    try:
        path=org.valid_path(parent_id,lock=True)
        org.need(org._kind(path[-1]) in ("Agency","Unit") and len(path)<=org.MAX_DEPTH,"invalid_hierarchy")
        if agency_id and path[0]["name"]!=agency_id:raise org.Invalid("invalid_hierarchy")
        if unit_id and org._kind(path[-1])!="Unit":raise org.Invalid("invalid_hierarchy")
        if not unit_id and agency_id and org._kind(path[-1])!="Agency":raise org.Invalid("invalid_hierarchy")
        return parent_id
    except org.Invalid:fail("inactive_parent")

def _uniqueness(kind,id,code,label,parent):
    # Same lock as import; all values including inactive/legacy checked, no rename guessing.
    table,cf,lf=_master(kind)
    rows=frappe.db.sql(f"SELECT name,{cf} AS code,{lf} AS label"+(",COALESCE(NULLIF(catalog_kind,''),'Agency') AS kind,COALESCE(parent_agency,'') AS parent FROM `tabConference Agency`" if table==org.AGENCY else f" FROM `tab{table}`")+" ORDER BY name LIMIT %s FOR UPDATE",(org.MAX_CATALOG+1,),as_dict=True)
    if len(rows)>org.MAX_CATALOG:fail()
    for r in rows:
        if r["name"]==id:continue
        if org.key(r["code"])==org.key(code):fail("duplicate_code")
        if (table!=org.AGENCY or r["kind"]==kind.title() and r["parent"]==parent) and org.key(r["label"])==org.key(label):fail("duplicate_name")

def _audit(actor,action,item,fields):
    from food_order_app.lunch_extensions.audit import write_audit
    write_audit(action=action,outcome="Succeeded",actor_zalo_user=actor.name,details={"catalog_kind":item["kind"],"catalog_id":item["id"],"changed_fields":sorted(fields),"_actor":person_names.actor(actor)})

def save(actor,body):
    req={"kind","code","label"};allowed=req|{"id","revision","abbreviation","notes","agency_id","unit_id","parent_id"}
    if type(body) is not dict or not req<=set(body)<=allowed:fail()
    kind=_kind(body["kind"]);id=_id(body.get("id",""));agency=_id(body.get("agency_id",""));unit=_id(body.get("unit_id",""));parent_id=_id(body["parent_id"]) if "parent_id" in body else None
    if parent_id is not None and (agency or unit):fail()
    try:code=org.code(body["code"]);label=org.clean(body["label"],maximum=80 if kind=="ethnicity" else 140,required=True);abbreviation=org.clean(body.get("abbreviation",""));notes=org.clean(body.get("notes",""),maximum=400)
    except org.Invalid:fail()
    if kind in ("position","ethnicity") and abbreviation:fail()
    org.lock_catalog()
    old=_row_by_id(kind,id) if id else None
    if old:
        if body.get("revision")!=_revision(old):fail("stale")
        # Existing parent retained exactly, even if historical parent is now inactive.
        if parent_id is not None:
            if code!=old["code"] or parent_id!=old["parent_id"]:fail("immutable")
        elif code!=old["code"] or agency!=_present(old,False)["agency_id"] or unit!=_present(old,False)["unit_id"]:fail("immutable")
        parent=old["parent_id"]
    else:
        if body.get("revision",""):fail()
        parent=_parent(kind,agency,unit,parent_id)
    _uniqueness(kind,id,code,label,parent)
    table,cf,lf=_master(kind);values={cf:code,lf:label,"notes":notes}
    if table==org.AGENCY:values.update(abbreviation=abbreviation)
    if old:
        changed=[k for k,v in (("label",label),("abbreviation",abbreviation),("notes",notes)) if old[k]!=v]
        if changed:frappe.db.set_value(table,id,values)
    else:
        values["active"]=1
        if table==org.AGENCY:values.update(catalog_kind=kind.title(),parent_agency=parent or None)
        doc=frappe.get_doc(dict(doctype=table,**values)).insert(ignore_permissions=True);id=doc.name;changed=list(values)
    item=_present(_row_by_id(kind,id))
    if changed:_audit(actor,"Cập nhật danh mục dùng chung" if old else "Thêm danh mục dùng chung",item,changed)
    return {"item":item,"created":not bool(old)}

def set_state(actor,body):
    if type(body) is not dict or set(body)!={"kind","id","revision","active"} or type(body["active"]) is not bool:fail()
    kind=_kind(body["kind"]);id=_id(body["id"]);org.lock_catalog();row=_row_by_id(kind,id)
    if body["revision"]!=_revision(row):fail("stale")
    active=body["active"]
    if bool(row["active"])!=active:
        item=_present(row,False)
        if active:
            # Even legacy inactive records cannot be activated with invalid or
            # conflicting codes/names; never repair raw history implicitly.
            try:
                code=org.code(row["code"]);label=org.clean(row["label"],maximum=80 if kind=="ethnicity" else 140,required=True)
                org.need(code==row["code"] and label==row["label"],"invalid")
            except org.Invalid:fail()
            _uniqueness(kind,id,code,label,row["parent_id"])
            if kind=="agency" and row["parent_id"]:fail("inactive_parent")
            if kind in ("unit","department"):
                if _parent(kind,parent_id=row["parent_id"])!=row["parent_id"]:fail("inactive_parent")
        elif kind in ("agency","unit") and _descendants(id):fail("active_descendants")
        frappe.db.set_value(_master(kind)[0],id,"active",int(active));item=_present(_row_by_id(kind,id));_audit(actor,"Thay đổi trạng thái danh mục dùng chung",item,["active"])
    else:item=_present(row)
    return {"item":item}

def export(kind,agency_id,unit_id,status,search,parent_id=""):
    if kind=="all" and (agency_id or unit_id or parent_id):fail()
    kinds=KINDS if kind=="all" else (_kind(kind),)
    wb=Workbook();wb.remove(wb.active);total=0
    for k in kinds:
        q,args=_query(k,agency_id,unit_id,status,search,parent_id)
        rows=frappe.db.sql(q+" LIMIT %s",args+(5001,),as_dict=True);total+=len(rows)
        if total>5000:fail("export_limit")
        sh=wb.create_sheet(LABELS[k]);headers=("Mã","Tên danh mục","Cấp cha","Tên viết tắt","Trạng thái","Ghi chú");sh.append(headers);sh.freeze_panes="A2"
        for r in rows:
            values=(r["code"],r["label"],org.node_label(r["parent_id"]) if r["parent_id"] else "",r["abbreviation"],"Đang sử dụng" if r["active"] else "Ngừng sử dụng",r["notes"])
            sh.append(values)
            for cell in sh[sh.max_row]:cell.data_type="s" # never formula-execute exported labels
    out=BytesIO();wb.save(out);return out.getvalue()
