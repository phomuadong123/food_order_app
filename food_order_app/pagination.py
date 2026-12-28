"""Exact scoped list paging. Query text is fixed by trusted callers, never clients."""

def page_window(total, page, size):
    total=max(0,int(total))
    size=int(size)
    last=max(1,(total+size-1)//size)
    page=max(1,min(int(page),last))
    return dict(page=page,page_size=size,total_records=total,total_pages=last,has_next=page<last)


def query_page(db, query, parameters, page, size):
    """Count the same authorized/filtered result grain before reading one page.

    The derived-table count preserves DISTINCT/UNION/joins. The database can
    discard the display ORDER BY for the aggregate; no extra unfiltered query
    and no whole collection is loaded into Python.
    """
    params=tuple(parameters)
    total=db.sql("SELECT COUNT(*) FROM ("+query+") AS vpt_page_count",params)[0][0]
    info=page_window(total,page,size)
    rows=db.sql(query+" LIMIT %s OFFSET %s",(*params,info["page_size"],(info["page"]-1)*info["page_size"]),as_dict=True) if info["total_records"] else []
    return rows,info
