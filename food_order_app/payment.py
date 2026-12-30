from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import time

import frappe

from food_order_app.release_policy import production_origin, strict_web_enabled
from food_order_app import payment_preview, person_names
from food_order_app.lunch_extensions.orders import _lock_wallets
import qrcode
import io
import base64
from frappe.utils import now, now_datetime, get_url
import requests
from food_order_app.api import call_zalo_api


def _verified_amount(amount):
    try:
        value = Decimal(str(amount))
        if value.is_finite() and value == value.to_integral_value() and Decimal(10000) <= value <= Decimal(100000000):
            return int(value)
    except (InvalidOperation, ValueError):
        pass
    frappe.throw("Số tiền phải là số nguyên từ 10.000 đến 100.000.000 đồng.")


def _verified_finance_available():
    if not production_origin() or frappe.conf.get("vptutq_payments_enabled") is not True:
        frappe.throw("Chức năng nạp tiền chưa được bật.", frappe.PermissionError)
    if not all(str(frappe.conf.get(key) or "").strip() for key in
               ("vptutq_bank_name", "vptutq_bank_account", "vptutq_bank_holder")):
        frappe.throw("Chưa có thông tin tài khoản nhận tiền.", frappe.PermissionError)


def _verified_payment_id(supplied, *, mutation=False):
    from food_order_app.verified_web import derive_id

    return derive_id("payment", supplied=supplied, mutation=mutation)



def _preview_owner(zalo_id):
    if not strict_web_enabled():
        frappe.throw("Chức năng nạp tiền chưa sẵn sàng.", frappe.PermissionError)
    verified_id = _verified_payment_id(zalo_id, mutation=True)
    # The verified mutation already holds the mapped actor row lock. Keep
    # the lookup current under repeatable-read and serialize same-owner confirms.
    user = frappe.db.get_value("Zalo User Map", {"zalo_id": verified_id},
                               ["name", "full_name", "real_name"], as_dict=True, for_update=True)
    if not user or not user.name:
        frappe.throw("Không xác định được tài khoản.", frappe.PermissionError)
    return user


def _quote_site():
    return getattr(frappe.local, "site", "")


def _preview_secret():
    return frappe.conf.get("vptutq_payment_preview_secret")


def _bank_fields():
    return {field: str(frappe.conf.get(key) or "").strip() for field,key in (
        ("bank", "vptutq_bank_name"), ("account_number", "vptutq_bank_account"),
        ("account_name", "vptutq_bank_holder"))}


def _bank_info_text(bank):
    return (f"Ngân hàng: {bank['bank']}\nSố tài khoản: {bank['account_number']}\n"
            f"Tên: {bank['account_name']}\nNội dung: {bank['content']}")


def _qr_for_quote(amount, bank):
    # Preserve the installed transfer payload format; bank interoperability
    # is a separate owner-authorized acceptance gate, not verified here.
    qr_data = (f"BANK:{bank['bank']};ACC:{bank['account_number']};"
               f"AMOUNT:{amount};CONTENT:{bank['content']}")
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(qr_data)
    qr.make(fit=True)
    image = qr.make_image(fill='black', back_color='white')
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def _preview_invalid():
    return {"success": False, "code": "preview_invalid",
            "message": "Phiếu xem trước không hợp lệ. Vui lòng kiểm tra lại tài khoản."}


def _preview_expired(quote):
    return {"success": False, "code": "preview_expired", "amount": quote["amount"],
            "reference": quote["reference"],
            "message": "Phiếu xem trước đã hết hạn. Nếu đã chuyển khoản, liên hệ quản trị viên bằng mã tham chiếu; không chuyển lại tiền."}


def _preview_conflict(quote):
    # Only the authenticated actor's signed quote, never the conflicting row.
    return {"success": False, "code": "preview_conflict", "amount":quote["amount"],
            "reference":quote["reference"],
            "message": "Thông tin yêu cầu chưa đối soát được. Vui lòng liên hệ quản trị viên."}


def _quote_from_token(user, token):
    return payment_preview.verify(_preview_secret(), token, site=_quote_site(), owner=user.name)


def _existing_preview_request(user, quote):
    row = frappe.db.get_value(
        "Payment Request", {"preview_id": quote["reference"]},
        ["name", "user", "amount", "status", "bank_info"], as_dict=True, for_update=True)
    if not row:
        return None
    # For a completed approval the existing business flow permits the manager
    # to correct the processed amount; the original quote is still immutable.
    if (row.user != user.name or row.status not in ("Pending", "Approved", "Rejected")
            or row.bank_info != _bank_info_text(quote["bank"])
            or (row.status != "Approved" and row.amount != quote["amount"])):
        return _preview_conflict(quote)
    result = {"success": True, "payment_request": row.name, "status": row.status,
              "amount": quote["amount"], "reference": quote["reference"], "replayed": True}
    if row.status == "Approved":
        result["processed_amount"] = row.amount
    return result


def _preview_has_expired(quote):
    now_epoch = int(time.time())
    return now_epoch < quote["iat"] or now_epoch >= quote["exp"]


@frappe.whitelist(allow_guest=True, methods=["POST"])
def preview_payment_request(amount, zalo_id=None):
    user = _preview_owner(zalo_id)
    _verified_finance_available()
    amount = _verified_amount(amount)
    try:
        token, quote = payment_preview.issue(
            _preview_secret(), site=_quote_site(), owner=user.name, amount=amount,
            bank_fields=_bank_fields(), issued_at=int(time.time()))
        return {"success": True, "preview_token": token, "amount": amount,
                "reference": quote["reference"], "expires_at": quote["expires_at"],
                "qr_code": _qr_for_quote(amount,quote["bank"]), "bank_info": _bank_info_text(quote["bank"])}
    except payment_preview.InvalidPreview:
        return {"success": False, "message": "Chức năng xem trước phiếu nạp tiền chưa sẵn sàng."}
    except Exception as exc:
        frappe.logger("payment_preview").error("Preview unavailable: %s", type(exc).__name__)
        return {"success": False, "message": "Không tạo được phiếu xem trước. Vui lòng thử lại."}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def read_payment_preview(preview_token=None, zalo_id=None):
    user = _preview_owner(zalo_id)
    try:
        quote = _quote_from_token(user, preview_token)
    except payment_preview.InvalidPreview:
        return _preview_invalid()
    try:
        existing = _existing_preview_request(user, quote)
        if existing is not None:
            return existing
        if _preview_has_expired(quote):
            return _preview_expired(quote)
        return {"success": True, "status":"Preview", "amount":quote["amount"],
                "reference":quote["reference"], "expires_at":quote["expires_at"]}
    except Exception as exc:
        frappe.logger("payment_preview").error("Readback failed: %s", type(exc).__name__)
        return {"success":False, "code":"submit_uncertain",
                "message":"Chưa kiểm tra được yêu cầu. Vui lòng thử lại chính phiếu này."}


def _enqueue_payment_review(full_name, amount):
    if frappe.conf.get("vptutq_payment_notification_transport") == "zalo":
        message = (
            f"Yêu cầu nạp tiền mới từ {full_name} - Số tiền: {amount} VNĐ.\n"
            "Vui lòng kiểm tra và duyệt yêu cầu tại link!\n"
            f"{get_url()}/api/method/food_order_app.api.payment_request"
        )
        frappe.enqueue("food_order_app.payment.notify_admins_by_zalo", queue="short",
                       enqueue_after_commit=True, message=message)


def _confirm_payment_preview(amount, zalo_id, preview_token):
    user = _preview_owner(zalo_id)
    try:
        quote = _quote_from_token(user, preview_token)
    except payment_preview.InvalidPreview:
        return _preview_invalid()
    if amount is not None and amount != "":
        if _verified_amount(amount) != quote["amount"]:
            return _preview_invalid()
    try:
        existing = _existing_preview_request(user, quote)
        if existing is not None:
            return existing
        if _preview_has_expired(quote):
            return _preview_expired(quote)
        _verified_finance_available()
        # First valid confirmation only. The owner row is locked and the
        # nullable UNIQUE preview_id is the durable, database-enforced
        # idempotency key even when a request is renamed or the cache restarts.
        payment = frappe.get_doc({
            "doctype":"Payment Request", "user":user.name, "full_name":user.full_name,
            "amount":quote["amount"], "status":"Pending", "preview_id":quote["reference"],
            "bank_info":_bank_info_text(quote["bank"]), "qr_code":_qr_for_quote(quote["amount"],quote["bank"]),
        }).insert(ignore_permissions=True)
        from food_order_app import secure_oa
        if secure_oa.required(getattr(frappe,"conf",{})):
            from food_order_app.secure_oa_payment import queue_review
            queue_review(payment.name)
        else:
            _enqueue_payment_review(person_names.value(user), quote["amount"])
        return {"success": True, "payment_request":payment.name, "status":"Pending",
                "amount":quote["amount"], "reference":quote["reference"], "replayed":False}
    except frappe.PermissionError:
        frappe.db.rollback()
        return {"success":False, "message":"Chức năng nạp tiền chưa được bật."}
    except Exception as exc:
        # If a concurrent UNIQUE insertion or another write fails, do not
        # create a different reference. Retry the same signed token/readback.
        frappe.db.rollback()
        frappe.logger("payment_preview").error("Confirmation failed: %s", type(exc).__name__)
        return {"success":False, "code":"submit_uncertain",
                "message":"Chưa xác nhận được yêu cầu. Vui lòng kiểm tra lại chính phiếu này."}


@frappe.whitelist(allow_guest=True)
def create_payment_request(amount=None, zalo_id=None, preview_token=None):
    """Verified VPTUTQ confirms an issued quote; legacy callers remain scoped."""
    if strict_web_enabled():
        return _confirm_payment_preview(amount, zalo_id, preview_token)

    zalo_id = _verified_payment_id(zalo_id, mutation=True)
    verified = strict_web_enabled()
    if verified:
        _verified_finance_available()
        amount = _verified_amount(amount)
    if not amount or float(amount) <= 0:
        frappe.throw("Số tiền không hợp lệ")

    user_data = frappe.db.get_value(
        "Zalo User Map", 
        {"zalo_id": zalo_id}, 
        ["name", "full_name", "real_name"],
        as_dict=True           
    )

    if not user_data:
        return {"success": False, "message": "Người dùng không tồn tại"}

    # Truy cập giá trị
    name = user_data.name
    full_name = user_data.full_name

    bank_info = {
        "bank": frappe.conf.get("vptutq_bank_name") or "Ngân hàng mô phỏng",
        "account_number": frappe.conf.get("vptutq_bank_account") or "DEMO",
        "account_name": frappe.conf.get("vptutq_bank_holder") or "TÀI KHOẢN DEMO",
        "content": f"Nap tien cho user {full_name} vào thoi gian: {now()}"
    }

    # Tạo QR code cho chuyển khoản
    qr_data = f"BANK:{bank_info['bank']};ACC:{bank_info['account_number']};AMOUNT:{amount};CONTENT:{bank_info['content']}"
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(qr_data)
    qr.make(fit=True)
    img = qr.make_image(fill='black', back_color='white')
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    qr_base64 = base64.b64encode(buffer.getvalue()).decode()

    # Tạo Payment Request
    pr = frappe.get_doc({
        "doctype": "Payment Request",
        "user": name,
        "full_name": full_name,
        "amount": amount,
        "status": "Pending",
        "bank_info": f"Ngân hàng: {bank_info['bank']}\nSố tài khoản: {bank_info['account_number']}\nTên: {bank_info['account_name']}\nNội dung: {bank_info['content']}",
        "qr_code": f"data:image/png;base64,{qr_base64}"
    })
    pr.insert(ignore_permissions=True)

    # Gửi thông báo Zalo đến admin
    message = (
            f"Yêu cầu nạp tiền mới từ {person_names.value(user_data)} - Số tiền: {amount} VNĐ.\n"
            f"Vui lòng kiểm tra và duyệt yêu cầu tại link!\n"
            f"{get_url()}/api/method/food_order_app.api.payment_request"
        )
    from food_order_app import secure_oa
    if secure_oa.required(getattr(frappe,"conf",{})):
        from food_order_app.secure_oa_payment import queue_review
        queue_review(pr.name)
    elif verified:
        if frappe.conf.get("vptutq_payment_notification_transport") == "zalo":
            frappe.enqueue("food_order_app.payment.notify_admins_by_zalo", queue="short",
                           enqueue_after_commit=True, message=message)
    else:
        notify_admins_by_zalo(message)
    return {
        "success": True,
        "payment_request": pr.name,
        "qr_code": pr.qr_code,
        "bank_info": pr.bank_info
    }


def direct_message_payload(user_id, message_text):
    return {"recipient": {"user_id": user_id}, "message": {"text": message_text}}


def send_zalo_message(user_id, message_text, *, timeout=None):
    from food_order_app import secure_oa
    if secure_oa.required(frappe.conf):return None
    try:
        # Newly linked OA/App IDs must use the verified event adapter;
        # raw legacy destinations cannot safely address those identities.
        from food_order_app.vptutq_events.oa_identity import legacy_allowed
        if not legacy_allowed(user_id):
            frappe.log_error(title="Zalo notification held",message="Verified event identity requires the scoped OA transport.")
            return None
        config = frappe.get_all(
            "Zalo Config",
            fields=["name", "app_id", "secret_key", "refresh_token", "access_token"],
            limit=1
        )
       
        if not config:
            frappe.throw("Missing Zalo Config")

        config = config[0]
        access_token = (config.get("access_token") or "").strip()
        url = "https://openapi.zalo.me/v2.0/oa/message"

        headers = {
            "access_token": access_token,
            "Content-Type": "application/json"
        }

        payload = direct_message_payload(user_id, message_text)

        response = requests.post(url, json=payload, headers=headers, timeout=timeout)
        result = response.json()

        return result

    except Exception as e:
        frappe.log_error(
            title="Zalo Send Message Error",
            message=frappe.get_traceback()
        )
        return {"error": str(e)}


def notify_admins_by_zalo(message):
    """Gửi tin nhắn Zalo OA cho tất cả admin trong Zalo User Map."""
    from food_order_app.release_policy import isolated_demo
    from food_order_app import secure_oa
    if secure_oa.required(frappe.conf):return {"success":False,"sent":0,"reason":"scoped_payment_notice_required"}

    if isolated_demo() or (strict_web_enabled() and
                           (not production_origin() or frappe.conf.get("vptutq_payment_notification_transport") != "zalo")):
        return {"success": False}
    try:
        admins = frappe.get_all(
            "Zalo User Map",
            filters={"roles": "Admin", "is_active": 1, "oa_follower": 1},
            fields=["zalo_id"]
        )

        if not admins:
            return {"success": False, "message": "Không tìm thấy admin nào."}

        sent = 0
        for admin in admins:
            if admin.zalo_id:
                if send_zalo_message(admin.zalo_id, message):
                    sent += 1

        return {
            "success": True,
            "sent": sent,
            "total": len(admins)
        }
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "notify_admins_by_zalo Error")
        return {"success": False, "message": str(e)}


# =========================
# GET PAYMENT REQUESTS (for admin approval)
# =========================

@frappe.whitelist(allow_guest=True)
def get_payment_requests(zalo_id=None, from_date=None, to_date=None, limit=20, offset=0, isAdmin=False):
    zalo_id = _verified_payment_id(zalo_id)
    verified = strict_web_enabled()
    try:
        if not zalo_id:
            return {"success": False, "message": "Zalo ID là bắt buộc"}
        
        limit = min(100, max(1, frappe.utils.cint(limit)))
        offset = max(0, frappe.utils.cint(offset))

        user_data = get_zalo_user_data(zalo_id)
        if not user_data:
            frappe.throw("Người dùng chưa đăng ký.", frappe.PermissionError)

        # Xử lý điều kiện lọc SQL
        conditions = []
        params = []
        clauses = []

        isAdmin = user_data.roles == "Admin" if verified else str(isAdmin).lower() in ["1", "true"]
        if not isAdmin:
            clauses.append("p.user = %s")
            params.append(user_data.name)

        # Date pickers mean whole business days, including fractions of the
        # final second stored in MariaDB DATETIME(6).
        try:
            if from_date:
                start_day = date.fromisoformat(str(from_date))
                conditions.append("p.creation >= %s")
                params.append(start_day.isoformat() + " 00:00:00")
            if to_date:
                end_day = date.fromisoformat(str(to_date)) + timedelta(days=1)
                conditions.append("p.creation < %s")
                params.append(end_day.isoformat() + " 00:00:00")
        except (ValueError, OverflowError):
            return {"success": False, "message": "Ngày tìm kiếm không hợp lệ."}

        clauses.extend(conditions)
        where_clause = " WHERE " + " AND ".join(clauses) if clauses else ""

        # Truy vấn dữ liệu
        query = f"""
            SELECT p.name,p.user,p.full_name,p.amount,p.status,p.qr_code,p.bank_info,p.transaction_id,p.notes,p.creation,
                p.preview_id AS reference,p.approved_at,
                CASE WHEN u.name IS NULL THEN CONCAT('Tên ghi nhận trước đây: ',p.full_name) ELSE {person_names.sql_display("u")} END AS display_name,
                CASE WHEN u.name IS NULL THEN 'historical' ELSE {person_names.sql_source("u")} END AS name_source,
                CASE WHEN p.approved_at IS NOT NULL THEN {person_names.sql_display("approver",unknown=person_names.UNKNOWN_ACTOR)} ELSE NULL END AS processor_name,
                CASE WHEN p.approved_at IS NOT NULL THEN {person_names.sql_source("approver")} ELSE 'unknown' END AS processor_name_source
            FROM `tabPayment Request` p
            LEFT JOIN `tabZalo User Map` u ON u.name=p.user
            LEFT JOIN `tabZalo User Map` approver ON approver.name=p.approved_by
            {where_clause}
            ORDER BY p.creation DESC, p.name DESC
            LIMIT %s OFFSET %s
        """

        # Thêm limit và offset vào params
        data_params = params + [limit, offset]
        requests = frappe.db.sql(query, tuple(data_params), as_dict=True)
        for row in requests:
            if row.get("approved_at"):
                # A current joined profile is not the name recorded then.
                processor=person_names.audit_name(None,linked=True,current_name=row.get("processor_name"),
                    current_source=row.get("processor_name_source"))
                row.update(processor_name=processor["actor_name"],processor_name_source=processor["actor_name_source"],
                    processor_name_as_of=processor["actor_name_as_of"])

        # Đếm tổng số để phân trang
        count_query = f"SELECT COUNT(*) FROM `tabPayment Request` p {where_clause}"
        total_count = frappe.db.sql(count_query, tuple(params))[0][0]

        return {
            "success": True,
            "data": requests,
            "total_count": total_count,
            "user_info": dict(user_data,**person_names.fields(user_data))
        }
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "get_payment_requests_error")
        return {"success": False, "message": str(e)}


# =========================
# APPROVE/REJECT PAYMENT REQUEST (for admin)
# =========================

@frappe.whitelist(allow_guest=True)
def approve_payment_request(payment_request_id, zalo_id=None, action=None, notes="", price=None):
    """
    Approve or reject a payment request (admin only)
    action: 'Approved' or 'Rejected'
    """
    zalo_id = _verified_payment_id(zalo_id, mutation=True)
    verified = strict_web_enabled()
    if verified:
        _verified_finance_available()
    try:
        if not zalo_id:
            return {"success": False, "message": "Zalo ID is required"}
        
        if not payment_request_id or action not in ["Approved", "Rejected"]:
            return {"success": False, "message": "Invalid parameters"}
        
        # Verify user is admin
        admin_config = frappe.db.get_value("Zalo User Map", {"zalo_id": zalo_id}, "roles")
        
        if admin_config != "Admin":
            frappe.throw("You do not have permission to approve payments", frappe.PermissionError)
        
        # Get current user info
        current_user = get_zalo_user_data(zalo_id)
        if not current_user:
            frappe.throw("You do not have permission to approve payments", frappe.PermissionError)
        
        # Update payment request
        payment_req = frappe.get_doc("Payment Request", payment_request_id, for_update=True)
        if payment_req.status != "Pending":
            return {"success": False, "message": "Yêu cầu này đã được xử lý."}
        if getattr(payment_req, "transaction_id", None):
            return {"success": False, "message": "Yêu cầu đã có giao dịch. Vui lòng đối soát trước khi xử lý."}
        if action == "Approved" and not frappe.db.exists("Lunch Wallet", {"zalo_user": payment_req.user}):
            return {"success": False, "message": "Không tìm thấy ví của người yêu cầu."}
        if action == "Approved":
            value = price if price not in (None, "") else payment_req.amount
            amount = _verified_amount(value) if verified else float(value)
            # Serialize all wallet-affecting operations before inserting a
            # ledger row, while holding the existing Payment Request lock.
            _lock_wallets([payment_req.user])
            payment_req.amount = amount
        payment_req.status = action
        payment_req.approved_by = current_user.name
        payment_req.approved_at = now_datetime()
        payment_req.notes = notes

        # If approved, add deposit transaction in the same transaction while
        # still holding the request and wallet locks. Keep its exact reference
        # on the approved request; never infer links for historical rows.
        if action == "Approved":
            user_name = payment_req.user
            amount = payment_req.amount
            
            # The locked, validated wallet is updated by the normal
            # Transaction.after_insert hook in this same transaction.
            transaction = frappe.get_doc({
                "doctype": "Transaction",
                "zalo_user": user_name,
                "type": "Deposit",
                "amount": amount,
                "description": f"Nạp tiền được duyệt bởi {person_names.value(current_user)} - Payment Request: {payment_request_id}",
                "date": now_datetime()
            }).insert(ignore_permissions=True)
            if not transaction.name:
                frappe.throw("Không xác định được mã giao dịch nạp tiền.")
            payment_req.transaction_id = transaction.name

        # Persist the decision and deposit link together. The existing rollback
        # path covers both wallet/ledger and request if either write fails.
        payment_req.save(ignore_permissions=True)
        return {
            "success": True,
            "message": "Đã duyệt yêu cầu nạp tiền." if action == "Approved" else "Đã từ chối yêu cầu nạp tiền."
        }
    except frappe.PermissionError:
        frappe.db.rollback()
        return {"success": False, "message": "Bạn không có quyền duyệt yêu cầu nạp tiền."}
    except Exception:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "Approve payment request")
        return {"success": False, "message": "Không thể xử lý yêu cầu nạp tiền."}
    


def get_zalo_user_data(zalo_id):
    """Hàm nội bộ để lấy dữ liệu từ DB"""
    if not zalo_id:
        return None
        
    return frappe.db.get_value(
        "Zalo User Map", 
        {"zalo_id": zalo_id}, 
        ["roles", "full_name","real_name","name"],
        as_dict=True
    )

@frappe.whitelist(allow_guest=True)
def check_zalo_admin(zalo_id=None):
    zalo_id = _verified_payment_id(zalo_id)
    user_data = get_zalo_user_data(zalo_id)

    if not user_data:
        return {
            "is_admin": False,
            "full_name": None,
            "status": "not_found",
            "message": "Không tìm thấy người dùng này hoặc zalo_id trống."
        }

    role = user_data.roles
    full_name = user_data.full_name

    is_admin = (role == "Admin")

    return {
        "is_admin": is_admin,
        "full_name": full_name,
        **person_names.fields(user_data),
        "status": "success",
        "message": "Người dùng là Admin." if is_admin else "Người dùng không có quyền Admin."
    }


@frappe.whitelist()
def get_user_transactions(zalo_id=None, from_date=None, to_date=None, limit=10, offset=0):
    """
    Get transaction history for a user
    """
    zalo_id = _verified_payment_id(zalo_id)
    try:
        if not zalo_id:
            return {"success": False, "message": "Zalo ID is required"}
        
        # Get user from Zalo User Map
        user_data = get_zalo_user_data(zalo_id)
        if not user_data:
            return {"success": False, "message": "User not found"}
        
        user_name = user_data.name
        
        # Existing callers may pass exact timestamps (keep inclusive bounds).
        # A date-only upper bound denotes the whole chosen day, not midnight.
        upper_op = "<="
        upper = to_date
        if isinstance(to_date, str) and len(to_date) == 10:
            try:
                upper = (date.fromisoformat(to_date) + timedelta(days=1)).isoformat() + " 00:00:00"
            except (ValueError, OverflowError):
                return {"success": False, "message": "Ngày tìm kiếm không hợp lệ."}
            upper_op = "<"
        filters = {"zalo_user": user_name}
        
        if from_date and to_date:
            # A dict cannot hold both date predicates; preserve the existing
            # inclusive bounds by passing their AND intersection to Frappe.
            filters = [
                ["zalo_user", "=", user_name],
                ["date", ">=", from_date],
                ["date", upper_op, upper],
            ]
        elif from_date:
            filters["date"] = [">=", from_date]
        elif to_date:
            filters["date"] = [upper_op, upper]
        
        # Get transactions
        transactions = frappe.get_all(
            "Transaction",
            filters=filters,
            fields=[
                "name",
                "type", 
                "amount",
                "description",
                "date",
                "creation",
                "reference",
                "session"
            ],
            order_by="date desc, creation desc, name desc",
            limit=limit,
            start=offset
        )
        
        # Get wallet balance
        wallet_balance = frappe.db.get_value("Lunch Wallet", {"zalo_user": user_name}, "balance") or 0
        
        # Format transaction types
        for tx in transactions:
            if tx.type == "Pay":
                tx.transaction_type_vn = "Trả tiền"
            elif tx.type == "Deposit":
                tx.transaction_type_vn = "Nạp tiền"
            elif tx.type == "Refund":
                tx.transaction_type_vn = "Hoàn tiền"
            else:
                tx.transaction_type_vn = tx.type
            
            # Format amount with currency
            tx.amount_formatted = f"{tx.amount:,.0f} VNĐ"
            
            # Format date
            def readable_time(value):
                if not value or str(value).startswith("0000-00-00"):
                    return "Chưa ghi nhận thời gian"
                return frappe.utils.format_datetime(value, "dd/MM/yyyy HH:mm")
            tx.date_formatted = readable_time(tx.date)
            tx.display_description=person_names.transaction_description(tx.description)
            tx.operation_time = tx.creation
            tx.operation_time_formatted = readable_time(tx.creation)
        
        return {
            "success": True,
            "data": transactions,
            "wallet_balance": float(wallet_balance),
            "user_info": {
                "full_name": user_data.full_name,**person_names.fields(user_data)
            }
        }
        
    except Exception as e:
        frappe.log_error(f"Error in get_user_transactions: {str(e)}", "Payment API")
        return {"success": False, "message": "Error retrieving transaction history"}
