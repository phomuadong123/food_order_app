import frappe

UNIT = "Văn phòng Tỉnh uỷ tỉnh Tuyên Quang"
TITLE = "Hệ thống quản lý hội nghị"
SHORT = "Đặt cơm hằng ngày"
COPYRIGHT_LINES = (
    "Bản quyền thuộc Văn phòng Tỉnh uỷ tỉnh Tuyên Quang",
    "Cung cấp bởi VNPT Tuyên Quang",
)


def vptutq_brand():
    logo = frappe.conf.get("vptutq_brand_logo") or ""
    header_logo = frappe.conf.get("vptutq_brand_header_logo")
    return {
        "unit": UNIT,
        "title": TITLE,
        "short": SHORT,
        "copyright_lines": COPYRIGHT_LINES,
        "logo": logo,
        "header_logo": header_logo if header_logo == "/files/vptutq-logo-tuyen-quang-824c934b-447.png" else logo,
    }


brand = vptutq_brand
