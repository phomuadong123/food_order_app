"""Official single-event/single-meal workbook rendering. No DB or identity IO."""
from collections import Counter, defaultdict
from datetime import date, datetime
from io import BytesIO
from math import ceil
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

FONT="Times New Roman"
EVENT_STATES=("Attend","Absent","Substitute","Pending")
MEAL_STATES=("Registered","Declined","Pending","Unknown")
EVENT_LABELS=("Tham dự","Vắng","Đi thay","Chưa phản hồi")
MEAL_LABELS=("Đăng ký cơm","Không đăng ký","Chưa phản hồi","Cần đối soát")
BASIS="Nhóm khách mời hiện tại trong phạm vi được phép xem. Số liệu từng nhóm có thể trùng người, không cộng các dòng nhóm; tổng cộng đếm mỗi lời mời một lần."
UNASSIGNED="Không có nhóm hiện tại trong phạm vi xem"
TITLE_FMT="dd/mm/yyyy hh:mm"
DATE_FMT="dd/mm/yyyy"
MAX_ROWS=50000
MAX_GROUPS=200
WIDTHS=(9.63,33.38,46.25,17.75,16.38,15.13,49.5)

class ReportInvalid(ValueError):pass
def need(ok):
    if not ok:raise ReportInvalid("Dữ liệu báo cáo không hợp lệ, cần đối soát.")

def safe(value):
    if isinstance(value,str):
        need(len(value)<=32767 and not ILLEGAL_CHARACTERS_RE.search(value))
        return value
    if value is None or type(value) in (int,date,datetime):
        return value
    raise ReportInvalid("Dữ liệu báo cáo không hợp lệ, cần đối soát.")

def temporal(value, *, only_date=False):
    if value in (None,""):return None
    if isinstance(value,str):
        try:value=date.fromisoformat(value) if only_date else datetime.fromisoformat(value.replace(" ","T"))
        except ValueError:raise ReportInvalid("Thời gian báo cáo cần được đối soát.") from None
    if only_date and isinstance(value,datetime):value=value.date()
    need(type(value)is (date if only_date else datetime) and (only_date or value.tzinfo is None))
    return value

def _group_key(members):
    need(type(members)in (list,tuple) and len(members)<=MAX_GROUPS)
    items={}
    for pair in members:
        need(type(pair)in (list,tuple) and len(pair)==2 and all(type(v)is str and v for v in pair))
        key,label=pair;need(key not in items)
        items[key]=safe(label)
    return tuple(sorted(items.items(),key=lambda pair:(pair[1].casefold(),pair[0])))

def partition(rows,kind):
    need(type(rows)is list and len(rows)<=MAX_ROWS and kind in ("event","meal"))
    states=EVENT_STATES if kind=="event"else MEAL_STATES
    found=set();titles={};groups=defaultdict(list)
    for row in rows:
        need(type(row)is dict and type(row.get("invitation_id"))is str and row["invitation_id"] and row["invitation_id"]not in found)
        found.add(row["invitation_id"]);need(row.get("state")in states)
        group=_group_key(row.get("groups",()))
        for key,label in group:
            need(key not in titles or titles[key]==label);titles[key]=label
        groups[group].append(row)
    # Exact membership combination is a partition, not a primary-group guess.
    # This keeps the total additive even where historical current groups overlap.
    ordered=sorted(groups,key=lambda k:(not bool(k),len(k)>1,tuple((name.casefold(),ident)for ident,name in k)))
    labels={};result=[]
    for k in ordered:
        if not k:label=UNASSIGNED
        elif len(k)==1:label=k[0][1]
        else:label="Giao nhóm: "+" / ".join(x[1]for x in k)
        labels[label]=labels.get(label,0)+1
        if labels[label]>1:label=f"{label} (mục {labels[label]})"
        members=sorted(groups[k],key=lambda x:(str(x.get("display_name")or "").casefold(),x["invitation_id"]))
        result.append((label,members,dict(Counter(x["state"]for x in members))))
    need(sum(len(m)for _,m,_ in result)==len(rows))
    return result,dict(Counter(x["state"]for x in rows))

def summary_groups(rows):
    # Original current groups each retain their membership. The distinct
    # grand total is not the sum of overlapping group rows.
    groups=defaultdict(list);overlap=0
    for row in rows:
        keys=_group_key(row.get("groups",()))
        if len(keys)>1:overlap+=1
        for key in keys or (("",UNASSIGNED),):groups[key].append(row)
    result=[];labels={}
    for key,members in sorted(groups.items(),key=lambda x:(not bool(x[0][0]),x[0][1].casefold(),x[0][0])):
        label=key[1];labels[label]=labels.get(label,0)+1
        if labels[label]>1:label=f"{label} (mục {labels[label]})"
        result.append((label,members,dict(Counter(q["state"]for q in members))))
    return result,overlap

def _cell(sheet,r,c,v,*,bold=False,italic=False,center=False,border=False,fmt=None):
    cell=sheet.cell(r,c,safe(v))
    if isinstance(v,str):cell.data_type="s" # untrusted text cannot be a formula
    cell.font=Font(name=FONT,size=14,bold=bold,italic=italic,color="000000")
    cell.alignment=Alignment(horizontal="center" if center else "left",wrap_text=True)
    if border:
        edge=Side(style="thin",color="000000");cell.border=Border(left=edge,right=edge,top=edge,bottom=edge)
    if fmt and v is not None:cell.number_format=fmt
    return cell

def _merge(sheet,r,a,b,v,**kw):
    if a!=b:sheet.merge_cells(start_row=r,start_column=a,end_row=r,end_column=b)
    return _cell(sheet,r,a,v,**kw)

def _detail_height(values):
    lines=max(1,max(sum(max(1,ceil(len(line)/max(4,width-2))) for line in str(v or "").splitlines()or [""])
                    for v,width in zip(values,WIDTHS)))
    return None if lines==1 else min(409,15.75*lines+3)

def _detail_row(sheet,r,values,*,header=False):
    need(len(values)==7)
    for i,v in enumerate(values,1):
        cell=_cell(sheet,r,i,v,bold=header,center=header or i in (1,4,5,6,7),border=True)
        cell.alignment=Alignment(horizontal="center" if header or i in (1,4,5,6,7) else "left",vertical="center" if header else ("top" if i==3 else None),wrap_text=header or i in (2,3,5,6,7))
    sheet.row_dimensions[r].height=59.25 if header else _detail_height(values)

def _summary_row(sheet,r,label,values,*,header=False,total=False):
    need(len(values)==5)
    # The customer template uses black text, white cells, numeric summary
    # cells and wide name columns. Use A:B for arbitrary group labels.
    _merge(sheet,r,1,2,label,bold=header or total,center=header)
    for i,v in enumerate(values,3):_cell(sheet,r,i,v,bold=header or total,center=True)
    sheet.row_dimensions[r].height=39 if header else max(18,min(409,18*ceil(len(str(label))/39)+4))

def _subtitle(kind,meta):
    if kind=="event":
        start,end=temporal(meta.get("start")),temporal(meta.get("end"))
        parts=[x.strftime("%H:%M, %d/%m/%Y")for x in (start,end)if x is not None]
        when=" - ".join(parts)
    else:
        day=temporal(meta.get("meal_date"),only_date=True)
        when=" · ".join(v for v in (day.strftime("%d/%m/%Y")if day else "",meta.get("meal_period")or "")if v)
    location=meta.get("venue")or ""
    return " · ".join(x for x in (when,location)if x)

def _title(sheet,kind,variant,meta):
    title=("TỔNG HỢP XÁC NHẬN THAM DỰ" if variant=="summary"else "DANH SÁCH XÁC NHẬN THAM DỰ") if kind=="event"else ("TỔNG HỢP ĐĂNG KÝ CƠM HỘI NGHỊ" if variant=="summary"else "DANH SÁCH ĐĂNG KÝ CƠM HỘI NGHỊ")
    name=meta.get("title");need(type(name)is str and name)
    for r,x,italic,height in ((1,title,False,17.25),(2,name,False,17.25),(3,_subtitle(kind,meta),True,18)):
        _merge(sheet,r,1,6,x,bold=True,italic=italic,center=True)
        sheet.row_dimensions[r].height=height if len(x)<=115 else max(height,18*ceil(len(x)/115))

def _metadata(sheet,kind,meta,row):
    # Typed source metadata remains available below the original customer layout.
    if kind=="event":
        _merge(sheet,row,1,2,"Bắt đầu",bold=True);_cell(sheet,row,3,temporal(meta.get("start")),fmt=TITLE_FMT,center=True)
        _merge(sheet,row,4,5,"Kết thúc",bold=True);_merge(sheet,row,6,7,temporal(meta.get("end")),fmt=TITLE_FMT,center=True)
    else:
        _merge(sheet,row,1,2,"Ngày ăn",bold=True);_cell(sheet,row,3,temporal(meta.get("meal_date"),only_date=True),fmt=DATE_FMT,center=True)
        _merge(sheet,row,4,5,"Bữa ăn",bold=True);_merge(sheet,row,6,7,meta.get("meal_period")or "",center=True)
    row+=1
    _merge(sheet,row,1,2,"Địa điểm" if kind=="event"else "Địa điểm ăn",bold=True);_merge(sheet,row,3,7,meta.get("venue")or "");row+=1
    _merge(sheet,row,1,2,"Đơn vị tổ chức",bold=True);_merge(sheet,row,3,7,meta.get("organizer")or "");row+=1
    if kind=="meal":
        _merge(sheet,row,1,2,"Giờ bữa ăn",bold=True);_cell(sheet,row,3,temporal(meta.get("start")),fmt=TITLE_FMT,center=True)
        _merge(sheet,row,4,5,"Kết thúc bữa",bold=True);_merge(sheet,row,6,7,temporal(meta.get("end")),fmt=TITLE_FMT,center=True);row+=1
        _merge(sheet,row,1,2,"Sự kiện liên kết",bold=True);_merge(sheet,row,3,7,meta.get("event_title")or "Không liên kết sự kiện");row+=1
        _merge(sheet,row,1,2,"Bắt đầu hội nghị",bold=True);_cell(sheet,row,3,temporal(meta.get("conference_start")),fmt=TITLE_FMT,center=True)
        _merge(sheet,row,4,5,"Kết thúc hội nghị",bold=True);_merge(sheet,row,6,7,temporal(meta.get("conference_end")),fmt=TITLE_FMT,center=True);row+=1
    return row


def _compact_groups(sheet,kind,groups,states,labels):
    # Customer template B:C / D:E, three status lines per pair at rows 4–6.
    # Counts are actual integers; the reconciliation below retains every status.
    primary=3 if kind=="event" else 3
    row=4
    for offset in range(0,len(groups),2):
        for j,(label,_,count) in enumerate(groups[offset:offset+2]):
            col=2+j*2
            for k in range(primary):
                cell=_cell(sheet,row+k,col,f"{label} {labels[k]} có:")
                cell.alignment=Alignment(horizontal="left",wrap_text=True)
                _cell(sheet,row+k,col+1,count.get(states[k],0),center=True)
        row+=primary
    return max(7,row)+1

def build(kind,variant,meta,rows):
    need(kind in ("event","meal")and variant in ("summary","detail")and type(meta)is dict)
    groups,counts=partition(rows,kind)
    original_groups,overlap=summary_groups(rows)
    states,labels=(EVENT_STATES,EVENT_LABELS)if kind=="event"else(MEAL_STATES,MEAL_LABELS)
    state_display=dict(zip(states,labels))
    book=Workbook();sheet=book.active;sheet.title="Tổng hợp"if variant=="summary"else("Xác nhận"if kind=="event"else"Đăng ký cơm")
    for i,width in enumerate(WIDTHS,1):sheet.column_dimensions[get_column_letter(i)].width=width
    sheet.sheet_format.defaultRowHeight=15.75
    sheet.sheet_format.defaultColWidth=12.63
    _title(sheet,kind,variant,meta)
    row=_compact_groups(sheet,kind,original_groups,states,labels)
    if variant=="detail":
        heads=["STT","Họ tên","Chức vụ/đơn vị","Ban Chỉ đạo" if kind=="event" else "Vai trò","Tham dự/Vắng/Đi thay" if kind=="event"else"Đăng ký cơm","Lý do","Ghi chú"]
        _detail_row(sheet,row,heads,header=True);row+=1
        for section,(label,members,_) in enumerate(groups):
            # First section naturally follows the first summary group, like the original.
            # When overlapping groups are partitioned, identify the first section explicitly.
            if section or overlap or (original_groups and label!=original_groups[0][0]):
                if section:
                    for _ in range(6):
                        for col in range(1,8):_cell(sheet,row,col,None,border=True,center=col in (1,4,5,6,7))
                        row+=1
                for col in range(1,8):_cell(sheet,row,col,str(section+1)+"." if col==1 else label if col==2 else None,bold=col in (1,2),center=col in (1,4,5,6,7),border=True)
                sheet.row_dimensions[row].height=_detail_height([None,label,None,None,None,None,None]);row+=1
            for i,p in enumerate(members,1):
                orgs=list(dict.fromkeys(v for v in [p.get("position"),p.get("organization"),p.get("unit"),p.get("department")] if v))
                notes=[]
                if kind=="event" and p["state"]=="Substitute":
                    substitute=[v for v in (p.get("substitute_name"),p.get("substitute_organization"))if v]
                    if substitute:notes.append("Dự thay: "+" - ".join(substitute))
                if p.get("recorded_name_if_different"):notes.append("Tên khi mời: "+p["recorded_name_if_different"])
                if p.get("note"):notes.append(p["note"])
                vals=[i,p.get("display_name")or "", " / ".join(orgs),p.get("business_role")or "",state_display[p["state"]],p.get("reason")or "","; ".join(notes)]
                _detail_row(sheet,row,vals);row+=1
        if not groups:_merge(sheet,row,1,7,"Không có khách mời trong phạm vi báo cáo.");row+=1
        row+=2
    _merge(sheet,row,1,7,"TỔNG HỢP VÀ ĐỐI SOÁT",bold=True,center=True);row+=1
    _summary_row(sheet,row,"Nhóm khách mời",["Tổng số",*labels],header=True);row+=1
    for label,members,c in original_groups:
        _summary_row(sheet,row,label,[len(members),*[c.get(st,0)for st in states]]);row+=1
    _summary_row(sheet,row,"Tổng cộng (không trùng)",[len(rows),*[counts.get(st,0)for st in states]],total=True);row+=1
    _merge(sheet,row,1,2,"Khách thuộc từ hai nhóm",bold=True);_cell(sheet,row,3,overlap,center=True)
    _merge(sheet,row,4,7,"Số khách thuộc giao nhóm, đếm duy nhất.");row+=1
    _merge(sheet,row,1,7,BASIS,italic=True);sheet.row_dimensions[row].height=36;row+=1
    if kind=="meal":
        _merge(sheet,row,1,2,"Số suất đã chốt",bold=True);closed=meta.get("closed_count");need(closed is None or type(closed)is int and closed>=0)
        _cell(sheet,row,3,closed,center=True);_merge(sheet,row,4,7,"Theo danh sách chốt native, không đồng nhất với phục vụ thực tế.");row+=1
        if meta.get("start")is None:_merge(sheet,row,1,7,"Bữa độc lập chưa có giờ bữa cụ thể trong dữ liệu native; ngày và bữa được giữ đúng.",italic=True);row+=1
    _merge(sheet,row,1,7,"Phản hồi/đăng ký không phải điểm danh hay phục vụ thực tế. Cột Lý do, Vai trò, Ghi chú không có dữ liệu thì để trống.",italic=True);sheet.row_dimensions[row].height=32;row+=1
    row+=1
    _metadata(sheet,kind,meta,row)
    # Original workbook is not frozen, forced landscape, or footer-numbered.
    # Limit the print area to actual output, never trailing blank template cells.
    sheet.page_margins=PageMargins(left=.75,right=.75,top=1,bottom=1,header=.5,footer=.5)
    sheet.print_area=f"A1:G{sheet.max_row}"
    out=BytesIO();book.save(out);return out.getvalue()
