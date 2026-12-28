"""R73 scoped SQL paging contract with real in-memory SQLite (not native MariaDB)."""
import sqlite3
import unittest
from food_order_app.pagination import query_page,page_window

class DB:
    def __init__(self):
        self.conn=sqlite3.connect(":memory:");self.conn.row_factory=sqlite3.Row;self.calls=[]
        self.conn.executescript("CREATE TABLE records(name TEXT,owner TEXT,starts TEXT, status TEXT);CREATE TABLE membership(record TEXT,actor TEXT)")
        self.conn.executemany("INSERT INTO records VALUES(?,?,?,?)",[(f"c{i:03}","own","2026-12-28","Open") for i in range(131)]+[("foreign","other","2027-01-01","Open"),("draft","own","2027-01-01","Draft")])
        self.conn.executemany("INSERT INTO membership VALUES(?,?)",[(f"c{i:03}","own") for i in range(131)]+[("c130","own"),("draft","own"),("foreign","other")]);self.conn.commit()
    def sql(self,statement,args,as_dict=False):
        self.calls.append((statement,args));rows=self.conn.execute(statement.replace("%s","?"),args).fetchall();return [dict(x) if as_dict else tuple(x) for x in rows]

class R73Pagination(unittest.TestCase):
    def setUp(self):self.db=DB()
    def tearDown(self):self.db.conn.close()
    def test_exact_scoped_count_union_distinct_not_truncated(self):
        query="""SELECT DISTINCT name,starts FROM records r JOIN membership m ON m.record=r.name WHERE m.actor=%s AND status<>%s
        UNION SELECT name,starts FROM records WHERE owner=%s AND status<>%s ORDER BY starts DESC,name"""
        params=("own","Draft","own","Draft")
        rows,info=query_page(self.db,query,params,99,20)
        self.assertEqual(info,dict(page=7,page_size=20,total_records=131,total_pages=7,has_next=False));self.assertEqual([r["name"] for r in rows],[f"c{i:03}" for i in range(120,131)])
        self.assertEqual(self.db.calls[0],("SELECT COUNT(*) FROM ("+query+") AS vpt_page_count",params));self.assertEqual(self.db.calls[1][1],(*params,20,120))
    def test_empty_total_no_row_fetch_and_page_one(self):
        rows,info=query_page(self.db,"SELECT name FROM records WHERE owner=%s",("nobody",),100,25)
        self.assertEqual(rows,[]);self.assertEqual(info,page_window(0,1,25));self.assertEqual(len(self.db.calls),1)
    def test_first_middle_last_no_overlap(self):
        query="SELECT name FROM records WHERE owner=%s AND status<>%s ORDER BY starts DESC,name";seen=[]
        for page in range(1,8):
            rows,info=query_page(self.db,query,("own","Draft"),page,20);seen.extend(r["name"] for r in rows);self.assertEqual(info["has_next"],page<7)
        self.assertEqual(seen,[f"c{i:03}" for i in range(131)])

if __name__=="__main__":unittest.main()
