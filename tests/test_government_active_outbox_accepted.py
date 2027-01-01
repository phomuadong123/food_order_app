"""Pure exact existing native daily outbox state handling; no provider/site."""
import ast,datetime,json,pathlib,types,unittest
from unittest.mock import Mock,patch
from food_order_app import secure_oa
ROOT=pathlib.Path(__file__).resolve().parents[1]
class OutboxAcceptance(unittest.TestCase):
 def invoke(self,outcome):
  class FakeRejected(Exception):pass
  class FakeUnknown(Exception):pass
  doc=types.SimpleNamespace(payload=json.dumps({"daily_notice_version":1,"session":"synthetic-session","message":"Synthetic","vote_url":"/vote"}),
      recipient_zalo_user="synthetic-map")
  fr=types.SimpleNamespace(conf={},db=types.SimpleNamespace(sql=Mock(return_value=[types.SimpleNamespace(status="Queued")]),set_value=Mock(),commit=Mock(),rollback=Mock()),
      get_doc=Mock(return_value=doc),log_error=Mock())
  def send(*a,**k):
   # Actual durable existing claim has committed prior to one wire.
   self.assertEqual(fr.db.commit.call_count,1)
   self.assertEqual(fr.db.set_value.call_args.args[2]["status"],"Failed")
   return outcome
  ctx={"frappe":fr,"json":json,"now":lambda:datetime.datetime(2027,1,1,8),"send_zalo_message":Mock(side_effect=send),
       "_transport_mode":lambda:"zalo","_recipient_is_deliverable":lambda x:"synthetic-user","_vote_url":lambda x:"/vote",
       "DeliveryRejected":FakeRejected,"DeliveryUnknown":FakeUnknown}
  tree=ast.parse((ROOT/"food_order_app/lunch_extensions/notifications.py").read_bytes())
  fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef)and x.name=="deliver_outbox_notification")
  exec(compile(ast.Module(body=[fn],type_ignores=[]),"<native-outbox>","exec"),ctx)
  with patch.object(secure_oa,"required",return_value=True):result=ctx["deliver_outbox_notification"]("synthetic-notice")
  self.assertEqual(ctx["send_zalo_message"].call_count,1)
  return result,fr
 def test_active_ack_without_id_is_accepted_not_delivered_failed_or_retryable(self):
  outcome={"state":"acknowledged","reason":"provider_ack_missing_documented_id","transport":"zalo-v2-government-active-text",
      "verified":False,"attempted":True,"fee_accounting_verified":False}
  result,fr=self.invoke(outcome)
  self.assertEqual(result,{"accepted":True,"delivered":False,"outcome":"acknowledged"})
  last=fr.db.set_value.call_args.args[2]
  self.assertEqual(last["status"],"Accepted");self.assertFalse(json.loads(last["payload"])["delivery"]["verified_delivery"])
  fr.log_error.assert_not_called()
 def test_other_secure_ack_and_actual_verified_behavior_unchanged(self):
  outcome={"state":"acknowledged","reason":"provider_ack_not_verified","verified":False}
  result,fr=self.invoke(outcome);self.assertEqual(fr.db.set_value.call_args.args[2]["status"],"Failed")
  outcome={"state":"verified","reason":"exact_history","verified":True,"transport":"zalo-v2-government-active-text"}
  result,fr=self.invoke(outcome);self.assertEqual(fr.db.set_value.call_args.args[2]["status"],"Delivered");self.assertTrue(result["delivered"])
 def test_native_status_metadata_additive(self):
  doc=json.loads((ROOT/"food_order_app/food_order_app/doctype/lunch_adjustment_notification/lunch_adjustment_notification.json").read_bytes())
  field=next(x for x in doc["fields"]if x["fieldname"]=="status")
  self.assertEqual(field["options"].splitlines(),["Mocked","Queued","Delivered","Failed","Accepted"])
if __name__=="__main__":unittest.main(verbosity=2)

