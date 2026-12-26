"""Fail-closed prerequisites for the separate VPTUTQ release."""
import ipaddress
import os
from urllib.parse import urlsplit

import frappe

from food_order_app.lunch_extensions.vote_auth import vote_oauth_origin


def isolated_demo():
    """Conservative production-transport cutoff. Never authorizes a user or request."""
    site = str(getattr(frappe.local, "site", "")).lower()
    return bool(
        site == "localhost" or site.endswith(".localhost") or frappe.conf.get("vptutq_demo")
        or any(os.environ.get(key, "") not in ("", "0")
               for key in ("VPTUTQ_LOCAL_CONFERENCE_DEMO", "VPTUTQ_PRESENTATION"))
    )


def strict_web_enabled():
    return not isolated_demo() and frappe.conf.get("vptutq_verified_web") is True


def production_origin():
    if not strict_web_enabled():
        return None
    origin = vote_oauth_origin(os.environ.get("BASE_URL"))
    if not origin or vote_oauth_origin(frappe.conf.get("host_name")) != origin:
        return None
    hostname = urlsplit(origin).hostname
    if hostname == "localhost" or hostname.endswith(".localhost") or "." not in hostname:
        return None
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return origin
    return None
