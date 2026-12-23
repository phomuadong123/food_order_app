"""VPTUTQ deliberately does not expose the VNPT optional HTTP identity exchange."""
import os
from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from food_order_app.lunch_extensions import vote_auth


class TestVoteAuthSession(FrappeTestCase):
    def test_http_handoff_is_not_exposed_by_optional_vnpt_setting(self):
        with patch.dict(os.environ, {"LUNCH_EXTENSIONS_HTTP_AUTH_ENABLED": "on"}):
            for route in ("begin_http_vote_oauth", "prepare_http_vote_handoff", "complete_http_vote_handoff"):
                self.assertFalse(callable(getattr(vote_auth, route, None)), route)
