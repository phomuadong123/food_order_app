"""Verified OA follower snapshot intake, separate from all public page reads.

Only an independently configured provider adapter can fetch the official
follower pages; no provider endpoint or credentials are guessed here.
"""
import frappe

from .domain import Invalid, text


MAX_FOLLOWERS=100000
MAX_PAGES=2000


def collect_snapshot(fetch_page):
    """Collect a complete verified adapter snapshot, or fail without mutation.

    The adapter contract is {items:[{external_id,display_name}],next_cursor}.
    It must authenticate real provider responses separately; no API-success
    sample is treated as authority to fetch or use a real OA token.
    """
    collected={}
    seen=set()
    cursor=None
    for _ in range(MAX_PAGES):
        if cursor in seen:
            raise Invalid("Trang danh sách OA bị lặp.")
        seen.add(cursor)
        page=fetch_page(cursor)
        if not isinstance(page,dict) or set(page)!={"items","next_cursor"} or not isinstance(page["items"],list):
            raise Invalid("Danh sách OA không đầy đủ.")
        for item in page["items"]:
            if not isinstance(item,dict) or set(item)!={"external_id","display_name"}:
                raise Invalid("Thông tin tài khoản OA không hợp lệ.")
            external_id=text(item["external_id"],maximum=140,required=True)
            display_name=text(item["display_name"],maximum=140)
            if external_id in collected and collected[external_id]!=display_name:
                raise Invalid("Danh sách OA có dữ liệu mâu thuẫn.")
            collected[external_id]=display_name
            if len(collected)>MAX_FOLLOWERS:
                raise Invalid("Danh sách OA vượt giới hạn xử lý.")
        cursor=page["next_cursor"]
        if cursor is None:
            return collected
        if not isinstance(cursor,str) or not cursor or len(cursor)>512:
            raise Invalid("Thông tin phân trang OA không hợp lệ.")
    raise Invalid("Chưa nhận đủ danh sách OA.")


def reconciliation(snapshot,existing):
    """Pure reconciliation. Never grant roles/activation or change local metadata."""
    if not isinstance(snapshot,dict) or not isinstance(existing,dict):
        raise Invalid("Dữ liệu đối soát OA không hợp lệ.")
    add=[(key,snapshot[key]) for key in sorted(snapshot) if key not in existing]
    follow=[key for key in sorted(snapshot) if key in existing and not existing[key]]
    unfollow=[key for key in sorted(existing) if existing[key] and key not in snapshot]
    return add,follow,unfollow


def sync_authorized(fetch_page):
    """Protected system-admin operation with an explicitly injected adapter.

    Never call through a guest/Admin Zalo page, and do not use db_set to bypass
    the existing Zalo User Map role/status authorization or session revocation.
    """
    if frappe.session.user!="Administrator" and "System Manager" not in frappe.get_roles(frappe.session.user):
        frappe.throw("Chỉ quản trị hệ thống được đồng bộ danh sách OA.",frappe.PermissionError)
    snapshot=collect_snapshot(fetch_page)  # Fully validate before any DB write.
    rows=frappe.db.sql("""
        SELECT name,zalo_id,oa_follower FROM `tabZalo User Map`
        WHERE COALESCE(zalo_id,'')<>'' ORDER BY zalo_id,name LIMIT %s FOR UPDATE
    """,(MAX_FOLLOWERS+1,),as_dict=True)
    if len(rows)>MAX_FOLLOWERS or len({row.zalo_id for row in rows})!=len(rows):
        raise Invalid("Danh sách tài khoản cần được đối soát.")
    by_id={row.zalo_id:row for row in rows}
    add,follow,unfollow=reconciliation(snapshot,{key:bool(row.oa_follower) for key,row in by_id.items()})
    for key,name in add:
        frappe.get_doc({"doctype":"Zalo User Map","zalo_id":key,"full_name":name,"roles":"User",
                        "is_active":0,"oa_follower":1}).insert(ignore_permissions=True)
    for key in follow+unfollow:
        row=frappe.get_doc("Zalo User Map",by_id[key].name,for_update=True)
        row.oa_follower=int(key in snapshot)
        row.save(ignore_permissions=True)
    return {"added":len(add),"followed":len(follow),"unfollowed":len(unfollow),"total":len(snapshot)}
