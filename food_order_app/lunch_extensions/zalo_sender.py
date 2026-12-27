"""Zalo OA transport used only by lunch extension notifications."""

import frappe
import requests


class DeliveryRejected(Exception):
    """The message was not sent or was explicitly rejected."""


class DeliveryUnknown(Exception):
    """The provider may have accepted the message, but did not confirm it."""


def send_zalo_message(zalo_id, message_text, *, timeout=15):
    """Send using the site's existing OA configuration and Payment's payload."""
    from food_order_app.vptutq_events.oa_identity import legacy_allowed
    if not legacy_allowed(zalo_id):
        raise DeliveryRejected("verified event identity requires scoped OA transport")
    configs = frappe.get_all("Zalo Config", fields=["access_token", "need_relogin"], limit=2)
    if len(configs) != 1 or configs[0].get("need_relogin"):
        raise DeliveryRejected("OA configuration missing, ambiguous or needs authorization")
    token = (configs[0].get("access_token") or "").strip()
    if not token:
        raise DeliveryRejected("missing access token")
    for attempt in range(3):
        try:
            response = requests.post(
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
