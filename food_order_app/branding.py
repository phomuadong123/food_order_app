import frappe

UNIT = "Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
TITLE = "Hệ thống quản lý Bếp ăn"
SHORT = "Đặt cơm hằng ngày"
COPYRIGHT_LINES = (
    "© Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang",
    "Cung cấp bởi VNPT Tuyên Quang",
)


def vptutq_brand():
    return {
        "unit": UNIT,
        "title": TITLE,
        "short": SHORT,
        "copyright_lines": COPYRIGHT_LINES,
        "logo": frappe.conf.get("vptutq_brand_logo") or "",
    }


brand = vptutq_brand
