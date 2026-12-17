import frappe

UNIT = "Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
TITLE = "HỆ THỐNG QUẢN LÝ BẾP ĂN VĂN PHÒNG TỈNH UỶ TỈNH TUYÊN QUANG"
SHORT = "Bếp ăn Văn phòng Tỉnh uỷ"
COPYRIGHT = "Bản quyền và kỹ thuật: VNPT Tuyên Quang"


def vptutq_brand():
    return {
        "unit": UNIT,
        "title": TITLE,
        "short": SHORT,
        "copyright": COPYRIGHT,
        "logo": frappe.conf.get("vptutq_brand_logo") or "",
    }


brand = vptutq_brand
