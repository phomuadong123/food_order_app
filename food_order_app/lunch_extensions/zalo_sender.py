"""Zalo OA transport used only by lunch extension notifications."""

import frappe
import requests


class DeliveryRejected(Exception):
    """The message was not sent or was explicitly rejected."""


class DeliveryUnknown(Exception):
    """The provider may have accepted the message, but did not confirm it."""


def _bound_daily_send(raw_uid, text, timeout, profile_name, current_recipient):
    """Resolve a *claimed daily notice* without granting a follower any authority."""
    from food_order_app.vptutq_events.follower_provider import Hold, Provider, approved_settings
    from food_order_app.vptutq_events.oa_identity import recipient

    settings = approved_settings()
    if not settings:
        raise DeliveryRejected("verified OA account unavailable")

    def snapshot():
        # Only used after the worker durably committed the claim. Never hold
        # role/map locks, a token read snapshot or a business tx over HTTP.
        try:
            if approved_settings() != settings or current_recipient() != raw_uid:
                raise DeliveryRejected("daily recipient or account no longer eligible")
            profile = frappe.db.get_value("Zalo User Map", profile_name,
                ("name", "zalo_id", "is_active", "oa_follower"), as_dict=True)
            if (not profile or profile.name != profile_name or profile.zalo_id != raw_uid
                    or not profile.is_active or not profile.oa_follower):
                raise DeliveryRejected("daily recipient not active and verified")
            observation = frappe.db.get_value("VPTUTQ OA Follower", {
                "state": "Linked", "linked_map": profile.name, "app_uid": raw_uid,
                "account_scope": settings.scope,
            }, ("name", "oa_uid"), as_dict=True)
            # A newly linked profile NEVER falls back to its raw login ID,
            # even if its binding disappears or both numeric IDs are equal.
            if (not observation or not observation.oa_uid
                    or recipient(profile, require_account=True, settings=settings) != observation.oa_uid):
                raise DeliveryRejected("verified recipient binding unavailable")
            configs = frappe.get_all("Zalo Config", fields=["name", "app_id", "access_token", "need_relogin"], limit=2)
            row = configs[0] if len(configs) == 1 else {}
            token = row.get("access_token")
            if (row.get("name") != settings.config or row.get("app_id") != settings.app_id
                    or row.get("need_relogin") or not token):
                raise DeliveryRejected("daily OA configuration does not match verified account")
            return observation.name, observation.oa_uid, token
        finally:
            frappe.db.rollback()

    pinned = snapshot()
    probe = Provider(settings)
    try:
        # A successful read-only getoa with the SAME credential pins the OA.
        # Do not scan followers, refresh tokens or call any business helper.
        try:
            probe.verify_account()
        except Hold:
            raise DeliveryRejected("OA account could not be verified; no message sent") from None
        if probe.token != pinned[2]:
            raise DeliveryRejected("OA credential changed before sending")
    finally:
        probe.close()

    def recheck():
        if snapshot() != pinned:
            raise DeliveryRejected("recipient binding or OA credential changed before sending")

    with requests.Session() as client:
        client.trust_env = False
        return _post_message(pinned[1], text, pinned[2], timeout, client.post, recheck)


def send_zalo_message(zalo_id, message_text, *, timeout=15, profile_name=None, current_recipient=None):
    """Preserve unbound legacy delivery; scoped addressing is worker-only."""
    from food_order_app import secure_oa
    if secure_oa.required(getattr(frappe,"conf",{})):
        from food_order_app.secure_oa_text import deliver
        return deliver(profile_name,zalo_id,message_text,current_recipient)
    from food_order_app.vptutq_events.oa_identity import legacy_allowed
    # A Desk rebind can change the login UID without changing the immutable
    # follower observation. Classify by the exact claimed map as well as UID.
    map_bound = profile_name and frappe.db.get_value("VPTUTQ OA Follower",
        {"state": "Linked", "linked_map": profile_name}, "name") is not None
    if map_bound or not legacy_allowed(zalo_id):
        if not profile_name or not callable(current_recipient):
            raise DeliveryRejected("verified event identity requires scoped OA transport")
        return _bound_daily_send(zalo_id, message_text, timeout, profile_name, current_recipient)
    configs = frappe.get_all("Zalo Config", fields=["access_token", "need_relogin"], limit=2)
    if len(configs) != 1 or configs[0].get("need_relogin"):
        raise DeliveryRejected("OA configuration missing, ambiguous or needs authorization")
    token = (configs[0].get("access_token") or "").strip()
    if not token:
        raise DeliveryRejected("missing access token")
    return _post_message(zalo_id, message_text, token, timeout, requests.post)


def _post_message(zalo_id, message_text, token, timeout, post, recheck=None):
    for attempt in range(3):
        if recheck:
            recheck()
        try:
            response = post(
                "https://openapi.zalo.me/v2.0/oa/message",
                json={"recipient": {"user_id": zalo_id}, "message": {"text": message_text}},
                headers={"access_token": token, "Content-Type": "application/json"},
                timeout=timeout, allow_redirects=False,
            )
            break
        except requests.ConnectTimeout:
            # Requests explicitly documents ConnectTimeout as safe to retry.
            if attempt == 2:
                raise DeliveryRejected("connection timed out before send") from None
        except requests.RequestException:
            raise DeliveryUnknown("connection lost or response timed out") from None
    if response.status_code in (400, 401, 403, 404, 422):
        raise DeliveryRejected("provider rejected HTTP request")
    if not 200 <= response.status_code < 300:
        raise DeliveryUnknown("provider HTTP outcome unknown")
    try:
        result = response.json()
    except ValueError:
        raise DeliveryUnknown("provider response invalid") from None
    if not isinstance(result, dict) or "error" not in result:
        raise DeliveryUnknown("provider response unconfirmed")
    code = result["error"]
    if isinstance(code, bool) or not (isinstance(code, int) or (isinstance(code, str) and code.lstrip("-").isdigit())):
        raise DeliveryUnknown("provider response unconfirmed")
    if int(code) != 0:
        raise DeliveryRejected("provider rejected message")
    return result
