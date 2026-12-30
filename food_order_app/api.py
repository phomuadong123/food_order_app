import json
import frappe
from food_order_app import person_names
import os
import requests
import traceback

from food_order_app.release_policy import production_origin, strict_web_enabled
from food_order_app.public_gateway import enabled as public_guard_enabled, require_private_service
from frappe.utils import now, now_datetime, add_days, getdate, get_datetime, get_url
from datetime import datetime, timedelta

logger = frappe.logger("lunch_api")

# =========================
# ZALO CONFIG
# =========================

ZALO_APP_ID = os.getenv("ZALO_APP_ID")
ZALO_SECRET = os.getenv("ZALO_SECRET")
REDIRECT_URI = os.getenv("ZALO_REDIRECT_URI")
ZALO_OA_ACCESS_TOKEN = os.getenv("ZALO_OA_ACCESS_TOKEN")
GROUP_ID_ZALO = os.getenv("GROUP_ID_ZALO")
BASE_URL = os.getenv("BASE_URL")


# =========================
# START VOTE
# =========================

@frappe.whitelist(allow_guest=True)
def start_vote(session = None):
    from food_order_app.conference.demo import demo_site, demo_vote

    if demo_site():
        return demo_vote(session)

    # Preserve the legacy endpoint for existing Zalo links, but never permit
    # it to fall back to a caller-supplied identity on a non-demo site.
    if not strict_web_enabled():
        return {"error": "vote_oauth_unavailable"}

    if not ZALO_APP_ID:
        frappe.log_error("ZALO_APP_ID is not configured", "start_vote")
        return {"error": "start_vote_failed", "detail": "ZALO_APP_ID not configured"}

    if not REDIRECT_URI:
        frappe.log_error("REDIRECT_URI is not configured", "start_vote")
        return {"error": "start_vote_failed", "detail": "REDIRECT_URI not configured"}

    if not session:
        session = frappe.db.get_value("Lunch Session", filters={}, fieldname="name", order_by="creation desc")
        if not session:
            frappe.log_error("No Lunch Session found in database", "start_vote")
            return {"error": "start_vote_failed", "detail": "No active session available"}

    try:
        base = BASE_URL or get_url()
        redirect_uri = f"{base}{REDIRECT_URI}"

        from urllib.parse import quote_plus, urlencode

        from food_order_app.lunch_extensions.vote_auth import (
            begin_vote_oauth,
            is_vote_oauth_origin,
        )

        from food_order_app import verified_web
        if verified_web.resume_entry("daily",session):
            from food_order_app.conference import access
            return access.redirect("/vote?"+urlencode({"session":session}))
        oauth_state = session
        origin = production_origin()
        if not origin or not REDIRECT_URI.startswith("/") or REDIRECT_URI.startswith("//"):
            return {"error": "vote_oauth_unavailable"}
        if not is_vote_oauth_origin(origin):
            args = urlencode({"session": session})
            frappe.local.response["type"] = "redirect"
            frappe.local.response["location"] = f"{origin}/api/method/food_order_app.api.start_vote?{args}"
            return
        redirect_uri = f"{origin}{REDIRECT_URI}"
        oauth_state = begin_vote_oauth(session)
        encoded_redirect_uri = quote_plus(redirect_uri)

        oauth_url = (
            f"https://oauth.zaloapp.com/v4/permission?"
            f"app_id={ZALO_APP_ID}"
            f"&redirect_uri={encoded_redirect_uri}"
            f"&state={quote_plus(oauth_state)}"
        )

        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = oauth_url
        return

    except Exception as err:
        frappe.clear_messages()
        logger.error("[START_VOTE] failed; error_type=%s", type(err).__name__)
        return {"error": "start_vote_failed", "detail": "Không thể mở xác thực Zalo. Vui lòng thử lại."}
    
@frappe.whitelist(allow_guest=True)
def payment_request(session = None):
    from food_order_app.conference.demo import demo_site

    if demo_site():
        email = frappe.session.user
        identity = 'vptutq-demo-' + email.partition('@')[0]
        frappe.local.response.update(type='redirect', location=f'/payment?zalo_id={identity}' if email.endswith('@vptutq.example') else '/login')
        return
    if not strict_web_enabled():
        return {"error": "payment_oauth_unavailable"}
    if not ZALO_APP_ID or not REDIRECT_URI:
        frappe.throw('Chưa cấu hình tài khoản Zalo.')

    try:
        base = BASE_URL or get_url()
        redirect_uri = f"{base}{REDIRECT_URI}"

        from urllib.parse import quote_plus
        from food_order_app.lunch_extensions.vote_auth import begin_vote_oauth, is_vote_oauth_origin

        from food_order_app import verified_web
        if verified_web.resume_entry("payment"):
            from food_order_app.conference import access
            return access.redirect("/payment")
        oauth_state = "payment_request"
        origin = production_origin()
        if not origin or not REDIRECT_URI.startswith("/") or REDIRECT_URI.startswith("//"):
            return {"error": "payment_oauth_unavailable"}
        if not is_vote_oauth_origin(origin):
            frappe.local.response.update(type="redirect", location=origin + "/api/method/food_order_app.api.payment_request")
            return
        redirect_uri = origin + REDIRECT_URI
        oauth_state = begin_vote_oauth(oauth_state)
        encoded_redirect_uri = quote_plus(redirect_uri)
        oauth_url = (
            f"https://oauth.zaloapp.com/v4/permission?"
            f"app_id={ZALO_APP_ID}"
            f"&redirect_uri={encoded_redirect_uri}"
            f"&state={quote_plus(oauth_state)}"
        )

        frappe.local.response["type"] = "redirect"
        frappe.local.response["location"] = oauth_url
        return

    except Exception as err:
        frappe.clear_messages()
        logger.error("[PAYMENT_REQUEST] failed; error_type=%s", type(err).__name__)
        return {"error": "start_vote_failed", "detail": "Không thể mở xác thực Zalo. Vui lòng thử lại."}
    


@frappe.whitelist(allow_guest=True, methods=["POST"])
def payment_from_vote():
    """Inherited same-tab wallet entry from an actual current daily Vote."""
    from food_order_app import dashboard, dashboard_auth, verified_web
    from food_order_app.conference import access
    from food_order_app.lunch_extensions import vote_auth

    request = getattr(frappe.local, "request", None)
    origin = production_origin()
    access.no_store()
    if (not strict_web_enabled() or not origin or not request or request.method != "POST"
            or request.scheme != "https" or request.path != "/api/method/food_order_app.api.payment_from_vote"
            or not vote_auth.is_vote_oauth_origin(origin)
            or request.args or request.mimetype != "application/x-www-form-urlencoded"
            or type(request.content_length) is not int or not 0 < request.content_length <= 4096
            or request.headers.get("Origin") != origin
            or request.headers.get("Sec-Fetch-Site") not in (None, "same-origin")):
        dashboard_auth._deny()
    form = request.form.to_dict(flat=False)
    if (set(form) != {"session", "zalo_id", "vote_csrf", "csrf_token", "dashboard_csrf"}
            or any(len(v) != 1 or not isinstance(v[0], str) or len(v[0]) > 256
                   or any(ord(ch) < 32 or ord(ch) == 127 for ch in v[0]) for v in form.values())):
        dashboard_auth._deny()
    body = {k: v[0] for k, v in form.items()}
    if any(not body[k] for k in ("session", "zalo_id", "vote_csrf", "csrf_token")):
        dashboard_auth._deny()

    person, daily = verified_web.require_profile("daily", body["session"], methods=("POST",),
        form_csrf=body["vote_csrf"], return_row=True)
    if (verified_web._explicit_id_claim(request, body["zalo_id"]) != person.zalo_id
            or not dashboard._capabilities(person)["can_payment"]):
        dashboard_auth._deny()

    # The current daily map/Auth are already locked. A dashboard hint may
    # locate the SAME actor, never lock/authorize a different actor's parent.
    parent_hint = dashboard_auth._current_row(request, lock=False)
    expiry = get_datetime(daily.vote_expires_at)
    if parent_hint and parent_hint.user.name == person.name:
        parent = dashboard_auth.require_post(body["dashboard_csrf"])
        if parent.user.name != person.name:
            dashboard_auth._deny()
        dashboard_auth.issue_child(parent, "payment", expires_at=expiry)
    else:
        # A genuine verified daily OAuth session can authorize this existing
        # separate native payment scope without a second OAuth round-trip.
        # The payment provider already has no fabricated OAuth consumed time.
        if daily.provider != verified_web.DAILY_PROVIDER:
            dashboard_auth._deny()
        row, token, csrf = vote_auth._new_vote_session(None, person.name,
            provider=verified_web.PAYMENT_PROVIDER, conference=True,
            verified_external_id=person.zalo_id, expires_at=expiry)
        frappe.db.commit()
        ttl = dashboard_auth._remaining(row)
        if ttl <= 0:
            dashboard_auth._deny()
        dashboard_auth._set_cookie("lunch_payment_token", token, httponly=True, ttl=ttl)
        dashboard_auth._set_cookie("lunch_payment_csrf", csrf, httponly=False, ttl=ttl)

    return dashboard_auth._redirect("/payment")


# =========================
# ZALO CALLBACK
# =========================

@frappe.whitelist(allow_guest=True, methods=["GET"])
def start_conference_vote(conference=None, view=None):
    from urllib.parse import urlencode

    from food_order_app.conference import access
    from food_order_app.conference.demo import demo_site
    from food_order_app.lunch_extensions.vote_auth import begin_vote_oauth, is_vote_oauth_origin

    destination = access.target(conference, view)
    if demo_site():
        if conference and not frappe.db.exists("Meal Conference",conference):
            frappe.throw("Không tìm thấy hội nghị.")
        return access.redirect(destination)
    if not strict_web_enabled():
        if access.principal():return access.redirect(destination)
        frappe.throw("Chưa cấu hình xác thực Vote bảo mật cho hội nghị.", frappe.PermissionError)
    origin = production_origin()
    if not origin:
        frappe.throw("Chưa cấu hình xác thực Zalo cho hội nghị.")
    if not is_vote_oauth_origin(origin):
        return access.redirect(f"{origin}{access.auth_path(conference, view)}")
    request=getattr(frappe.local,"request",None)
    if not access.valid_conference_entry(request,conference,view,bootstrap=True):
        frappe.throw("Đường dẫn hội nghị không hợp lệ.",frappe.PermissionError)
    user=access.principal()
    if user and access.current_conference_entry(user):
        if not access.can_open_target(user,destination):
            frappe.throw("Bạn không có quyền thực hiện thao tác này.",frappe.PermissionError)
        return access.redirect(destination)
    if not (ZALO_APP_ID and REDIRECT_URI and REDIRECT_URI.startswith("/") and not REDIRECT_URI.startswith("//")):
        frappe.throw("Chưa cấu hình xác thực Zalo cho hội nghị.")
    state = begin_vote_oauth("conference:" + destination)
    query = urlencode(dict(app_id=ZALO_APP_ID, redirect_uri=origin + REDIRECT_URI, state=state))
    return access.redirect(f"https://oauth.zaloapp.com/v4/permission?{query}")


@frappe.whitelist(allow_guest=True)
def zalo_callback(code=None, state=None):

    # The dashboard uses the existing registered callback URI, but has its own
    # state, browser nonce, one-use consume and opaque menu-only session.
    if isinstance(state, str) and state.startswith("lunch-dashboard."):
        from food_order_app.dashboard_auth import callback

        return callback(code, state)

    trace_id = frappe.generate_hash(length=8)

    def log(msg):
        frappe.log_error(
            message=f"[{trace_id}] {msg}",
            title="zalo_callback"
        )

    try:

        if not code:
            log("ERROR | Missing OAuth code")
            return {"error": "missing_code"}

        from food_order_app.lunch_extensions.vote_auth import (
            OAUTH_STATE_PREFIX,
            consume_vote_oauth,
            establish_from_legacy_callback,
        )

        verified = strict_web_enabled()
        if not verified:
            return {"error": "vote_oauth_unavailable"}
        if not (state or "").startswith(OAUTH_STATE_PREFIX):
            return {"error": "invalid_vote_state"}
        conference_state = (state or "").startswith(OAUTH_STATE_PREFIX + "conference:")
        if (state or "").startswith(OAUTH_STATE_PREFIX):
            state = consume_vote_oauth(state, production_origin())
            if not state:
                return {"error": "invalid_vote_state"}
        
        # STEP 1: GET ACCESS TOKEN
        try:

            token_res = requests.post(
                "https://oauth.zaloapp.com/v4/access_token",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "secret_key": ZALO_SECRET
                },
                data={
                    "app_id": ZALO_APP_ID,
                    "code": code,
                    "grant_type": "authorization_code"
                },
                timeout=15, allow_redirects=False,
            )
            if token_res.status_code != 200:
                return {"error": "token_failed"}
            token_json = token_res.json()

        except Exception as e:
            log(f"STEP 1 FAILED | {str(e)}")
            frappe.log_error(frappe.get_traceback(), f"[{trace_id}] TOKEN TRACE")
            return {"error": "token_api_failed"}

        access_token = token_json.get("access_token")

        if not access_token:
            log("STEP 1 ERROR | access_token missing")
            return {"error": "token_failed"}

        # STEP 2: GET PROFILE
        # Social App authentication does not depend on the separately
        # configured OA account. Keep the fixed direct Graph request.

        profile = None
        last_error = None

        try:
            profile_res = requests.get(
                "https://graph.zalo.me/v2.0/me",
                params={
                    "fields": "id,name,picture"
                },
                headers={
                    "access_token": access_token
                },
                timeout=10, allow_redirects=False,
            )
            if profile_res.status_code != 200:
                return {"error": "profile_api_failed"}

            profile_res.raise_for_status()
            data = profile_res.json()

            if data.get("error", 0) != 0:
                raise ValueError("Zalo profile was rejected")

            profile = data

        except Exception:
            last_error = frappe.get_traceback()

            frappe.log_error(
                last_error,
                f"[{trace_id}] ZALO PROFILE FAILED"
            )
        
        if profile is None:
            frappe.log_error(
                last_error,
                f"[{trace_id}] PROFILE TRACE"
            )
            return {"error": "profile_api_failed"}

        zalo_id = profile.get("id")
        name = profile.get("name")

        picture = profile.get("picture", {})
        avatar = picture.get("data", {}).get("url", "") if isinstance(picture, dict) else picture

        if not zalo_id:
            log("STEP 2 ERROR | missing zalo_id")
            return {"error": "profile_failed"}

        # STEP 3: FIND USER
        try:
            user = frappe.db.exists("Zalo User Map", {"zalo_id": zalo_id})

        except Exception as e:
            log(f"STEP 3 FAILED | {str(e)}")
            frappe.log_error(frappe.get_traceback(), f"[{trace_id}] USER LOOKUP TRACE")
            return {"error": "user_lookup_failed"}

        if conference_state:
            from food_order_app.conference import access
            from food_order_app.conference.demo import demo_site

            destination=state.removeprefix("conference:")
            if demo_site() or not access.can_open_target(access.profile(user),destination):
                return {"error": "conference_identity_unavailable"}
            establish_from_legacy_callback(None, user, conference=True, verified_external_id=zalo_id)
            return access.redirect(destination)

        # STEP 4: CREATE USER
        if not user:
            try:

                user_doc = frappe.get_doc({
                    "doctype": "Zalo User Map",
                    "zalo_id": zalo_id,
                    "full_name": name,
                    "avatar": avatar,
                    # A first login never grants business or OA authority.
                    # Frappe otherwise defaults Select roles to its first option.
                    "roles": "User",
                    "is_active": 0,
                    "oa_follower": 0,
                    "created_at": now()
                })

                user_doc.insert(ignore_permissions=True)
                frappe.db.commit()

                user = user_doc.name


            except Exception as e:
                log(f"STEP 4 FAILED | {str(e)}")
                frappe.log_error(frappe.get_traceback(), f"[{trace_id}] USER CREATE TRACE")
                return {"error": "user_create_failed"}

            # STEP 5: WALLET
            try:

                wallet_doc = frappe.get_doc({
                    "doctype": "Lunch Wallet",
                    "zalo_user": user,
                    "balance": 0,
                    "updated_at": now()
                })

                wallet_doc.insert(ignore_permissions=True)
                frappe.db.commit()

            except Exception as e:
                log(f"STEP 5 FAILED | {str(e)}")
                frappe.log_error(frappe.get_traceback(), f"[{trace_id}] WALLET TRACE")

        # STEP 6: REDIRECT

        from urllib.parse import urlencode
        from food_order_app.conference import access

        if state == "payment_request":
            establish_from_legacy_callback(None, user, payment=True, verified_external_id=zalo_id)
            return access.redirect("/payment")
        if not frappe.db.exists("Lunch Session", state):
            return {"error": "invalid_vote_session"}
        establish_from_legacy_callback(state, user, verified_external_id=zalo_id)
        return access.redirect("/vote?" + urlencode({"session": state, "zalo_id": zalo_id}))

    except Exception as e:
        log(f"FATAL ERROR | {str(e)}")
        frappe.log_error(frappe.get_traceback(), f"[{trace_id}] FATAL TRACE")

        return {"error": "callback_crash"}


# =========================
# UPDATE SESSION STATS
# =========================

def update_session_stats(session):

    try:

        result = frappe.db.sql(
            """
            SELECT COUNT(*), SUM(price)
            FROM `tabLunch Order`
            WHERE session=%s
            """,
            session
        )[0]

        total_orders = result[0] or 0
        total_amount = result[1] or 0

        frappe.db.set_value(
            "Lunch Session",
            session,
            {
                "total_orders": total_orders,
                "total_amount": total_amount
            }
        )

        logger.info(f"{session} orders={total_orders} amount={total_amount}")

    except Exception as e:

        err_trace = frappe.get_traceback()
        logger.error(f"SESSION STATS ERROR: {e}")
        logger.debug(err_trace)


# =========================
# CREATE VOTE LINK
# =========================

def create_vote_link(doc, method):

    try:

        base = frappe.utils.get_url()

        link = f"{base}/api/method/food_order_app.api.start_vote?session={doc.name}"

        frappe.db.set_value(
            "Lunch Session",
            doc.name,
            "vote_link",
            link
        )

        logger.info(f"VOTE LINK CREATED: {link}")

    except Exception as e:

        err_trace = frappe.get_traceback()
        logger.error(f"CREATE VOTE LINK ERROR: {e}")
        logger.debug(err_trace)


def update_session_menu_items(doc, method=None):
    try:
        frappe.db.delete("Lunch Session Menu", {"parent": doc.name})

        if hasattr(doc, 'menu_items') and doc.menu_items:
            for row in doc.menu_items:
                if row.menu_item:
                    new_link = frappe.get_doc({
                        "doctype": "Lunch Session Menu",
                        "parent": doc.name,
                        "parenttype": "Lunch Session",
                        "parentfield": "menu_items",
                        "menu_item": row.menu_item
                    })
                    new_link.insert(ignore_permissions=True)
        
        frappe.db.commit()

    except Exception as e:
        err_trace = frappe.get_traceback()
        logger.error(f"Lỗi cập nhật danh sách Menu: {e}")
        logger.debug(err_trace)

@frappe.whitelist(allow_guest=True)
def get_menu(session):

    try:

        logger.info(f"get_menu called session={session}")

        if not session:
            frappe.throw("Session is required")

        items = frappe.db.sql("""
            SELECT
                mi.name,
                mi.item_name,
                mi.price
            FROM `tabLunch Session Menu` sm
            JOIN `tabLunch Menu Item` mi
                ON sm.menu_item = mi.name
            WHERE sm.parent = %s
        """, (session,), as_dict=True)

        logger.info(f"menu count={len(items)}")

        return {
            "success": True,
            "data": items
        }

    except Exception:

        error = traceback.format_exc()

        logger.error(error)

        frappe.log_error(
            title="get_menu error",
            message=error
        )

        return {
            "success": False,
            "message": "Failed to get menu"
        }

MAX_DAILY_VOTE_QUANTITY = 10


def _daily_vote_quantity(value):
    if isinstance(value, str):
        value = value.strip()
        if not value.isascii() or not value.isdecimal():
            return None
        value = value.lstrip("0")
        if not value or len(value) > len(str(MAX_DAILY_VOTE_QUANTITY)):
            return None
        value = int(value)
    return value if type(value) is int and 1 <= value <= MAX_DAILY_VOTE_QUANTITY else None


def _daily_vote_window(session_doc, current_time):
    if session_doc.status != "Open":
        return "closed"
    if session_doc.start_date and current_time < get_datetime(session_doc.start_date):
        return "not_started"
    if session_doc.end_date and current_time > get_datetime(session_doc.end_date):
        return "expired"
    return None


@frappe.whitelist(allow_guest=True)
def vote(session, menu_item, zalo_id=None, quantity=1):
    from food_order_app.verified_web import derive_id

    zalo_id = derive_id("daily", session, zalo_id, mutation=True)
    try:
        if not session or not menu_item or not zalo_id:
            return {"success": False, "message": "Thiếu thông tin cần thiết"}

        # 2. GET SESSION
        try:
            session_doc = frappe.get_doc("Lunch Session", session)
        except Exception:
            logger.error(f"[VOTE] Session not found: {session}")
            return {"success": False, "message": "Không tìm thấy phiên đăng ký bữa ăn"}

        window = _daily_vote_window(session_doc, now_datetime())
        if window == "closed":
            return {"success": False, "message": "Phiên bữa ăn đã đóng, không thể đăng ký"}
        if window == "not_started":
            return {"success": False, "message": "Phiên bữa ăn chưa mở đăng ký"}
        if window == "expired":
            return {
                "success": False,
                "message": f"Đã quá hạn đăng ký (Hạn cuối: {frappe.utils.format_datetime(session_doc.end_date, 'HH:mm dd/MM/yyyy')})"
            }
        quantity = _daily_vote_quantity(quantity)
        if quantity is None:
            return {"success": False, "message": f"Vui lòng chọn số lượng từ 1 đến {MAX_DAILY_VOTE_QUANTITY}."}
        # 3. GET USER
        user = frappe.db.get_value("Zalo User Map", {"zalo_id": zalo_id}, "name")
        if not user:
            return {"success": False, "message": "Người dùng không tồn tại"}

        is_active = frappe.db.get_value("Zalo User Map", user, "is_active")
        if not int(is_active or 0):
            return {"success": False, "message": "Vui lòng đợi admin kích hoạt tài khoản"}

        # 5. GET PRICE (JOIN Lunch Session Menu + Lunch Menu Item)
        row = frappe.db.sql("""
            SELECT mi.price
            FROM `tabLunch Session Menu` sm
            JOIN `tabLunch Menu Item` mi
                ON sm.menu_item = mi.name
            WHERE sm.parent = %s AND sm.menu_item = %s
            LIMIT 1
        """, (session, menu_item), as_dict=True)

        if not row:
            return {"success": False, "message": "Danh sách đăng ký bữa ăn không có sẵn hôm nay"}

        price = row[0].price

        # 6. GET WALLET
        wallet_name = frappe.db.get_value("Lunch Wallet", {"zalo_user": user}, "name")
        wallet_balance = (
            frappe.db.get_value("Lunch Wallet", wallet_name, "balance", for_update=True)
            if wallet_name else None
        )

        if wallet_balance is None:
            return {"success": False, "message": "không tìm thấy ví của người dùng"}

        logger.info(f"[VOTE] WALLET balance={wallet_balance}")

        # 7. INSERT ORDER
        try:
            for i in range(quantity):
                order_doc = frappe.get_doc({
                    "doctype": "Lunch Order",
                    "session": session,
                    "zalo_user": user,
                    "is_active": 1,
                    "menu_item": menu_item,
                    "created_at": now()
                })
                order_doc.insert(ignore_permissions=True)

                transaction = frappe.get_doc({
                    "doctype": "Transaction",
                    "zalo_user": user,
                    "type": "Pay",
                    "amount": -price, 
                    "reference": order_doc.name,
                    "session": session,
                    "description": f"Trừ tiền cho suất đăng ký ăn{f' thứ {i+1} (Tổng số suất ăn: {quantity})' if quantity > 1 else ''}",
                    "date": now()
                })
                transaction.insert(ignore_permissions=True)

            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            frappe.log_error(frappe.get_traceback(), "Error Trace")
            return {"success": False, "message": "Tạo order đăng ký bữa ăn thất bại"}

        # 9. SUCCESS
        return {"success": True, "message": "Đăng ký bữa ăn thành công", "order": order_doc.name}

    except Exception:
        frappe.db.rollback()
        error = traceback.format_exc()
        logger.error(f"[VOTE] ERROR {error}")
        return {"success": False, "message": "Lỗi khi đăng ký bữa ăn"}

@frappe.whitelist(allow_guest=True)
def cancel_vote(session, zalo_id=None):
    from food_order_app.verified_web import derive_id

    zalo_id = derive_id("daily", session, zalo_id, mutation=True)
    try:
        if not session or not zalo_id:
            return {"success": False, "message": "Thiếu tham số đầu vào"}
        try:
            session_doc = frappe.get_doc("Lunch Session", session)
        except Exception:
            frappe.clear_messages()
            logger.error("[CANCEL_VOTE] Session lookup failed")
            return {"success": False, "message": "Không tìm thấy phiên đăng ký bữa ăn"}

        window = _daily_vote_window(session_doc, now_datetime())
        if window == "not_started":
            return {"success": False, "message": "Phiên bữa ăn chưa mở đăng ký"}
        if window in {"closed", "expired"}:
            return {"success": False, "message": "Phiên bữa ăn đã đóng, không thể đăng ký"}

        user = frappe.db.get_value("Zalo User Map", {"zalo_id": zalo_id}, "name")
        if not user:
            return {"success": False, "message": "Người dùng không tồn tại"}

        active_orders = frappe.get_all("Lunch Order", 
            filters={
                "session": session, 
                "zalo_user": user, 
                "is_active": 1
            }, 
            fields=["name", "menu_item"]
        )

        if not active_orders:
            return {"success": False, "message": "Không tìm thấy đăng ký bữa ăn nào để hủy"}

        # Re-read under the same Order row locks used by extension cancellation.
        # A competing transaction can deactivate an Order after the first read.
        names = sorted(order.name for order in active_orders)
        placeholders = ", ".join(["%s"] * len(names))
        active_orders = frappe.db.sql(
            f"""
            SELECT name
            FROM `tabLunch Order`
            WHERE name IN ({placeholders}) AND session = %s AND zalo_user = %s AND is_active = 1
            ORDER BY name
            FOR UPDATE
            """,
            tuple(names) + (session, user),
            as_dict=True,
        )
        if not active_orders:
            return {"success": False, "message": "Không tìm thấy đăng ký bữa ăn nào để hủy"}

        # All cancellations (daily, admin, extensions and undo) lock existing
        # orders first, then the wallet, then the ledger. Acquire the exact
        # wallet before the ledger instead of waiting in the Refund insert hook.
        # The helper checks that the user has precisely one wallet; it does not
        # grant any permissions or enable the extension's mutation endpoints.
        from food_order_app.lunch_extensions.orders import _lock_wallets

        _lock_wallets([user])

        # Resolve the immutable Pay for EACH locked order before writing anything.
        # Menu prices can change. An undone Refund and its compensating Pay
        # must not be confused with the original debit when the order is active again.
        expected = {order.name for order in active_orders}
        placeholders = ", ".join(["%s"] * len(expected))
        ledger = frappe.db.sql(
            f"""
            SELECT tx.reference, tx.type, tx.amount, tx.zalo_user, tx.session
            FROM `tabTransaction` tx
            LEFT JOIN `tabLunch Undo Transaction` undone ON undone.original_transaction = tx.name
            LEFT JOIN `tabLunch Undo Transaction` compensation ON compensation.compensating_transaction = tx.name
            WHERE tx.reference IN ({placeholders}) AND tx.type IN ('Pay', 'Refund')
              AND undone.name IS NULL AND compensation.name IS NULL
            ORDER BY tx.reference, tx.name
            FOR UPDATE
            """,
            tuple(sorted(expected)),
            as_dict=True,
        )
        refund_by_order = {}
        cannot_reconcile = "Không đối soát được giao dịch gốc. Chưa hủy suất hoặc hoàn tiền; vui lòng liên hệ quản trị bếp."
        for tx in ledger:
            if (tx.reference not in expected or tx.reference in refund_by_order
                    or tx.type != "Pay" or tx.zalo_user != user or tx.session != session
                    or tx.amount is None or tx.amount > 0):
                return {"success": False, "message": cannot_reconcile}
            refund_by_order[tx.reference] = -tx.amount
        if set(refund_by_order) != expected:
            return {"success": False, "message": cannot_reconcile}

        total_refund_amount = sum(refund_by_order.values())
        for order in active_orders:
            amount = refund_by_order[order.name]
            frappe.db.set_value("Lunch Order", order.name, "is_active", 0)
            if amount:
                frappe.get_doc({
                    "doctype": "Transaction",
                    "zalo_user": user,
                    "type": "Refund",
                    "amount": amount,
                    "reference": order.name,
                    "session": session,
                    # Keep the historical daily-cancel journal filter working.
                    "description": "Hoàn tiền cho 1 đơn hàng đã hủy",
                    "date": frappe.utils.now(),
                }).insert(ignore_permissions=True)

        frappe.db.commit()

        return {
            "success": True, 
            "message": f"Đã hủy thành công {len(active_orders)} đăng ký. Tổng tiền hoàn: {total_refund_amount}"
        }

    except Exception as exc:
        frappe.db.rollback()
        # Frappe exceptions may also have queued messages in _server_messages.
        # Never return or log the exception payload, traceback, user or order.
        frappe.clear_messages()
        logger.error("[CANCEL_VOTE] failed; error_type=%s", type(exc).__name__)
        return {"success": False, "message": "Không thể hủy đăng ký. Vui lòng thử lại hoặc liên hệ quản trị bếp."}

@frappe.whitelist(allow_guest=True)
def get_order_status(session, zalo_id=None):
    from food_order_app.verified_web import derive_id

    zalo_id = derive_id("daily", session, zalo_id)
    try:
        if not session or not zalo_id:
            return {"success": False, "message": "Missing parameters"}

        user_info = frappe.db.get_value("Zalo User Map", {"zalo_id": zalo_id}, ["name", "full_name", "real_name"], as_dict=True)
        
        if not user_info:
            return {"success": False, "message": "Người dùng không tồn tại"}

        # Lấy thông tin phiên ăn
        session_data = frappe.db.get_value("Lunch Session", session, ["date", "start_date", "end_date","status"], as_dict=True)
        
        if not session_data:
            return {"success": False, "message": "Phiên đăng ký bữa ăn không tồn tại"}

        has_order = frappe.db.exists("Lunch Order", {
            "session": session, 
            "zalo_user": user_info.name,
            "is_active": 1
        })

        return {
            "success": True,
            "has_order": bool(has_order),
            "date": str(session_data.date),
            "start_date": str(session_data.start_date),
            "end_date": str(session_data.end_date),
            "full_name": user_info.full_name,
            **person_names.fields(user_info),
            "status": session_data.status
        }

    except Exception:
        error = traceback.format_exc()
        # Đảm bảo bạn đã import logger hoặc dùng frappe.log_error
        frappe.log_error(title="GET_ORDER_STATUS Error", message=error)
        return {"success": False, "message": "An error occurred. Please check logs."}

@frappe.whitelist(allow_guest=True)
def get_user_activation_status(zalo_id=None, session=None):
    from food_order_app.verified_web import derive_id

    zalo_id = derive_id("daily", session, zalo_id, allow_inactive=True)
    try:
        if not zalo_id:
            return {"success": False, "message": "Missing zalo_id"}

        row = frappe.db.get_value(
            "Zalo User Map",
            {"zalo_id": zalo_id},
            ["name", "is_active"],
            as_dict=True
        )
        if not row:
            return {"success": False, "message": "User not found"}

        is_active = bool(int(row.is_active or 0))
        return {
            "success": True,
            "is_active": is_active,
            "message": "OK" if is_active else "đợi admin active"
        }
    except Exception:
        error = traceback.format_exc()
        logger.error(f"[GET_USER_ACTIVATION_STATUS] ERROR {error}")
        return {"success": False, "message": "Internal error"}

@frappe.whitelist(allow_guest=True)
def get_support_group_info(session=None, zalo_id=None):
    public = public_guard_enabled()
    if public:
        # Inactive verified daily users need the existing support guidance;
        # never expose a group link based on a raw ID or unverified session.
        from food_order_app.verified_web import derive_id
        derive_id("daily", session, zalo_id, allow_inactive=True)
    try:
        row = frappe.get_all(
            "Zalo Group",
            fields=["group_link"] if public else ["group_id", "group_link", "modified"],
            order_by="modified desc",
            limit=1
        )

        if not row:
            return {"success": True, "data": None}

        if public:
            # Return only a normal HTTPS Zalo group invite, never internal
            # group/provider IDs, metadata or an arbitrary navigable URL.
            import re
            link = str(row[0].get("group_link") or "").strip()
            if not re.fullmatch(r"https://zalo\.me/g/[A-Za-z0-9_-]{1,128}", link):
                return {"success": True, "data": None}
            return {"success": True, "data": {"group_link": link}}
        return {"success": True, "data": row[0]}
    except Exception:
        error = traceback.format_exc()
        logger.error(f"[GET_SUPPORT_GROUP_INFO] ERROR {error}")
        return {"success": False, "message": "Internal error"}

@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_session_votes(session):
    from food_order_app.conference import access
    from food_order_app.lunch_extensions import vote_auth
    from food_order_app.lunch_extensions.permissions import MANAGER_ROLES
    from food_order_app.verified_web import _deny, _qa_request_kind, require_profile

    # This response contains private names, wallet balances and transaction
    # aggregates. Never treat a disabled/misconfigured auth mode as anonymous
    # permission; select a principal before any Lunch Session/roster query.
    access.no_store()
    request = getattr(frappe.local, "request", None)
    if (not request or request.method != "GET" or not isinstance(session, str) or not session
            or "zalo_id" in frappe.form_dict or "isAdmin" in frappe.form_dict):
        _deny()

    roster_filter, roster_args = "", ()
    kind = None
    if strict_web_enabled():
        if request.scheme != "https":
            _deny()
        profile = require_profile("daily", session)
    else:
        kind = _qa_request_kind()
        if kind == "slot":
            from food_order_app.demo_access import get_registry, session_allowed
            from food_order_app.demo_vote import _identity

            # Recheck the actual presentation cookie and current signed grant,
            # not just the server flag or the hostname.
            row = vote_auth._current_session_row()
            if (not row or row.status != "Authenticated" or not row.vote_expires_at
                    or row.vote_expires_at <= now_datetime() or row.lunch_session != session
                    or not session_allowed(row)):
                _deny()
            profile = _identity(session)
        elif kind == "loopback":
            # The hardened local fixture uses a cookie bound to the current
            # authenticated fixture login and exact seeded meal, never a URL ID.
            row = vote_auth._current_session_row()
            if not row or row.provider != "Local daily demo" or row.lunch_session != session:
                _deny()
            principal = vote_auth.get_current_vote_principal(required=True)
            if (not principal or principal.vote_session != row.name or principal.zalo_user != row.zalo_user
                    or principal.lunch_session != session):
                _deny()
            profile = access.profile(principal.zalo_user)
        else:
            _deny()

    if not profile or not profile.name or not profile.zalo_id or not profile.is_active:
        _deny()
    # Default to own rows. Only the current verified Zalo business role may
    # see a session roster; a Frappe Desk role alone never grants this API.
    owner = profile.name
    if access.role(profile) in MANAGER_ROLES:
        owner = None
        if kind == "slot":
            grants = (get_registry() or {}).get("grants", {}).values()
            members = {row["user"] for row in grants if row.get("scope") == "daily"
                       and row.get("session") == session and row.get("user")
                       and (not row.get("qa_only") or (row.get("qa_until")
                            and get_datetime(row["qa_until"]) > now_datetime()))}
            roster_filter, roster_args = " AND lo.zalo_user IN %s ", (tuple(sorted(members | {profile.name})),)
        elif kind == "loopback":
            from food_order_app.conference.demo import OFFICE_USER, KITCHEN_USER, DAILY_USERS

            fixture_ids = tuple(sorted(f"vptutq-demo-{account.split('@')[0]}"
                                       for account in (OFFICE_USER, KITCHEN_USER, *DAILY_USERS)))
            roster_filter, roster_args = " AND zum.zalo_id IN %s ", (fixture_ids,)
    try:
        # Get session date to determine the month
        session_doc = frappe.get_doc("Lunch Session", session)
        if not session_doc.date:
            return {"success": False, "code": "missing_meal_date",
                    "message": "Chưa đủ dữ liệu ngày bữa ăn để thống kê tháng."}
        session_date = getdate(session_doc.date)

        start_of_month = datetime.combine(
            session_date.replace(day=1),
            datetime.min.time()
        )
        end_of_month = datetime.combine(
            (session_date.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1),
            datetime.max.time()
        )

        # The Vote roster is a restated meal-month report, not an as-of cash
        # statement or today's wallet. Follow the inherited active-meal Excel
        # convention; use actual original Pay (including legacy linked Pay
        # with no session) rather than a mutable menu price. Keep the personal
        # wallet unchanged and independently visible in its own history.
        # The linked Lunch Session date is the actual meal day; only old rows
        # without a session date fall back to the inherited noon rule.
        rows = frappe.db.sql("""
            WITH report_window AS (
                SELECT %s AS start_at, %s AS end_at
            ), visible_users AS (
                SELECT DISTINCT lo.zalo_user
                FROM `tabLunch Order` lo
                LEFT JOIN `tabZalo User Map` zum ON lo.zalo_user = zum.name
                WHERE lo.session = %s AND lo.is_active = 1
                    AND (%s IS NULL OR lo.zalo_user = %s)
            """ + roster_filter + """
            ), relevant_orders AS (
                SELECT scoped.name, scoped.zalo_user, scoped.session, scoped.menu_item,
                    COALESCE(DATE(meal_session.date), DATE(DATE_ADD(scoped.created_at, INTERVAL CASE
                        WHEN TIME(scoped.created_at) > '12:00:00' THEN 1 ELSE 0 END DAY))) AS meal_day
                FROM `tabLunch Order` scoped
                INNER JOIN visible_users visible ON visible.zalo_user = scoped.zalo_user
                LEFT JOIN `tabLunch Session` meal_session ON meal_session.name = scoped.session
                CROSS JOIN report_window bounds
                WHERE scoped.is_active = 1
                    AND (scoped.session = %s OR (meal_session.date IS NULL AND scoped.created_at IS NULL)
                        OR COALESCE(DATE(meal_session.date), DATE(DATE_ADD(scoped.created_at, INTERVAL CASE
                            WHEN TIME(scoped.created_at) > '12:00:00' THEN 1 ELSE 0 END DAY)))
                        <= DATE(bounds.end_at))
            ), order_ledger AS (
                SELECT t.reference AS order_id,
                    SUM(CASE WHEN t.type = 'Pay' AND rev.name IS NULL AND comp.name IS NULL
                        THEN 1 ELSE 0 END) AS original_pays,
                    MAX(CASE WHEN t.type = 'Pay' AND rev.name IS NULL AND comp.name IS NULL
                        THEN t.amount ELSE NULL END) AS original_amount,
                    SUM(CASE WHEN
                        t.zalo_user = scoped.zalo_user AND t.amount IS NOT NULL
                        AND (NULLIF(t.session, '') IS NULL OR t.session = scoped.session)
                        AND (
                            (rev.name IS NULL AND comp.name IS NULL
                                AND t.type = 'Pay' AND t.amount <= 0)
                            OR (peer.reference = t.reference AND peer.zalo_user = scoped.zalo_user
                                AND (NULLIF(peer.session, '') IS NULL OR peer.session = scoped.session)
                                AND peer.amount = -t.amount
                                AND (
                                    (rev.name IS NOT NULL AND comp.name IS NULL
                                        AND rev.lunch_order = scoped.name AND t.type = 'Refund'
                                        AND t.amount >= 0 AND peer.type = 'Pay')
                                    OR (comp.name IS NOT NULL AND rev.name IS NULL
                                        AND comp.lunch_order = scoped.name AND t.type = 'Pay'
                                        AND t.amount <= 0 AND peer.type = 'Refund')
                                )
                            )
                        ) THEN 0 ELSE 1 END) AS invalid_links,
                    MIN(CASE WHEN t.type = 'Refund' THEN t.amount END) AS min_refund,
                    MAX(CASE WHEN t.type = 'Refund' THEN t.amount END) AS max_refund,
                    SUM(t.amount) AS net_amount
                FROM `tabTransaction` t
                INNER JOIN relevant_orders scoped ON scoped.name = t.reference
                LEFT JOIN `tabLunch Undo Transaction` rev ON rev.original_transaction = t.name
                LEFT JOIN `tabLunch Undo Transaction` comp ON comp.compensating_transaction = t.name
                LEFT JOIN `tabTransaction` peer ON peer.name =
                    COALESCE(rev.compensating_transaction, comp.original_transaction)
                GROUP BY t.reference
            ), effective_prices AS (
                SELECT order_id,
                    CASE WHEN original_pays = 1 AND original_amount <= 0
                        AND invalid_links = 0 AND net_amount = original_amount
                        AND (min_refund IS NULL OR (min_refund = -original_amount AND max_refund = -original_amount))
                        THEN -original_amount ELSE NULL END AS actual_price
                FROM order_ledger
            ), priced_orders AS (
                SELECT o.name, o.zalo_user, o.meal_day,
                    CASE WHEN p.order_id IS NULL THEN menu.price ELSE p.actual_price END AS price,
                    CASE WHEN p.order_id IS NULL THEN 1 ELSE 0 END AS price_legacy_estimate,
                    CASE WHEN (p.order_id IS NOT NULL AND p.actual_price IS NULL)
                        OR (p.order_id IS NULL AND (menu.price IS NULL OR menu.price < 0))
                        THEN 1 ELSE 0 END AS price_invalid
                FROM relevant_orders o
                LEFT JOIN effective_prices p ON p.order_id = o.name
                LEFT JOIN `tabLunch Menu Item` menu ON menu.name = o.menu_item
            ), order_summary AS (
                SELECT p.zalo_user,
                    SUM(CASE WHEN p.meal_day BETWEEN DATE(bounds.start_at) AND DATE(bounds.end_at)
                        THEN 1 ELSE 0 END) AS monthly_order_count,
                    SUM(CASE WHEN p.meal_day BETWEEN DATE(bounds.start_at) AND DATE(bounds.end_at)
                        THEN p.price ELSE 0 END) AS monthly_food_cost,
                    SUM(CASE WHEN p.meal_day BETWEEN DATE(bounds.start_at) AND DATE(bounds.end_at)
                        THEN p.price_legacy_estimate ELSE 0 END) AS monthly_legacy_price_orders,
                    SUM(CASE WHEN p.meal_day BETWEEN DATE(bounds.start_at) AND DATE(bounds.end_at)
                        THEN p.price_invalid ELSE 0 END) AS monthly_invalid_prices,
                    SUM(CASE WHEN p.meal_day < DATE(bounds.start_at) THEN p.price ELSE 0 END) AS earlier_food_cost,
                    SUM(CASE WHEN p.meal_day < DATE(bounds.start_at) THEN p.price_legacy_estimate ELSE 0 END) AS earlier_legacy_prices,
                    SUM(CASE WHEN p.meal_day < DATE(bounds.start_at) THEN p.price_invalid ELSE 0 END) AS earlier_invalid_prices,
                    SUM(CASE WHEN p.meal_day IS NULL THEN 1 ELSE 0 END) AS undated_orders
                FROM priced_orders p CROSS JOIN report_window bounds
                GROUP BY p.zalo_user
            ), deposit_summary AS (
                SELECT t.zalo_user,
                    SUM(CASE WHEN t.type = 'Deposit' AND t.date < bounds.start_at
                        THEN t.amount ELSE 0 END) AS earlier_deposits,
                    SUM(CASE WHEN t.type = 'Deposit' AND t.date BETWEEN bounds.start_at AND bounds.end_at
                        THEN t.amount ELSE 0 END) AS monthly_deposit_amount,
                    SUM(CASE WHEN t.type = 'Deposit' AND (t.date IS NULL
                        OR (t.amount IS NULL AND t.date <= bounds.end_at)) THEN 1 ELSE 0 END) AS unknown_deposits,
                    SUM(CASE WHEN t.amount IS NULL THEN 1 ELSE 0 END) AS unknown_ledger_amounts,
                    SUM(t.amount) AS actual_ledger_total
                FROM `tabTransaction` t
                INNER JOIN visible_users visible ON visible.zalo_user = t.zalo_user
                CROSS JOIN report_window bounds
                GROUP BY t.zalo_user
            )
            SELECT
                lo.name AS order_id,
                zum.real_name AS voter_name,
                zum.full_name AS zalo_name,
                lmi.item_name AS menu_item_name,
                CASE WHEN pay.order_id IS NULL THEN lmi.price ELSE pay.actual_price END AS price,
                CASE WHEN pay.order_id IS NULL THEN 1 ELSE 0 END AS price_legacy_estimate,
                CASE WHEN (pay.order_id IS NOT NULL AND pay.actual_price IS NULL)
                    OR (pay.order_id IS NULL AND (lmi.price IS NULL OR lmi.price < 0))
                    THEN 1 ELSE 0 END AS price_invalid,
                lo.created_at,
                CASE
                    WHEN ROW_NUMBER() OVER (
                        PARTITION BY lo.zalo_user
                        ORDER BY lo.created_at ASC, lo.creation ASC
                    ) > 1 THEN 'Đăng ký thêm'
                    ELSE ''
                END AS note,
                COALESCE(wallet.balance, 0) AS wallet_balance,
                CASE WHEN COALESCE(order_summary.earlier_invalid_prices, 0) > 0
                    OR COALESCE(order_summary.undated_orders, 0) > 0 OR COALESCE(deposit_summary.unknown_deposits, 0) > 0
                    THEN NULL
                    ELSE COALESCE(deposit_summary.earlier_deposits, 0) - COALESCE(order_summary.earlier_food_cost, 0)
                    END AS beginning_balance,
                CASE WHEN COALESCE(order_summary.earlier_invalid_prices, 0) > 0
                    OR COALESCE(order_summary.undated_orders, 0) > 0 OR COALESCE(deposit_summary.unknown_deposits, 0) > 0
                    THEN NULL
                    ELSE COALESCE(deposit_summary.earlier_deposits, 0) - COALESCE(order_summary.earlier_food_cost, 0)
                        + COALESCE(deposit_summary.monthly_deposit_amount, 0) - COALESCE(order_summary.monthly_food_cost, 0)
                    END AS period_end_balance,
                CASE WHEN COALESCE(order_summary.earlier_legacy_prices, 0) > 0
                    OR wallet.balance IS NULL OR wallet.balance <> COALESCE(deposit_summary.actual_ledger_total, 0)
                    OR COALESCE(deposit_summary.unknown_ledger_amounts, 0) > 0 THEN 1 ELSE 0 END AS opening_balance_estimated,
                CASE WHEN COALESCE(order_summary.earlier_legacy_prices, 0) > 0
                    OR COALESCE(order_summary.monthly_legacy_price_orders, 0) > 0
                    OR wallet.balance IS NULL OR wallet.balance <> COALESCE(deposit_summary.actual_ledger_total, 0)
                    OR COALESCE(deposit_summary.unknown_ledger_amounts, 0) > 0 THEN 1 ELSE 0 END AS period_balance_estimated,
                CASE WHEN COALESCE(order_summary.undated_orders, 0) > 0 THEN NULL
                    ELSE COALESCE(order_summary.monthly_order_count, 0) END AS monthly_order_count,
                CASE WHEN COALESCE(order_summary.undated_orders, 0) > 0 THEN NULL
                    ELSE COALESCE(order_summary.monthly_food_cost, 0) END AS monthly_food_cost,
                COALESCE(order_summary.monthly_legacy_price_orders, 0) AS monthly_legacy_price_orders,
                COALESCE(order_summary.monthly_invalid_prices, 0) AS monthly_invalid_prices,
                CASE WHEN COALESCE(deposit_summary.unknown_deposits, 0) > 0 THEN NULL
                    ELSE COALESCE(deposit_summary.monthly_deposit_amount, 0) END AS monthly_deposit_amount
            FROM `tabLunch Order` lo
            LEFT JOIN `tabZalo User Map` zum ON lo.zalo_user = zum.name
            LEFT JOIN `tabLunch Menu Item` lmi ON lo.menu_item = lmi.name
            LEFT JOIN effective_prices pay ON pay.order_id = lo.name
            LEFT JOIN `tabLunch Wallet` wallet ON wallet.zalo_user = lo.zalo_user
            LEFT JOIN order_summary ON order_summary.zalo_user = lo.zalo_user
            LEFT JOIN deposit_summary ON deposit_summary.zalo_user = lo.zalo_user
            WHERE lo.session = %s
                AND lo.is_active = 1
                AND (%s IS NULL OR lo.zalo_user = %s)
            """ + roster_filter + """
            ORDER BY lo.created_at DESC, lo.creation DESC
        """, (
            start_of_month, end_of_month,
            session, owner, owner, *roster_args,  # visible users
            session,                           # include selected-session rows
            session, owner, owner, *roster_args,
        ), as_dict=True)

        if any(row.pop("price_invalid", 0) or row.pop("monthly_invalid_prices", 0) for row in rows):
            logger.error("[GET_SESSION_VOTES] Invalid linked meal ledger")
            return {"success": False, "message": "Không thể đối chiếu giao dịch bữa ăn. Vui lòng thử lại."}
        for row in rows:
            row.update(person_names.fields({"real_name":row.get("voter_name"),"full_name":row.get("zalo_name")}))
        return {"success": True, "data": rows}
    except Exception:
        frappe.clear_messages()
        logger.error("[GET_SESSION_VOTES] Could not load authorized roster")
        return {"success": False, "message": "Không thể tải danh sách đăng ký. Vui lòng thử lại."}

@frappe.whitelist(allow_guest=True)
def get_my_session_transactions(zalo_id=None, session=None, from_date=None, to_date=None, page=1, page_size=10):
    from food_order_app.verified_web import derive_id

    zalo_id = derive_id("daily", session, zalo_id)
    try:
        if not zalo_id:
            return {"success": False, "message": "Thiếu thông tin tham số"}

        user = frappe.db.get_value("Zalo User Map", {"zalo_id": zalo_id}, "name")
        if not user:
            return {"success": False, "message": "Người dùng không tồn tại"}

        voter_data = frappe.db.get_value(
            "Zalo User Map",
            user,
            ["full_name", "real_name", "zalo_id"],
            as_dict=True,
        )

        wallet_balance = frappe.db.get_value("Lunch Wallet", {"zalo_user": user}, "balance") or 0

        filters = [
            "t.zalo_user = %s",
            "NOT (t.type = 'Refund' AND t.description LIKE N'Hoàn tiền cho %% đơn hàng đã hủy')"
        ]
        args = [user]

        if from_date:
            filters.append("DATE(t.date) >= %s")
            args.append(from_date)
        if to_date:
            filters.append("DATE(t.date) <= %s")
            args.append(to_date)

        where_clause = " AND ".join(filters)
        
        # Xử lý phân trang
        page = max(1, int(page or 1))
        page_size = min(100, max(1, int(page_size or 10)))
        offset = (page - 1) * page_size

        # 1. Lấy tổng số bản ghi
        total = frappe.db.sql(
            f"SELECT COUNT(*) FROM `tabTransaction` t LEFT JOIN `tabLunch Order` lo ON t.reference = lo.name AND lo.is_active = 1 AND lo.zalo_user = t.zalo_user AND (NULLIF(t.session, '') IS NULL OR lo.session = t.session) WHERE {where_clause} AND (t.type != 'pay' OR lo.name IS NOT NULL)",
            tuple(args),
        )[0][0] or 0

        # 2. Truy vấn dữ liệu (Lưu ý dấu %% để fix lỗi bạn gặp)
        query = f"""
            SELECT
                t.name AS transaction_id,
                zu.full_name AS user_real_name,
                zu.real_name AS user_zalo_name,
                CASE 
                    WHEN t.type = 'pay' THEN N'Trả tiền'
                    WHEN t.type = 'deposit' THEN N'Nạp tiền'
                    WHEN t.type = 'refund' THEN N'Hoàn tiền'
                    ELSE t.type 
                END AS transaction_type_vn,
                t.amount,
                CASE 
                    WHEN t.type = 'pay' AND lo.name IS NOT NULL 
                    THEN CONCAT(
                        N'Trừ tiền cho bữa ăn ngày ',
                        DATE_FORMAT(
                            COALESCE(NULLIF(ls.date, '0000-00-00'), DATE_ADD(
                                lo.created_at,
                                INTERVAL (TIME(lo.created_at) > '12:00:00') DAY
                            )),
                            '%%d/%%m/%%Y'
                        )
                    )
                    ELSE t.description 
                END AS display_description,
                t.date AS registration_time,
                t.creation AS operation_time,
                COALESCE(lmi.item_name, '') AS menu_item_name,
                SUM(t.amount) OVER (PARTITION BY t.zalo_user ORDER BY t.date ASC, t.name ASC) AS running_balance
            FROM `tabTransaction` t
            LEFT JOIN `tabZalo User Map` zu ON t.zalo_user = zu.name
            LEFT JOIN `tabLunch Order` lo ON t.reference = lo.name AND lo.is_active = 1
                AND lo.zalo_user = t.zalo_user
                AND (NULLIF(t.session, '') IS NULL OR lo.session = t.session)
            LEFT JOIN `tabLunch Menu Item` lmi ON lo.menu_item = lmi.name
            LEFT JOIN `tabLunch Session` ls ON ls.name = lo.session
            WHERE {where_clause} AND (t.type != 'pay' OR lo.name IS NOT NULL)
            ORDER BY t.date DESC, t.name DESC
            LIMIT %s OFFSET %s
        """
        
        selection_args = args + [page_size, offset]

        all_rows = frappe.db.sql(query, tuple(selection_args), as_dict=True)
        for row in all_rows:
            row.update(person_names.fields({"real_name":row.get("user_zalo_name"),"full_name":row.get("user_real_name")}))
            row["display_description"]=person_names.transaction_description(row.get("display_description"))

        return {
            "success": True,
            "data": all_rows,
            "voter_name": voter_data.get("full_name") if voter_data else "",
            **person_names.fields(voter_data),
            "wallet_balance": float(wallet_balance),
            "page": page,
            "page_size": page_size,
            "total": total,
        }
    except Exception as exc:
        # Do not expose exception details or queued Frappe messages to the website.
        frappe.clear_messages()
        logger.error("[GET_MY_SESSION_TRANSACTIONS] failed; error_type=%s", type(exc).__name__)
        return {"success": False, "message": "Không tải được lịch sử giao dịch. Vui lòng thử lại."}


@frappe.whitelist()
def update_wallet_on_transaction(doc, method=None):
    # Khi import bulk, có thể set frappe.flags.skip_update_wallet = True để bỏ qua cập nhật số dư
    if getattr(frappe.flags, "skip_update_wallet", False):
        return

    wallet = frappe.get_doc("Lunch Wallet", {"zalo_user": doc.zalo_user}, for_update=True)
    
    if not wallet:
        frappe.throw(f"Không tìm thấy ví cho người dùng {doc.zalo_user}")
    
    new_balance = wallet.balance + doc.amount

    wallet.balance = new_balance
    wallet.updated_at = frappe.utils.now_datetime()
    wallet.save(ignore_permissions=True)

    frappe.msgprint(f"Ví người dùng đã được cập nhật. Số dư: {new_balance:,.0f}đ")	

# =========================
# AUTO SESSION DAILY RENEWAL
# =========================

def zalo_log(title, data):
    """
    Log chuẩn cho ERPNext/Frappe
    """
    try:
        if isinstance(data, (dict, list)):
            data = json.dumps(data, indent=2, ensure_ascii=False)

        frappe.log_error(
            title=title,
            message=str(data)
        )

    except Exception:
        frappe.log_error(
            title="Zalo Log Error",
            message=traceback.format_exc()
        )

def refresh_zalo_tokens():
    from food_order_app import secure_oa
    if secure_oa.required(frappe.conf):return None

    try:

        zalo_log("ZALO REFRESH", "Start refresh token")

        config = frappe.db.sql("""
            SELECT
                name,
                app_id,
                secret_key,
                refresh_token
            FROM `tabZalo Config`
            LIMIT 1
        """, as_dict=True)

        if not config:

            zalo_log(
                "ZALO REFRESH ERROR",
                "Không tìm thấy config"
            )

            return None

        config = config[0]

        doc_name = config["name"]

        url = "https://oauth.zaloapp.com/v4/oa/access_token"

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "secret_key": config["secret_key"]
        }

        payload = {
            "refresh_token": config["refresh_token"],
            "app_id": config["app_id"],
            "grant_type": "refresh_token"
        }

        # Refresh credentials and response body must never be written to Error Log.
        zalo_log("ZALO REFRESH REQUEST", "Requesting token refresh")

        response = requests.post(
            url,
            headers=headers,
            data=payload,
            timeout=30
        )

        zalo_log("ZALO REFRESH HTTP STATUS", response.status_code)


        try:
            res_data = response.json()

        except Exception as exc:

            zalo_log("ZALO REFRESH JSON ERROR", f"error_type={type(exc).__name__}")

            return None

        # SUCCESS
        if "access_token" in res_data:

            new_at = res_data.get("access_token")
            new_rt = res_data.get("refresh_token")

            frappe.db.sql("""
                UPDATE `tabZalo Config`
                SET
                    access_token = %s,
                    refresh_token = %s
                WHERE name = %s
            """, (
                new_at,
                new_rt,
                doc_name
            ))

            frappe.db.commit()

            zalo_log(
                "ZALO REFRESH SUCCESS",
                "Token updated successfully"
            )

            return new_at

        # FAIL
        else:

            zalo_log("ZALO REFRESH FAILED", "Provider did not return an access token")

            return None

    except Exception as exc:

        zalo_log("ZALO REFRESH SYSTEM ERROR", f"error_type={type(exc).__name__}")

        return None
    
def call_zalo_api(endpoint, method="GET", data=None):
    from food_order_app import secure_oa
    if secure_oa.required(frappe.conf):return {"error": -1, "message": "Legacy OA transport unavailable"}

    try:

        zalo_log("ZALO API START", {
            "endpoint": endpoint,
            "method": method,
            "payload": data
        })

        # lấy access token
        at_result = frappe.db.sql("""
            SELECT access_token
            FROM `tabZalo Config`
            LIMIT 1
        """)

        if not at_result:

            zalo_log(
                "ZALO API ERROR",
                "Không tìm thấy access token"
            )

            return {
                "error": -1,
                "message": "No Config Found"
            }

        access_token = at_result[0][0]

        headers = {
            "access_token": access_token
        }

        # CALL API
        if method.upper() == "GET":

            response = requests.get(
                endpoint,
                headers=headers,
                timeout=30
            )

        else:

            response = requests.post(
                endpoint,
                headers=headers,
                json=data,
                timeout=30
            )

        zalo_log("ZALO API STATUS", response.status_code)

        zalo_log("ZALO API RAW RESPONSE", response.text)

        try:
            response_data = response.json()

        except Exception:

            zalo_log(
                "ZALO API JSON ERROR",
                response.text
            )

            return {
                "error": -1,
                "message": "Invalid JSON"
            }

        zalo_log("ZALO API RESPONSE JSON", response_data)

        # TOKEN EXPIRED
        if response_data.get("error") == -216:

            zalo_log(
                "ZALO TOKEN EXPIRED",
                "Start refresh token"
            )

            new_access_token = refresh_zalo_tokens()

            if not new_access_token:

                zalo_log(
                    "ZALO REFRESH FAILED",
                    "Không refresh được token"
                )

                return {
                    "error": -216,
                    "message": "Refresh failed"
                }

            headers["access_token"] = new_access_token

            zalo_log(
                "ZALO RETRY API",
                "Retry with new token"
            )

            # retry
            if method.upper() == "GET":

                response = requests.get(
                    endpoint,
                    headers=headers,
                    timeout=30
                )

            else:

                response = requests.post(
                    endpoint,
                    headers=headers,
                    json=data,
                    timeout=30
                )

            zalo_log(
                "ZALO RETRY STATUS",
                response.status_code
            )

            zalo_log(
                "ZALO RETRY RAW RESPONSE",
                response.text
            )

            try:
                response_data = response.json()

            except Exception:

                zalo_log(
                    "ZALO RETRY JSON ERROR",
                    response.text
                )

                return {
                    "error": -1
                }

            zalo_log(
                "ZALO RETRY RESPONSE JSON",
                response_data
            )

        return response_data

    except Exception:

        zalo_log(
            "ZALO API SYSTEM ERROR",
            traceback.format_exc()
        )

        return {
            "error": -1
        }

def send_zalo_vote_link_group(message):

    url = "https://openapi.zalo.me/v3.0/oa/group/message"

    payload = {
        "recipient": {
            "group_id": GROUP_ID_ZALO
        },
        "message": {
            "text": message
        }
    }

    try:

        zalo_log(
            "ZALO GROUP SEND START",
            payload
        )

        response_data = call_zalo_api(
            endpoint=url,
            method="POST",
            data=payload
        )

        zalo_log(
            "ZALO GROUP FINAL RESPONSE",
            response_data
        )

        if response_data.get("error") == 0:

            zalo_log(
                "ZALO GROUP SUCCESS",
                "Gửi nhóm thành công"
            )

        else:

            zalo_log(
                "ZALO GROUP FAILED",
                response_data
            )

    except Exception:

        zalo_log(
            "ZALO GROUP SYSTEM ERROR",
            traceback.format_exc()
        )


@frappe.whitelist(allow_guest=True)
def check_and_renew_sessions():
    require_private_service("scheduler")
    try:
        
        today_date = add_days(getdate(), 1)

        existing_today = frappe.db.sql("""
            SELECT name
            FROM `tabLunch Session`
            WHERE date = %s
            LIMIT 1
        """, today_date)

        if existing_today:
            logger.info("Session for today already exists -> EXIT")
            return

        # lấy session gần nhất
        last_session = frappe.db.sql("""
            SELECT *
            FROM `tabLunch Session`
            ORDER BY creation DESC
            LIMIT 1
        """, as_dict=True)

        if not last_session:
            logger.info("No Lunch Session found")
            return

        last_session = last_session[0]

        # check hết hạn
        expired = frappe.db.sql("""
            SELECT name
            FROM `tabLunch Session`
            WHERE name=%s
            AND status='Open'
            AND end_date < %s
        """, (last_session["name"] , today_date))

        if not expired:
            logger.info("Session not expired")
            return

        logger.info(f"Session expired: {last_session['name']}")

        # đóng session cũ
        frappe.db.sql("""
            UPDATE `tabLunch Session`
            SET status='Closed'
            WHERE name=%s
        """, last_session["name"])

        # tạo session mới
        new_name = frappe.generate_hash(10)
        link = f"{BASE_URL or get_url()}/api/method/food_order_app.api.start_vote?session={new_name}"
        start_time = datetime.combine(getdate(), last_session["start_date"].time())
        end_time = datetime.combine(today_date, last_session["end_date"].time())

        frappe.db.sql("""
            INSERT INTO `tabLunch Session`
            (
                name,
                session_name,
                date,
                start_date,
                end_date,
                status,
                vote_link,
                created_by,
                creation,
                modified
            )
            VALUES (%s,%s,%s,%s,%s,'Open',%s,'Administrator',%s,%s)
        """, (
            new_name,
            f"Menu {today_date}",
            today_date,
            start_time,
            end_time,
            link,
            today_date,today_date
        ))

        logger.info(f"Created new session: {new_name}")

        # 5️⃣ copy menu từ session cũ
        frappe.db.sql("""
            INSERT INTO `tabLunch Session Menu`
            (
                name,
                parent,
                parenttype,
                parentfield,
                menu_item,
                creation,
                modified
            )
            SELECT
                UUID(),
                %s,
                'Lunch Session',
                'menu_items',
                menu_item,
                %s,
                %s
            FROM `tabLunch Session Menu`
            WHERE parent=%s
        """, (new_name, today_date, today_date, last_session["name"]))

        frappe.db.commit()

        message = f"🔔 Đã có lịch đăng ký ăn trưa ngày {today_date.strftime('%d/%m/%Y')}!\nKính mời anh/chị đăng ký tại:\n{link}"

        send_zalo_vote_link_group(message)

        logger.info("Database commit success")

    except Exception:

        error_trace = traceback.format_exc()

        logger.error(error_trace)

        frappe.log_error(
            title="check_and_renew_sessions failed",
            message=error_trace
        )

        frappe.db.rollback()

@frappe.whitelist(allow_guest=True)
def remind_vote_today():
    """
    Gửi tin nhắc lúc 7h sáng: 
    Đã có X người chọn món rồi, đừng quên bình chọn nhé!
    """
    require_private_service("scheduler")
    try:
        today_date = getdate()

        session = frappe.db.sql("""
            SELECT name, vote_link
            FROM `tabLunch Session`
            WHERE date=%s AND status='Open'
            LIMIT 1
        """, today_date, as_dict=True)

        if not session:
            logger.info("No open session for today -> EXIT")
            return

        session = session[0] 
        session_name = session["name"]
        vote_link = session["vote_link"]

        vote_count = frappe.db.sql("""
            SELECT COUNT(*) 
            FROM `tabLunch Order`
            WHERE session=%s AND is_active=1
        """, session_name)[0][0]

        message = (
            f"⏰ Nhắc hẹn đăng ký bữa trưa ngày {today_date.strftime('%d/%m/%Y')}!\n"
            f"Hiện tại đã có {vote_count} người đăng ký bữa rồi.\n"
            f"Đừng quên đăng ký tại đây nhé!\n"
            f"{vote_link}"
        )

        # gửi group zalo
        send_zalo_vote_link_group(message)

    except Exception:
        error = traceback.format_exc()
        logger.error(error)
        frappe.log_error("remind_vote_today failed", error)

@frappe.whitelist(allow_guest=True)
def remind_close_session():
    require_private_service("scheduler")
    try:
        today_date = getdate()

        session = frappe.db.sql("""
            SELECT name, vote_link
            FROM `tabLunch Session`
            WHERE date=%s AND status='Open'
            LIMIT 1
        """, today_date, as_dict=True)

        if not session:
            logger.info("No open session for today -> EXIT")
            return

        session = session[0] 
        session_name = session["name"]
        vote_link = session["vote_link"]

        vote_count = frappe.db.sql("""
            SELECT COUNT(*) 
            FROM `tabLunch Order`
            WHERE session=%s AND is_active=1
        """, session_name)[0][0]

        message = (
            f"⏰ Thông báo kết thúc phiên đặt bữa trưa ngày {today_date.strftime('%d/%m/%Y')}!\n"
            f"Hiện tại đã có {vote_count} lượt đăng ký ăn trưa.\n"
            f"Chúc anh chị có bữa trưa ngon miệng!\n"
            f"Anh chị có thể xem lịch sử đăng ký tại đây:\n"
            f"{vote_link}"
        )

        # gửi group zalo
        send_zalo_vote_link_group(message)

    except Exception:
        error = traceback.format_exc()
        logger.error(error)
        frappe.log_error("remind_vote_today failed", error)


# =========================
# ZALO GROUPS MANAGEMENT
# =========================
@frappe.whitelist(allow_guest=True)
def get_zalo_groups():
    require_private_service("works")
    try:
        endpoint = "https://openapi.zalo.me/v3.0/oa/group/getgroupsofoa"

        response = _call_zalo_api_with_proxy(endpoint, method="GET")

        if isinstance(response, dict) and response.get("error") == 0:
            groups = response.get("data", {}).get("groups", [])
            return {"success": True, "groups": groups}

        return {"success": False, "error": response}

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "get_zalo_groups failed")
        return {"success": False, "error": str(e)}
    
@frappe.whitelist(allow_guest=True)
def get_zalo_group_messages(group_id, offset=0, count=50):
    require_private_service("works")
    try:
        endpoint = "https://openapi.zalo.me/v3.0/oa/group/conversation"

        data = {
            "group_id": group_id,
            "offset": int(offset),
            "count": int(count)
        }

        response = _call_zalo_api_with_proxy(endpoint, method="POST", data=data)

        # =========================
        # CASE 1: API trả đúng format bạn gửi (data = list)
        # =========================
        if isinstance(response, dict) and response.get("error") == 0:
            messages = response.get("data", [])   # ⚠️ KHÔNG phải conversations

            return {
                "success": True,
                "messages": messages
            }

        # =========================
        # CASE 2: API trả trực tiếp list
        # =========================
        if isinstance(response, list):
            return {
                "success": True,
                "messages": response
            }

        # =========================
        # ERROR
        # =========================
        return {
            "success": False,
            "error": response
        }

    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "get_zalo_group_messages failed")
        return {"success": False, "error": str(e)}
    
def _get_works_zalo_config():
    from food_order_app import secure_oa
    if secure_oa.required(frappe.conf):return None
    config = frappe.db.sql("""
        SELECT name, app_id, secret_key, refresh_token, access_token, proxy_url
        FROM `tabZalo Config` 
        LIMIT 1
    """, as_dict=True)

    if not config:
        return None

    return config[0]


def _call_zalo_api_with_proxy(endpoint, method="GET", data=None):
    """
    Call Zalo API qua proxy (CHỈ dùng cho Works)
    method:
      - GET
      - POST       -> gửi form data
      - POST_JSON  -> gửi json body
    """
    try:
        config = _get_works_zalo_config()
        if not config:
            return {"error": -1, "message": "No config"}

        access_token = config.get("access_token")
        proxy_url = config.get("proxy_url")

        headers = {
            "access_token": access_token
        }

        proxies = None
        if proxy_url:
            proxies = {
                "http": proxy_url,
                "https": proxy_url,
            }

        if method == "GET":
            response = requests.get(
                endpoint,
                headers=headers,
                proxies=proxies,
                timeout=15
            ).json()

        elif method == "POST_JSON":
            response = requests.post(
                endpoint,
                headers=headers,
                json=data,
                proxies=proxies,
                timeout=15
            ).json()

        else:
            response = requests.post(
                endpoint,
                headers=headers,
                data=data,
                proxies=proxies,
                timeout=15
            ).json()

        # refresh token nếu cần
        if isinstance(response, dict) and response.get("error") == -216:
            new_at = refresh_zalo_tokens()
            if new_at:
                headers["access_token"] = new_at

                if method == "GET":
                    response = requests.get(
                        endpoint,
                        headers=headers,
                        proxies=proxies,
                        timeout=15
                    ).json()
                elif method == "POST_JSON":
                    response = requests.post(
                        endpoint,
                        headers=headers,
                        json=data,
                        proxies=proxies,
                        timeout=15
                    ).json()
                else:
                    response = requests.post(
                        endpoint,
                        headers=headers,
                        data=data,
                        proxies=proxies,
                        timeout=15
                    ).json()

        return response

    except Exception:
        frappe.log_error(traceback.format_exc(), "_call_zalo_api_with_proxy failed")
        return {"error": -1}

@frappe.whitelist(allow_guest=True)
def send_zalo_group_message_works(group_id, text):
    """
    Gửi tin nhắn vào nhóm Zalo qua proxy (chỉ dùng cho Works)
    """
    require_private_service("works")
    try:
        endpoint = "https://openapi.zalo.me/v3.0/oa/group/message"

        data = {
            "recipient": {
                "group_id": group_id
            },
            "message": {
                "text": text
            }
        }

        response = _call_zalo_api_with_proxy(endpoint, method="POST_JSON", data=data)

        if isinstance(response, dict) and response.get("error") == 0:
            logger.info(f"[Zalo Works Reply] Gửi phản hồi thành công tới nhóm {group_id}")
            return {"success": True, "data": response}

        logger.error(f"[Zalo Works Reply] Gửi phản hồi thất bại: {response}")
        return {"success": False, "error": response}

    except Exception as e:
        logger.error(f"[Zalo Works Reply] Lỗi hệ thống: {str(e)}")
        frappe.log_error(frappe.get_traceback(), "send_zalo_group_message_works failed")
        return {"success": False, "error": str(e)}
