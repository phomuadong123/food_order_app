"""Additive business organisation catalogues; no identity or authority changes."""
from hashlib import sha256
from io import BytesIO
import json
import re
import unicodedata
from zipfile import ZipFile, BadZipFile
from xml.etree.ElementTree import ParseError

import frappe
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from food_order_app import dashboard_auth, person_names
from food_order_app.conference import access
from food_order_app.release_policy import production_origin
from food_order_app.vptutq_events import domain as d
from food_order_app.pagination import query_page

AGENCY = "Conference Agency"
TITLE = "VPTUTQ Job Title"
ETHNICITY = "VPTUTQ Ethnicity"
PROFILE = "VPTUTQ Guest Profile"
MAP = "Zalo User Map"
REFS = {"agency_id":"agency_ref", "unit_id":"unit_ref", "department_id":"department_ref", "position_id":"job_title_ref"}
LABELS = {"agency_id":"organization", "unit_id":"unit", "department_id":"department", "position_id":"position"}
FILTER_KEYS = (*REFS, "metadata_status")
MAX_CATALOG = 20000
MAX_DEPTH = 16
MAX_ROWS = 1000
MAX_FILE = 2000000
MAX_UNZIP = 16000000
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
SHEETS = (
    ("Cơ quan", "Agency", ("Mã cơ quan", "Tên cơ quan", "Tên viết tắt", "Ghi chú")),
    ("Đơn vị", "Unit", ("Mã cơ quan", "Mã đơn vị cha (nếu có)", "Mã đơn vị", "Tên đơn vị", "Tên viết tắt", "Ghi chú")),
    ("Phòng ban", "Department", ("Mã cơ quan", "Mã đơn vị (nếu có)", "Mã phòng ban", "Tên phòng ban", "Tên viết tắt", "Ghi chú")),
    ("Chức vụ", "Position", ("Mã chức vụ", "Tên chức vụ", "Ghi chú")),
    ("Dân tộc", "Ethnicity", ("Mã dân tộc", "Tên dân tộc", "Ghi chú")),
)

class Invalid(ValueError):
    """Fixed safe validation label; never include untrusted cell values."""

def need(condition, reason):
    if not condition:
        raise Invalid(reason)

def fail(message="Thông tin danh mục không hợp lệ."):
    access.no_store()
    frappe.flags.disable_traceback=True
    frappe.throw(message)

def clean(value, *, maximum=140, required=False):
    if value is None: value=""
    need(isinstance(value,str) and len(value)<=maximum*3,"invalid_text")
    need(not any(unicodedata.category(c).startswith("C") or c in "<>" for c in value),"invalid_text")
    out=" ".join(unicodedata.normalize("NFC",value).split())
    need(len(out)<=maximum and (not required or bool(out)),"invalid_text")
    return out

def code(value, *, optional=False):
    if value is None or value=="":
        need(optional,"invalid_code")
        return ""
    need(isinstance(value,str) and bool(CODE.fullmatch(value)),"invalid_code")
    return value

def key(value):
    return " ".join(unicodedata.normalize("NFC",value if isinstance(value,str) else "").split()).casefold()

def _digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf8")).hexdigest()

def row_dict(row):
    return dict(row) if row else {}

def _kind(row):
    return row.get("catalog_kind") or "Agency"

def _enabled(row):
    return row.get("active") in (1,True)

def _actor(*, admin=False, route=None, fields=()):
    access.no_store()
    req=getattr(frappe.local,"request",None)
    if not req or req.method!="GET" or req.headers.get("Origin") not in (None,production_origin()) or req.headers.get("Sec-Fetch-Site") not in (None,"same-origin","none"):
        dashboard_auth._deny()
    if route:
        if req.path!=f"/api/method/food_order_app.organization_catalog.{route}":dashboard_auth._deny()
        args=req.args.to_dict(flat=False)
        if not set(args)<=set(fields) or any(len(v)!=1 or not isinstance(v[0],str) for v in args.values()):dashboard_auth._deny()
    principal=dashboard_auth.current()
    if not principal or not dashboard_auth.csrf_value(principal,req):dashboard_auth._deny()
    if admin and access.role(principal.user)!="Admin":dashboard_auth._deny()
    return principal.user

def lock_catalog():
    # Same existing native row serializes imports and legacy agency writes.
    if not frappe.db.get_value("DocType",AGENCY,"name",for_update=True):fail()

def _node(name, *, lock=False):
    if not name:return {}
    row=frappe.db.get_value(AGENCY,name,("name","agency_code","agency_name","catalog_kind","parent_agency","active"),as_dict=True,for_update=lock)
    return row_dict(row) if row and row.get("name")==name else {}

def _title(name, *, lock=False):
    if not name:return {}
    row=frappe.db.get_value(TITLE,name,("name","position_code","position_name","active"),as_dict=True,for_update=lock)
    return row_dict(row) if row and row.get("name")==name else {}

def lineage(row, getter, *, enabled=True):
    """Exact immediate-parent links; return root→leaf, no inferred repairs."""
    chain=[];seen=set()
    while row:
        name=row.get("name");kind=_kind(row);parent=row.get("parent_agency") or ""
        need(isinstance(name,str) and bool(name) and name not in seen and len(chain)<=MAX_DEPTH,"invalid_hierarchy")
        need(kind in ("Agency","Unit","Department") and (not enabled or _enabled(row)),"invalid_hierarchy")
        if chain:need(kind in ("Agency","Unit"),"invalid_hierarchy")
        chain.append(row);seen.add(name)
        if kind=="Agency":
            need(not parent,"invalid_hierarchy");return list(reversed(chain))
        need(bool(parent),"invalid_hierarchy")
        row=getter(parent);need(row and row.get("name")==parent,"invalid_hierarchy")
    raise Invalid("invalid_hierarchy")


def valid_path(name, *, lock=False):
    row=_node(name,lock=lock)
    need(row,"inactive_or_unknown_catalogue")
    return lineage(row,lambda x:_node(x,lock=lock))


def valid_node(name, *, lock=False):
    return valid_path(name,lock=lock)[-1]


def tree_nodes():
    rows=frappe.db.sql("SELECT name,agency_code,agency_name,catalog_kind,parent_agency,active FROM `tabConference Agency` ORDER BY name LIMIT %s",(MAX_CATALOG+1,),as_dict=True)
    if len(rows)>MAX_CATALOG:fail("Danh mục vượt giới hạn đối soát.")
    return {r["name"]:dict(r) for r in rows}


def descendant_ids(nodes, ancestor, *, include_self=False, enabled=False, kinds=None):
    out=[]
    for name,row in nodes.items():
        if kinds and _kind(row) not in kinds:continue
        try:path=lineage(row,nodes.get,enabled=enabled)
        except Invalid:continue
        if ancestor in [x["name"] for x in path[:-1]] or include_self and name==ancestor:out.append(name)
    return sorted(out)


def exact_ids(column,ids):
    if not ids:return "1=0",()
    if len(ids)==1:return f"BINARY {column}=BINARY %s",(ids[0],)
    return f"BINARY {column} IN ("+",".join("BINARY %s" for _ in ids)+")",tuple(ids)

def organizer(name, *, lock=False):
    try:
        name=d.identifier(name)
        return valid_node(name,lock=lock)["agency_name"]
    except (Invalid,d.Invalid,KeyError):fail("Chọn cơ quan/đơn vị tổ chức trong danh mục đang hoạt động.")

def assignment(payload, *, lock=False, previous=None, clears=()):
    """Full explicit path; optional levels never infer membership/role."""
    need(isinstance(payload,dict) and set(payload)==set(REFS),"invalid_profile_catalogue")
    refs={}
    for k,v in payload.items():
        need(isinstance(v,str),"invalid_profile_catalogue")
        try:refs[k]=d.identifier(v) if v else ""
        except d.Invalid:raise Invalid("invalid_profile_catalogue") from None
    a,u,p,t=(refs[k] for k in REFS)
    rows={};old=(previous or {}).get("catalog") or {};hier=("agency_id","unit_id","department_id")
    same_hierarchy=bool(previous) and all(refs[k]==(old.get(k) or "") for k in hier)
    # A supplied Unit/Department determines the root exactly; never infer from legacy text.
    if not a and (u or p) and not same_hierarchy:
        path=valid_path(u or p,lock=lock)
        a=path[0]["name"];refs["agency_id"]=a
        same_hierarchy=bool(previous) and all(refs[k]==(old.get(k) or "") for k in hier)
    # Preserve an existing exact inactive/invalid historical path only when
    # the authenticated server-side preimage is unchanged. Never assign it
    # to another person or use it as a new parent for a changed path.
    retained=set()
    for k,expected in (("agency_id","Agency"),("unit_id","Unit"),("department_id","Department")):
        if refs[k]:
            if same_hierarchy:
                try:n=valid_node(refs[k],lock=lock);need(_kind(n)==expected,"invalid_hierarchy")
                except Invalid:retained.add(k);continue
            else:n=valid_node(refs[k],lock=lock);need(_kind(n)==expected,"invalid_hierarchy")
            rows[k]=n
    if not same_hierarchy:
        if u:need(valid_path(u,lock=lock)[0]["name"]==a,"invalid_hierarchy")
        if p:need(rows["department_id"].get("parent_agency")== (u or a),"invalid_hierarchy")
    if t:
        title=_title(t,lock=lock)
        if title and _enabled(title):rows["position_id"]=title
        elif previous and t==(old.get("position_id") or ""):retained.add("position_id")
        else:raise Invalid("inactive_or_unknown_catalogue")
    out={db:(refs[k] or None) for k,db in REFS.items()}
    out.update({LABELS[k]:((previous or {}).get(LABELS[k]) or "") if k in retained else ((rows[k].get("position_name" if k=="position_id" else "agency_name") or "") if k in rows else "") for k in REFS})
    need(isinstance(clears,(tuple,list)) and all(isinstance(k,str) and k in REFS and not refs[k] for k in clears) and len(set(clears))==len(clears),"invalid_profile_catalogue")
    if previous:
        old=previous.get("catalog") or {}
        for k in REFS:
            if refs[k] or old.get(k) or k in clears:continue
            legacy=previous.get(LABELS[k]) or ""
            if legacy and ((k in ("unit_id","department_id") and refs["agency_id"]!=old.get("agency_id","")) or (k=="department_id" and refs["unit_id"]!=old.get("unit_id",""))):
                raise Invalid("explicit_clear_required")
            out[LABELS[k]]=legacy
    return out

def unit_ancestors(name):
    if not name:return []
    try:
        path=lineage(_node(name),_node,enabled=False)
        need(_kind(path[-1])=="Unit","invalid_hierarchy")
        return [x["name"] for x in path if _kind(x)=="Unit"]
    except Invalid:return [name]


def public_bits(row, *, native=False):
    get=lambda field:person_names.get(row,field) or ""
    catalog={k:get(v) for k,v in REFS.items()}
    labels=dict(organization=get("agency_name") if native else get("organization"),unit=get("unit_name") if native else get("unit"),department=get("department_name") if native else get("department"),position=get("position"))
    return {**labels,"catalog":catalog,"catalog_unit_ancestors":unit_ancestors(catalog["unit_id"]),"catalog_state":{k:("catalog" if catalog[k] else "legacy" if labels[LABELS[k]] else "missing") for k in REFS}}

def organization_provenance(row, *, native=False):
    state=person_names.get(row,"catalog_state")
    agency=state.get("agency_id") if isinstance(state,dict) else public_bits(row,native=native)["catalog_state"]["agency_id"]
    return {"legacy":"Chưa phân loại (nhãn cũ)","catalog":"Theo danh mục","missing":""}.get(agency,"")


def snapshot_values(row, *, native=False):
    bits=public_bits(row,native=native)
    # Directory API already exposes catalog mapping; native stored records expose
    # the fixed fields individually. No client-supplied ID determines a role.
    mapped=person_names.get(row,"catalog")
    if isinstance(mapped,dict) and set(mapped)==set(REFS):
        bits["catalog"]={k:mapped[k] or "" for k in REFS}
    return {db:bits["catalog"][k] or None for k,db in REFS.items()} | ({"unit_name":bits["unit"],"department_name":bits["department"]} if native else {"unit":bits["unit"]})


def filters(agency_id="",unit_id="",department_id="",position_id="",metadata_status="all"):
    values={"agency_id":agency_id,"unit_id":unit_id,"department_id":department_id,"position_id":position_id}
    for k,v in values.items():
        if v in (None,""):values[k]=""
        else:
            try:values[k]=d.identifier(v)
            except d.Invalid:fail("Bộ lọc danh mục không hợp lệ.")
    if metadata_status not in ("all","missing","legacy"):fail("Bộ lọc danh mục không hợp lệ.")
    return values|{"metadata_status":metadata_status}

def filtered(f):
    return any(f.get(k) for k in REFS) or f.get("metadata_status","all")!="all"

def conditions(f, *, alias, native=False, current=False):
    # Only code-selected static aliases; user supplies data parameters.
    if alias not in ("p","eg","ci"):raise ValueError("invalid alias")
    terms=[];params=[]
    for k,db in REFS.items():
        if f.get(k):
            ids=[f[k]]
            if k=="unit_id":
                nodes=tree_nodes();ids=descendant_ids(nodes,f[k],include_self=True,kinds=("Unit",)) or ids
            clause,values=exact_ids(f"{alias}.{db}",ids);terms.append(clause);params.extend(values)
    if f.get("metadata_status","all")!="all":
        clauses=[]
        for k,db in REFS.items():
            label=("agency_name" if k=="agency_id" else "unit_name" if k=="unit_id" else "department_name" if k=="department_id" else "position") if native else LABELS[k]
            text=f"COALESCE({alias}.{label},'')"
            if current:
                lookup={"agency_id":"oa.agency_name","unit_id":"ou.agency_name","department_id":"od.agency_name","position_id":"j.position_name"}[k]
                text=f"COALESCE({lookup},p.{label},'')"
                if k in ("position_id","department_id"):
                    fallback="official_name" if k=="position_id" else "department"
                    text=f"CASE WHEN p.name IS NOT NULL THEN {text} ELSE COALESCE(u.{fallback},'') END"
            if f["metadata_status"]=="missing":clauses.append(f"LENGTH(TRIM({text}))=0")
            else:clauses.append(f"(LENGTH(COALESCE({alias}.{db},''))=0 AND LENGTH(TRIM({text}))>0)")
        terms.append("("+" OR ".join(clauses)+")")
    return terms,tuple(params)

def append_filters(f, *, alias, native=False, current=False):
    terms,params=conditions(f,alias=alias,native=native,current=current)
    return (" AND "+" AND ".join(terms) if terms else ""),params

def _options_path(kind, agency_id, unit_id):
    if kind in ("agency","position","ethnicity","organizer","parent"):
        need(not agency_id and not unit_id,"invalid_hierarchy");return ""
    agency=valid_node(agency_id);need(_kind(agency)=="Agency","invalid_hierarchy")
    if unit_id:
        path=valid_path(unit_id);need(_kind(path[-1])=="Unit" and path[0]["name"]==agency_id,"invalid_hierarchy")
        return unit_id
    return agency_id

@frappe.whitelist(allow_guest=True, methods=["GET"])
def options(kind="agency",agency_id="",unit_id="",search="",page=1,page_size=25):
    _actor(route="options",fields=("kind","agency_id","unit_id","search","page","page_size"))
    return _options(kind,agency_id,unit_id,search,page,page_size)

def _options(kind,agency_id,unit_id,search,page,page_size):
    if kind not in ("agency","unit","department","position","ethnicity","organizer","parent"):fail()
    try:
        page,size,_=d.pagination(page,page_size);needle=d.like_term(search)
        parent=_options_path(kind,agency_id,unit_id)
    except (Invalid,d.Invalid):fail("Bộ lọc danh mục không hợp lệ.")
    if kind=="ethnicity":
        q="""SELECT name AS id,ethnicity_code AS code,ethnicity_name AS label,'' AS parent_id,'Ethnicity' AS kind
            FROM `tabVPTUTQ Ethnicity` WHERE active=1 AND (ethnicity_name LIKE %s ESCAPE '!' OR ethnicity_code LIKE %s ESCAPE '!') ORDER BY ethnicity_name,name"""
        params=(needle,needle)
    elif kind=="position":
        q="""SELECT name AS id,position_code AS code,position_name AS label,'' AS parent_id,'Position' AS kind
            FROM `tabVPTUTQ Job Title` WHERE active=1 AND (position_name LIKE %s ESCAPE '!' OR position_code LIKE %s ESCAPE '!') ORDER BY position_name,name"""
        params=(needle,needle)
    else:
        nodes=tree_nodes();paths={}
        for name,row in nodes.items():
            try:path=lineage(row,nodes.get)
            except Invalid:continue
            k=_kind(row)
            if kind=="parent" and (k not in ("Agency","Unit") or len(path)>MAX_DEPTH):continue
            if kind not in ("parent","organizer") and k!=kind.title():continue
            if kind=="unit" and parent not in [x["name"] for x in path[:-1]]:continue
            if kind=="department" and row.get("parent_agency")!=parent:continue
            paths[name]=path
        clause,ids=exact_ids("n.name",sorted(paths))
        q="""SELECT n.name AS id,n.agency_code AS code,n.agency_name AS label,COALESCE(n.parent_agency,'') AS parent_id,
            COALESCE(NULLIF(n.catalog_kind,''),'Agency') AS kind FROM `tabConference Agency` n
            WHERE n.active=1 AND (n.agency_name LIKE %s ESCAPE '!' OR n.agency_code LIKE %s ESCAPE '!') AND """+clause+" ORDER BY n.agency_name,n.name"
        params=(needle,needle)+ids
    rows,pager=query_page(frappe.db,q,params,page,size)
    items=[]
    for row in rows:
        result=dict(row)
        if kind not in ("position","ethnicity"):
            path=paths.get(row["id"])
            if not path:fail("Danh mục đã thay đổi. Vui lòng tải lại.")
            result.update(path_label=" / ".join(x["agency_name"] for x in path),agency_id=path[0]["name"])
            if kind=="organizer":result["label"]=result["path_label"]
            if kind=="parent":result["kind"]=result["kind"].lower()
        items.append(result)
    return dict(pager,has_previous=pager["page"]>1,items=items)

def _xlsx_bytes():
    book=Workbook();book.remove(book.active)
    for title,kind,headers in SHEETS:
        sheet=book.create_sheet(title);sheet.append(headers);sheet.freeze_panes="A2"
        for col in sheet[1]:
            col.font=__import__("openpyxl.styles",fromlist=["Font"]).Font(bold=True)
            sheet.column_dimensions[col.column_letter].width=26
        # Header comments explain the format without adding imported example rows.
        comment=__import__("openpyxl.comments",fromlist=["Comment"]).Comment
        cap="Tối đa 1.000 dòng dữ liệu cho cả năm bảng mỗi tệp. Có thể nhập nhiều tệp lần lượt. Mã cơ quan, đơn vị và phòng ban dùng duy nhất trong một danh mục; mã chức vụ có danh mục riêng."
        samples={"Agency":{1:"Ví dụ mã cơ quan: CQ001."},"Unit":{1:"Mã cơ quan cha ví dụ CQ001 (đã có hoặc trong bảng Cơ quan).",2:"Mã đơn vị cha nếu có, có thể để trống mã cơ quan khi đã chọn đơn vị cha.",3:"Ví dụ mã đơn vị: DV001."},"Department":{1:"Mã cơ quan cha ví dụ CQ001.",2:"Mã đơn vị cha ví dụ DV001; để trống nếu phòng ban trực thuộc cơ quan.",3:"Ví dụ mã phòng ban: PB001."},"Position":{1:"Ví dụ mã chức vụ: CV001."},"Ethnicity":{1:"Mã dân tộc là văn bản, giữ số 0 đầu nếu có."}}
        for index,note in samples[kind].items():sheet.cell(1,index).comment=comment(note+" "+cap,"Hướng dẫn")
    output=BytesIO();book.save(output);return output.getvalue()

@frappe.whitelist(allow_guest=True, methods=["GET"])
def template():
    _actor(admin=True,route="template")
    frappe.response.update(filename="VPTUTQ_mau_danh_muc_dung_chung.xlsx",filecontent=_xlsx_bytes(),type="download")

def parse_workbook(raw):
    need(isinstance(raw,bytes) and 0<len(raw)<=MAX_FILE,"file_size")
    try:
        with ZipFile(BytesIO(raw)) as arc:
            infos=arc.infolist()
            need(len(infos)<=512 and len({i.filename for i in infos})==len(infos) and sum(i.file_size for i in infos)<=MAX_UNZIP,"archive_limit")
            need(not any(i.filename.startswith(("xl/externalLinks/","xl/queryTables/")) or i.filename.endswith(("vbaProject.bin","connections.xml")) for i in infos),"external_or_macro")
        book=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    except (OSError,BadZipFile,ValueError,KeyError,ParseError,InvalidFileException,UnicodeError,TypeError,RuntimeError) as exc:
        if isinstance(exc,Invalid):raise
        raise Invalid("invalid_excel") from None
    results=[]
    try:
        need(book.sheetnames in ([s[0] for s in SHEETS],[s[0] for s in SHEETS[:-1]]),"invalid_sheets")
        for tab,kind,headers in SHEETS[:len(book.sheetnames)]:
            sheet=book[tab]
            need(sheet.max_column is None or sheet.max_column<=len(headers),"unexpected_column")
            need(sheet.max_row is None or sheet.max_row<=MAX_ROWS+1,"row_limit")
            row_iter=sheet.iter_rows(min_row=1,max_col=len(headers))
            header=next(row_iter,())
            actual=tuple(c.value for c in header)
            old_unit_headers=headers[:1]+headers[2:]+(None,) if kind=="Unit" else ()
            legacy_unit=kind=="Unit" and actual==old_unit_headers
            need(actual==headers or legacy_unit,"invalid_headers")
            for line,cells in enumerate(row_iter,2):
                need(line<=MAX_ROWS+1,"row_limit")
                values=[c.value for c in cells]
                if not any(v is not None and v!="" for v in values):continue
                need(len(results)<MAX_ROWS,"row_limit")
                out={"sheet":tab,"row":line,"kind":kind,"code":"","label":"","reason":""}
                try:
                    need(not any(c.data_type=="f" for c in cells),"formula")
                    if kind=="Agency":a,u,c,n,ab,notes="","",*values
                    elif kind=="Unit":
                        if legacy_unit:a,c,n,ab,notes,blank=values;need(blank is None or blank=="","unexpected_column");u=""
                        else:a,u,c,n,ab,notes=values
                    elif kind=="Department":a,u,c,n,ab,notes=values
                    else:c,n,notes=values;a=u=ab=""
                    out.update(code=code(c),label=clean(n,maximum=80 if kind=="Ethnicity" else 140,required=True),agency_code=code(a,optional=kind in ("Agency","Position","Ethnicity") or bool(u)),unit_code=code(u,optional=True),abbreviation=clean(ab),notes=clean(notes,maximum=400))
                except Invalid as exc:out["reason"]=str(exc)
                results.append(out)
    except (OSError,BadZipFile,ValueError,KeyError,ParseError,InvalidFileException,UnicodeError,TypeError,RuntimeError) as exc:
        if isinstance(exc,Invalid):raise
        raise Invalid("invalid_excel") from None
    finally:book.close()
    need(bool(results),"empty_file")
    return results

def _catalog_snapshot(*, lock=False):
    tail=" FOR UPDATE" if lock else ""
    nodes=frappe.db.sql("SELECT name,agency_code,agency_name,abbreviation,active,notes,catalog_kind,parent_agency FROM `tabConference Agency` ORDER BY name LIMIT %s"+tail,(MAX_CATALOG+1,),as_dict=True)
    titles=frappe.db.sql("SELECT name,position_code,position_name,active,notes FROM `tabVPTUTQ Job Title` ORDER BY name LIMIT %s"+tail,(MAX_CATALOG+1,),as_dict=True)
    ethnicities=frappe.db.sql("SELECT name,ethnicity_code,ethnicity_name,active,notes FROM `tabVPTUTQ Ethnicity` ORDER BY name LIMIT %s"+tail,(MAX_CATALOG+1,),as_dict=True)
    if len(nodes)>MAX_CATALOG or len(titles)>MAX_CATALOG or len(ethnicities)>MAX_CATALOG:fail("Danh mục vượt giới hạn đối soát.")
    # Parent names resolve only exact existing links. No legacy text guessing.
    byid={n["name"]:n for n in nodes}
    existing=[]
    for n in nodes:
        parent=byid.get(n.get("parent_agency"));kind=_kind(n)
        try:path=lineage(n,byid.get,enabled=False)
        except Invalid:path=[]
        a=path[0] if path and kind!="Agency" else None
        u=parent if parent and _kind(parent)=="Unit" else None
        existing.append({"kind":kind,"code":n["agency_code"],"label":n["agency_name"],"active":bool(n.get("active")),"agency_code":a["agency_code"] if a else "","unit_code":u["agency_code"] if u else "","abbreviation":n.get("abbreviation") or "","notes":n.get("notes") or "","native_id":n["name"],"parent_native_id":n.get("parent_agency") or "","hierarchy_valid":bool(path),"depth":len(path)-1 if path else -1,"path_active":bool(path) and all(_enabled(x) for x in path),"path_codes":[x["agency_code"] for x in path]})
    for t in titles:existing.append({"kind":"Position","code":t["position_code"],"label":t["position_name"],"active":bool(t.get("active")),"agency_code":"","unit_code":"","abbreviation":"","notes":t.get("notes") or "","native_id":t["name"],"parent_native_id":""})
    for e in ethnicities:existing.append({"kind":"Ethnicity","code":e["ethnicity_code"],"label":e["ethnicity_name"],"active":bool(e.get("active")),"agency_code":"","unit_code":"","abbreviation":"","notes":e.get("notes") or "","native_id":e["name"],"parent_native_id":""})
    return existing

def plan(rows, existing):
    """Exact add-only preview. Parent rows may appear later; apply is topological."""
    comparison=("kind","code","label","agency_code","unit_code","abbreviation","notes")
    def space(row):return row["kind"].lower() if row["kind"] in ("Position","Ethnicity") else "agency"
    def idx(row):return (space(row),key(row["code"]))
    def lkey(row):return (space(row),row["kind"],key(row.get("unit_code") or row.get("agency_code") or ""),key(row["label"]))
    bycode={};bylabel={};ambiguous=set()
    for item in existing:
        current=idx(item)
        if current in bycode:ambiguous.add(current)
        bycode[current]=item;bylabel.setdefault(lkey(item),set()).add(current)
    pending={};result={};new=[];seen={}
    for i,raw in enumerate(rows):
        item=dict(raw);reason=item.pop("reason","")
        if reason:result[i]={**item,"status":"Invalid","reason":reason};continue
        current=idx(item)
        pending[i]=item
    while pending:
        progressed=False
        for i,item in list(pending.items()):
            current=idx(item);prev=bycode.get(current);status=reason="";path_codes=[]
            if current in ambiguous:status,reason="Conflict","ambiguous_existing_code"
            elif item["kind"] in ("Unit","Department"):
                parent_code=item.get("unit_code") or item.get("agency_code")
                parent_key=("agency",key(parent_code));parent=bycode.get(parent_key)
                if not parent and parent_key not in ambiguous and any(idx(other)==parent_key for j,other in pending.items() if j!=i):continue
                expected="Unit" if item.get("unit_code") else "Agency"
                if parent_key in ambiguous or not parent or parent.get("code")!=parent_code or parent.get("kind")!=expected or not parent.get("active") or not parent.get("hierarchy_valid",True) or not parent.get("path_active",True):
                    status,reason="Invalid","invalid_department_parent" if item["kind"]=="Department" and item.get("unit_code") else "unknown_or_inactive_agency"
                else:
                    root=parent["code"] if expected=="Agency" else parent.get("agency_code")
                    depth=parent.get("depth",0 if expected=="Agency" else 1)+1
                    path_codes=parent.get("path_codes") or ([root,parent["code"]] if expected=="Unit" else [root])
                    if not root or item.get("agency_code") not in ("",root) or depth>MAX_DEPTH or current==parent_key or any(("agency",key(c)) in ambiguous for c in path_codes):
                        status,reason="Invalid","invalid_department_parent" if item["kind"]=="Department" else "invalid_hierarchy"
                    else:item["agency_code"]=root
            if not status and current in seen:
                status,reason=("Duplicate","identical_duplicate") if all(item[k]==seen[current][k] for k in comparison) else ("Conflict","duplicate_code_conflict")
            if not status:
                if prev:
                    if all(prev.get(k)==item[k] for k in comparison) and prev.get("active"):status,reason="Unchanged","already_exists"
                    else:status,reason="Conflict","existing_code_differs"
                elif bylabel.get(lkey(item),set())-{current}:status,reason="Conflict","existing_name_other_code"
                else:
                    status,reason="New","new";new.append(dict(item))
                    bycode[current]=item|{"active":True,"hierarchy_valid":True,"path_active":True,"depth":depth if item["kind"] in ("Unit","Department") else 0,"path_codes":path_codes+[item["code"]] if item["kind"] in ("Unit","Department") else [item["code"]]}
                    bylabel.setdefault(lkey(item),set()).add(current)
            seen[current]=item;result[i]={**item,"status":status,"reason":reason,"parent_code":item.get("unit_code") or item.get("agency_code") or "","parent_path":" / ".join(path_codes) if status!="Invalid" and item["kind"] in ("Unit","Department") else ""}
            del pending[i];progressed=True
        if not progressed:
            for i,item in pending.items():result[i]={**item,"status":"Invalid","reason":"invalid_hierarchy"}
            break
    results=[result[i] for i in range(len(rows))]
    counts={x:sum(r["status"]==x for r in results) for x in ("New","Unchanged","Duplicate","Conflict","Invalid")}
    return {"rows":results,"counts":counts,"new":new,"valid":not(counts["Conflict"] or counts["Invalid"])}

def _import_request(*, apply=False):
    req=getattr(frappe.local,"request",None)
    fields={"dashboard_csrf"}|({"preview_digest"} if apply else set())
    if not req or req.method!="POST" or req.path!=f"/api/method/food_order_app.organization_catalog.{'apply_import' if apply else 'preview_import'}" or req.args or req.mimetype!="multipart/form-data" or type(req.content_length) is not int or not 0<req.content_length<=MAX_FILE+32768:dashboard_auth._deny()
    form=req.form.to_dict(flat=False);files=req.files.to_dict(flat=False)
    if set(form) not in (fields,fields|{"csrf_token"}) or set(files)!={"file"} or any(len(v)!=1 or not isinstance(v[0],str) for v in form.values()) or len(files["file"])!=1:dashboard_auth._deny()
    principal=dashboard_auth.require_post(form["dashboard_csrf"][0])
    if not principal or access.role(principal.user)!="Admin":dashboard_auth._deny()
    file=files["file"][0];name=file.filename or ""
    if not name.lower().endswith(".xlsx") or len(name)>180 or "/" in name or "\\" in name:fail("Hãy chọn tệp Excel .xlsx đúng mẫu.")
    raw=file.stream.read(MAX_FILE+1)
    try:rows=parse_workbook(raw)
    except Invalid:fail("Không đọc được tệp Excel đúng mẫu hoặc dữ liệu vượt giới hạn.")
    return principal.user,raw,rows,form.get("preview_digest",[None])[0]

def _preview(actor,raw,rows,existing):
    result=plan(rows,existing)
    digest=_digest(["org-import-v1",actor.name,sha256(raw).hexdigest(),existing,result])
    # Preview never returns existing internal IDs or any personal records.
    return result|{"preview_digest":digest}

@frappe.whitelist(allow_guest=True, methods=["POST"])
def preview_import():
    actor,raw,rows,_=_import_request()
    result=_preview(actor,raw,rows,_catalog_snapshot())
    return {k:v for k,v in result.items() if k!="new"}

@frappe.whitelist(allow_guest=True, methods=["POST"])
def apply_import():
    actor,raw,rows,digest=_import_request(apply=True)
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):fail()
    lock_catalog();existing=_catalog_snapshot(lock=True)
    result=_preview(actor,raw,rows,existing)
    if result["preview_digest"]!=digest or not result["valid"]:fail("Danh mục đã thay đổi hoặc có lỗi. Vui lòng xem lại trước khi nhập.")
    lookup={x["code"]:x["native_id"] for x in existing if x["kind"] not in ("Position","Ethnicity")}
    for item in result["new"]:
        if item["kind"]=="Position":
            frappe.get_doc(dict(doctype=TITLE,position_code=item["code"],position_name=item["label"],notes=item["notes"],active=1)).insert(ignore_permissions=True)
        elif item["kind"]=="Ethnicity":
            frappe.get_doc(dict(doctype=ETHNICITY,ethnicity_code=item["code"],ethnicity_name=item["label"],notes=item["notes"],active=1)).insert(ignore_permissions=True)
        else:
            parent=lookup.get(item["unit_code"] or item["agency_code"]) if item["kind"]!="Agency" else None
            if item["kind"]!="Agency" and not parent:fail()
            doc=frappe.get_doc(dict(doctype=AGENCY,agency_code=item["code"],agency_name=item["label"],abbreviation=item["abbreviation"],notes=item["notes"],active=1,catalog_kind=item["kind"],parent_agency=parent)).insert(ignore_permissions=True)
            lookup[item["code"]]=doc.name
    if result["new"]:
        from food_order_app.lunch_extensions.audit import write_audit
        write_audit(action="Nhập danh mục tổ chức",outcome="Succeeded",actor_zalo_user=actor.name,details={"counts":result["counts"],"import_digest":digest,"_actor":person_names.actor(actor)})
    return {"counts":result["counts"],"created":len(result["new"]),"preview_digest":digest}


def current_profile_bits(native,overlay):
    row=row_dict(overlay)
    if not overlay:
        row.update(position=person_names.get(native,"official_name") or "",department=person_names.get(native,"department") or "")
    inactive=set()
    for k,db in REFS.items():
        ref=row.get(db)
        if ref:
            current=_title(ref) if k=="position_id" else _node(ref)
            label=current.get("position_name" if k=="position_id" else "agency_name")
            if label:row[LABELS[k]]=label
            if k=="position_id":
                if not current or not _enabled(current):inactive.add(k)
            else:
                try:valid_node(ref)
                except Invalid:inactive.add(k)
    bits=public_bits(row)
    for k in inactive:bits["catalog_state"][k]="inactive"
    return bits


def node_label(name):
    node=_node(name);label=node.get("agency_name") or ""
    if not label:return ""
    try:return " / ".join(x["agency_name"] for x in lineage(node,_node,enabled=False))
    except Invalid:return label


def ethnicity_record(name, *, lock=False):
    if not name:return {}
    row=frappe.db.get_value(ETHNICITY,name,("name","ethnicity_code","ethnicity_name","active"),as_dict=True,for_update=lock)
    return row_dict(row) if row and row.get("name")==name else {}

@frappe.whitelist(allow_guest=True, methods=["GET"])
def manage_list(kind="agency",agency_id="",unit_id="",status="all",search="",page=1,page_size=25,parent_id=""):
    from food_order_app import organization_master as m
    _actor(admin=True,route="manage_list",fields=("kind","agency_id","unit_id","status","search","page","page_size","parent_id"))
    return m.list_items(kind,agency_id,unit_id,status,search,page,page_size,parent_id)

@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_item():
    from food_order_app import organization_master as m
    actor,body=m.post_request("save_item")
    return m.save(actor,body)

@frappe.whitelist(allow_guest=True, methods=["POST"])
def set_item_state():
    from food_order_app import organization_master as m
    actor,body=m.post_request("set_item_state")
    return m.set_state(actor,body)

@frappe.whitelist(allow_guest=True, methods=["GET"])
def manage_export(kind="agency",agency_id="",unit_id="",status="all",search="",parent_id=""):
    from food_order_app import organization_master as m
    _actor(admin=True,route="manage_export",fields=("kind","agency_id","unit_id","status","search","parent_id"))
    frappe.response.update(filename="VPTUTQ_danh_muc_dung_chung.xlsx",filecontent=m.export(kind,agency_id,unit_id,status,search,parent_id),type="download")
