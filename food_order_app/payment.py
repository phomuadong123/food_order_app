from decimal import Decimal, InvalidOperation

import frappe

from food_order_app.release_policy import production_origin, strict_web_enabled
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


@frappe.whitelist(allow_guest=True)
def create_payment_request(amount, zalo_id=None):
    """Tạo yêu cầu thanh toán"""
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
        ["name", "full_name"], 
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
            f"Yêu cầu nạp tiền mới từ {full_name} - Số tiền: {amount} VNĐ.\n"
            f"Vui lòng kiểm tra và duyệt yêu cầu tại link!\n"
            f"{get_url()}/api/method/food_order_app.api.payment_request"
        )
    if verified:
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
    try:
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
            clauses.append("user = %s")
            params.append(user_data.name)

        if from_date:
            conditions.append("creation >= %s")
            params.append(from_date + " 00:00:00")
        if to_date:
            conditions.append("creation <= %s")
            params.append(to_date + " 23:59:59")

        clauses.extend(conditions)
        where_clause = " WHERE " + " AND ".join(clauses) if clauses else ""

        # Truy vấn dữ liệu
        query = f"""
            SELECT name, user,full_name, amount, status, qr_code, bank_info, transaction_id, notes, creation
            FROM `tabPayment Request`
            {where_clause}
            ORDER BY creation DESC
            LIMIT %s OFFSET %s
        """

        # Thêm limit và offset vào params
        data_params = params + [limit, offset]
        requests = frappe.db.sql(query, tuple(data_params), as_dict=True)

        # Đếm tổng số để phân trang
        count_query = f"SELECT COUNT(*) FROM `tabPayment Request` {where_clause}"
        total_count = frappe.db.sql(count_query, tuple(params))[0][0]

        return {
            "success": True,
            "data": requests,
            "total_count": total_count,
            "user_info": user_data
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
        if action == "Approved" and not frappe.db.exists("Lunch Wallet", {"zalo_user": payment_req.user}):
            return {"success": False, "message": "Không tìm thấy ví của người yêu cầu."}
        payment_req.status = action
        payment_req.approved_by = current_user.name
        payment_req.approved_at = now_datetime()
        payment_req.notes = notes
        if action == "Approved":
            value = price if price not in (None, "") else payment_req.amount
            payment_req.amount = _verified_amount(value) if verified else float(value)

        payment_req.save(ignore_permissions=True)
        
        # If approved, add deposit transaction
        if action == "Approved":
            user_name = payment_req.user
            amount = payment_req.amount
            
            # Update wallet balance
            wallet = frappe.db.get_value("Lunch Wallet", {"zalo_user": user_name}, "name")
            if wallet:
                transaction = frappe.get_doc({
                    "doctype": "Transaction",
                    "zalo_user": user_name,
                    "type": "Deposit",
                    "amount": amount,
                    "description": f"Nạp tiền được duyệt bởi {current_user.full_name} - Payment Request: {payment_request_id}",
                    "date": now_datetime()
                })
                transaction.insert(ignore_permissions=True)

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
        ["roles", "full_name","name"], 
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
        
        # Build filters
        filters = {"zalo_user": user_name}
        
        if from_date:
            filters["date"] = [">=", from_date]
        if to_date:
            filters["date"] = ["<=", to_date]
        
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
                "reference",
                "session"
            ],
            order_by="date desc, creation desc",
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
            tx.date_formatted = frappe.utils.format_datetime(tx.date, "dd/MM/yyyy HH:mm")
        
        return {
            "success": True,
            "data": transactions,
            "wallet_balance": float(wallet_balance),
            "user_info": {
                "full_name": user_data.full_name
            }
        }
        
    except Exception as e:
        frappe.log_error(f"Error in get_user_transactions: {str(e)}", "Payment API")
        return {"success": False, "message": "Error retrieving transaction history"}
