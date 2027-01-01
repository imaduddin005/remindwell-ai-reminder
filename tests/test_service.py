import base64
import hashlib
import hmac
import io
import json
import os
import tempfile
import time
import unittest
from datetime import timedelta, timezone
from unittest.mock import patch

TEST_DIR = tempfile.TemporaryDirectory()
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TEST_DIR.name, "test.db").replace("\\", "/")
os.environ["SEND_MODE"] = "simulation"
os.environ["AI_API_KEY"] = ""
os.environ["SIGNUP_CODE"] = "invite"
os.environ["EMBEDDED_WORKER"] = "false"
os.environ["SERVERLESS"] = "false"

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from openpyxl import Workbook

from remindwell.db import Base, Session, engine, init_db, now
from remindwell.config import ROOT, Settings
from remindwell.db import add_missing_columns
from remindwell.models import Block, Business, Campaign, Job, MailEvent
from remindwell.security import unsubscribe_token, verify_webhook
from remindwell import ai, mailer, work, writer
from remindwell.importer import parse_file
from remindwell.web import app


class ServiceTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        engine.dispose()
        TEST_DIR.cleanup()

    def setUp(self):
        Base.metadata.drop_all(engine)
        init_db()
        self.client = TestClient(app)
        self.csrf = self.register(self.client, "owner@example.com")

    def hours(self, client, token, start, end):
        response = client.post("/api/settings", headers={"X-CSRF-Token": token},
                               json={"timezone": "UTC", "send_from_hour": start, "send_to_hour": end})
        self.assertEqual(response.status_code, 200, response.text)

    def register(self, client, email, code="invite"):
        response = client.post("/api/register", json={"business": "Test business", "email": email,
                               "password": "long-test-password", "timezone": "UTC", "code": code})
        self.assertEqual(response.status_code, 200, response.text)
        # Send at any hour, so tests give the same result day and night.
        self.hours(client, response.json()["csrf"], 0, 24)
        return response.json()["csrf"]

    def post(self, path, **kwargs):
        return self.client.post(path, headers={"X-CSRF-Token": self.csrf}, **kwargs)

    def upload(self):
        data = ("email,name,reference,due_date,amount,currency,language\n"
                "amina@example.com,Amina,INV-1,2027-01-15,12.50,USD,en\n"
                "hamza@example.com,Hamza,INV-2,2027-01-16,20,USD,ur\n"
                "bad-address,Invalid,INV-3,,,,\n"
                "amina@example.com,Amina,INV-1,,,,\n")
        response = self.post("/api/uploads", files={"file": ("customers.csv", data, "text/csv")})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["valid"], 2)
        return response.json()["id"]

    def campaign(self, upload_id, key="request-key-001"):
        send_at = (now() - timedelta(seconds=5)).replace(tzinfo=timezone.utc).isoformat()
        response = self.post("/api/campaigns", json={"upload_id": upload_id, "request_key": key,
                             "name": "Invoice reminders", "kind": "invoice",
                             "instruction": "Keep it polite", "send_at": send_at, "permission": True})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_full_workflow_and_deduplication(self):
        upload = self.upload()
        rows = self.client.get(f"/api/uploads/{upload}/rows").json()
        self.assertEqual(sum(bool(r["error"]) for r in rows), 2)
        campaign = self.campaign(upload)
        self.assertEqual(self.campaign(upload)["id"], campaign["id"])
        while work.write_some():
            pass
        detail = self.client.get(f"/api/campaigns/{campaign['id']}").json()
        self.assertEqual(detail["status"], "waiting_approval")
        jobs = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()
        self.assertEqual(len(jobs), 2)
        self.assertIn("محترم", jobs[1]["body"])
        self.assertEqual(jobs[0]["writer"], "template")
        edit = self.client.patch(f"/api/jobs/{jobs[0]['id']}", headers={"X-CSRF-Token": self.csrf},
                                 json={"subject": "Reminder", "body": "Hello Amina, please review."})
        self.assertEqual(edit.status_code, 200)
        self.assertEqual(self.post(f"/api/campaigns/{campaign['id']}/approve").status_code, 200)
        while work.send_one():
            pass
        detail = self.client.get(f"/api/campaigns/{campaign['id']}").json()
        self.assertEqual(detail["counts"], {"simulated": 2})
        self.assertEqual(detail["status"], "done")
        self.assertIn("amina@example.com", self.client.get(f"/api/campaigns/{campaign['id']}/export").text)
        duplicate = self.campaign(upload, "request-key-002")
        self.assertEqual(duplicate["counts"], {"skipped": 2})

    def test_tenant_isolation_and_csrf(self):
        upload = self.upload()
        campaign = self.campaign(upload)
        other = TestClient(app)
        self.register(other, "other@example.com")
        self.assertEqual(other.get(f"/api/uploads/{upload}/rows").status_code, 404)
        self.assertEqual(other.get(f"/api/campaigns/{campaign['id']}/jobs").status_code, 404)
        self.assertEqual(self.client.post("/api/business/pause").status_code, 403)
        self.assertEqual(other.get("/api/campaigns").json(), [])

    def test_unsubscribe_and_cancel(self):
        upload = self.upload()
        campaign = self.campaign(upload)
        jobs = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()
        token = unsubscribe_token(jobs[0]["id"])
        self.assertEqual(self.client.get("/unsubscribe/" + token).status_code, 200)
        self.assertEqual(self.client.post("/unsubscribe/" + token).status_code, 200)
        with Session() as db:
            self.assertEqual(db.scalar(select(Block)).email, "amina@example.com")
        self.assertEqual(self.post(f"/api/campaigns/{campaign['id']}/cancel").status_code, 200)
        while work.write_some():
            pass
        self.assertEqual(self.client.get(f"/api/campaigns/{campaign['id']}").json()["counts"], {"skipped": 2})

    def test_uncertain_send_is_never_automatically_retried(self):
        campaign = self.campaign(self.upload())
        while work.write_some():
            pass
        self.post(f"/api/campaigns/{campaign['id']}/approve")
        with patch.object(mailer, "send", return_value=("unknown", None, "Timeout")):
            work.send_one()
        with Session() as db:
            unknown = db.scalar(select(Job).where(Job.state == "unknown"))
            self.assertIsNotNone(unknown)
            self.assertEqual(unknown.attempt_count, 1)
        self.assertEqual(self.post(f"/api/jobs/{unknown.id}/close").status_code, 200)

    def test_webhook_verification_and_event_order(self):
        secret = "whsec_" + base64.b64encode(b"test-key").decode()
        body = json.dumps({"type": "email.delivered"}).encode()
        stamp = str(int(time.time()))
        sig = base64.b64encode(hmac.new(b"test-key", b"msg_1." + stamp.encode() + b"." + body, hashlib.sha256).digest()).decode()
        headers = {"svix-id": "msg_1", "svix-timestamp": stamp, "svix-signature": "v1," + sig}
        self.assertTrue(verify_webhook(body, headers, secret))
        self.assertFalse(verify_webhook(body + b" ", headers, secret))
        self.assertFalse(verify_webhook(body, headers, secret, timestamp=int(stamp) + 301))
        campaign = self.campaign(self.upload())
        with Session.begin() as db:
            job = db.scalar(select(Job).where(Job.campaign_id == campaign["id"]))
            job.state, job.provider_id = "accepted", "provider-1"
            db.add(MailEvent(event_id="event-1", provider_id="provider-1", kind="email.delivered"))
            db.flush()
            work.apply_events(db, job)
            db.add(MailEvent(event_id="event-2", provider_id="provider-1", kind="email.sent"))
            db.flush()
            work.apply_events(db, job)
            self.assertEqual(job.state, "delivered")

    def test_import_rejects_invalid_file_and_formula(self):
        response = self.post("/api/uploads", files={"file": ("bad.txt", b"abc")})
        self.assertEqual(response.status_code, 422)
        response = self.post("/api/uploads", files={"file": ("x.csv", b"email,name,reference\nx@example.com,=1,INV-1\n")})
        self.assertEqual(response.json()["valid"], 0)

    def test_excel_and_pause(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["email", "name", "reference", "language"])
        sheet.append(["test@example.com", "Test", "A-1", "en"])
        output = io.BytesIO()
        workbook.save(output)
        response = self.post("/api/uploads", files={"file": ("customers.xlsx", output.getvalue())})
        self.assertEqual(response.json()["valid"], 1)
        campaign = self.campaign(response.json()["id"])
        while work.write_some():
            pass
        self.post(f"/api/campaigns/{campaign['id']}/approve")
        self.post("/api/business/pause")
        self.assertIsNone(work.send_one())
        self.post("/api/business/resume")
        self.assertIsNotNone(work.send_one())

    def test_scheduled_worker_lease(self):
        from remindwell.scheduled import acquire, run_turn
        from remindwell.models import WorkerLease
        owner = acquire()
        self.assertIsNotNone(owner)
        self.assertIsNone(acquire())
        self.assertEqual(run_turn(), {"busy": True})
        with Session.begin() as db:
            db.get(WorkerLease, "scheduled").expires_at = now() - timedelta(seconds=1)
        self.assertEqual(run_turn(), {"written": 0, "sent": 0})
        self.assertIsNotNone(acquire())

    # ---------- AI writing ----------

    def items(self, count=2):
        return [{"language": "en", "situation": "payment is slightly late", "variant": i} for i in range(count)]

    def test_ai_text_is_used_checked_and_replaced_when_unsafe(self):
        good = {"id": 1, "subject": "A gentle nudge", "body": "Hello {{name}}, please look at your invoice when you can. Thank you."}
        bad = {"id": 2, "subject": "Pay", "body": "Hello {{name}}, pay 500 now at http://bad.example please."}
        with patch.object(ai, "enabled", return_value=True), patch.object(ai, "ask_json", return_value={"emails": [good, bad]}) as ask:
            results, _ = writer.write_batch("invoice", "Be kind", self.items())
        self.assertEqual(ask.call_count, 2)  # the unsafe one was asked for again
        self.assertEqual([x["id"] for x in json.loads(ask.call_args.args[1])["items"]], [2])
        self.assertTrue(results[0][2].startswith("ai:"))
        self.assertTrue(results[1][2].startswith("template"))

    def test_strange_ai_answers_never_break_writing(self):
        for answer in (None, {}, {"emails": "x"}, {"emails": [1, {"id": "a"}, {"id": 1, "subject": None, "body": 5}]}):
            with patch.object(ai, "enabled", return_value=True), patch.object(ai, "ask_json", return_value=answer):
                self.assertEqual(len(writer.write_batch("general", "Hi", self.items())[0]), 2)

    def test_draft_rules(self):
        ok = "Hello {{name}}, please review the details below. Thank you."
        self.assertTrue(writer.valid_draft("Reminder", ok, "en"))
        for body in (ok + " Pay 5", ok + " {{amount}}", ok.replace("{{name}}", ""), ok + " www.x.com", ok + " \u06f5"):
            self.assertFalse(writer.valid_draft("Reminder", body, "en"), body)
        self.assertFalse(writer.valid_draft("Reminder", ok, "ur"))
        self.assertTrue(writer.valid_draft(*writer.template("invoice", "ur"), "ur"))

    def test_no_customer_data_reaches_the_ai(self):
        self.campaign(self.upload())
        with patch.object(ai, "enabled", return_value=True), patch.object(ai, "ask_json", return_value=None) as ask:
            work.write_some()
        sent = str(ask.call_args)
        for private in ("Amina", "Hamza", "example.com", "INV-1", "12.50", "2027"):
            self.assertNotIn(private, sent)

    def test_ai_request_and_answer_format(self):
        class Answer:
            status_code = 200
            def json(self):
                return {"choices": [{"message": {"content": 'Sure:\n```json\n{"emails": []}\n```'}}]}
        with patch.object(ai.httpx, "post", return_value=Answer()) as post:
            self.assertEqual(ai.ask_json("rules", "question"), {"emails": []})
        self.assertTrue(post.call_args.args[0].endswith("/chat/completions"))
        Answer.status_code, Answer.headers = 429, {"retry-after": "12"}
        with patch.object(ai.httpx, "post", return_value=Answer()), self.assertRaises(ai.SlowDown) as limit:
            ai.ask_json("rules", "question")
        self.assertEqual(limit.exception.seconds, 12)
        Answer.status_code = 401
        with patch.object(ai.httpx, "post", return_value=Answer()):
            self.assertIsNone(ai.ask_json("rules", "question"))

    def test_ai_limit_waits_and_then_continues_with_ai(self):
        campaign = self.campaign(self.upload())
        good = {"emails": [{"id": i, "subject": f"Hi {'a' * i}", "body": f"Hello {{{{name}}}}, a kind reminder {'b' * i}."} for i in (1, 2)]}
        good["emails"][1].update(subject="یاد دہانی", body="محترم {{name}}، براہ کرم تفصیل دیکھ لیجیے۔ شکریہ")
        with patch.object(ai, "enabled", return_value=True):
            with patch.object(ai, "ask_json", side_effect=ai.SlowDown(12)) as ask:
                self.assertEqual(work.write_some(), 0)
                self.assertEqual(work.write_some(), 0)
                self.assertEqual(ask.call_count, 1)  # it really waits instead of asking again
            job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()[0]
            self.assertEqual((job["state"], "speed limit" in job["reason"]), ("pending", True))
            with Session.begin() as db:
                for item in db.scalars(select(Job)):
                    item.next_at = now()
            with patch.object(ai, "ask_json", return_value=good):
                self.assertEqual(work.write_some(), 2)
        self.assertTrue(all(j["writer"].startswith("ai:") for j in self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()))

    def test_used_up_daily_ai_limit_falls_back_to_templates(self):
        with patch.object(ai, "enabled", return_value=True), patch.object(ai, "ask_json", side_effect=ai.SlowDown(4000)):
            drafts, wait = writer.write_batch("general", "Hi", self.items())
        self.assertEqual((wait, all(d[2].startswith("template") for d in drafts)), (0, True))

    def test_groq_key_is_recognised(self):
        from remindwell import config
        with patch.dict(os.environ, {"AI_API_KEY": "gsk_example", "AI_PROVIDER": ""}):
            self.assertEqual(config.find_ai_provider(), "groq")

    def test_rewrite_one_email(self):
        campaign = self.campaign(self.upload())
        work.write_some()
        job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()[0]
        self.assertEqual(self.post(f"/api/jobs/{job['id']}/rewrite").status_code, 200)
        self.assertEqual(self.client.get(f"/api/campaigns/{campaign['id']}").json()["status"], "writing")
        self.assertEqual(work.write_some(), 1)
        self.assertEqual(self.client.get(f"/api/campaigns/{campaign['id']}").json()["status"], "waiting_approval")

    # ---------- Sending ----------

    def ready_campaign(self):
        campaign = self.campaign(self.upload())
        while work.write_some():
            pass
        self.post(f"/api/campaigns/{campaign['id']}/approve")
        return campaign

    def mail(self, email="person@realmail.pk", live=True):
        return mailer.send("job1", 1, live, "My\nShop", "owner@realmail.pk", email, "ur", "Subject", "Body <b>")

    def test_real_mail_only_when_every_condition_is_met(self):
        live = Settings(send_mode="live", smtp_user="me@gmail.com", smtp_password="x", mail_from="me@gmail.com")
        self.assertEqual(self.mail()[0], "simulated")
        with patch.object(mailer, "settings", live), patch.object(mailer.smtplib, "SMTP_SSL") as smtp:
            self.assertEqual(self.mail(live=False)[0], "simulated")
            self.assertEqual(self.mail(email="a@example.com")[0], "simulated")
            smtp.assert_not_called()
            self.assertEqual(self.mail()[0], "accepted")
            message = smtp.return_value.send_message.call_args.args[0]
        self.assertIn("My Shop", message["From"])
        self.assertIn("/unsubscribe/", message["List-Unsubscribe"])
        self.assertIn("&lt;b&gt;", message.get_body(("html",)).get_content())

    def test_mail_failures_are_classified_safely(self):
        live = Settings(send_mode="live", smtp_user="me@gmail.com", smtp_password="x", mail_from="me@gmail.com")
        errors = mailer.smtplib
        with patch.object(mailer, "settings", live), patch.object(mailer.smtplib, "SMTP_SSL") as smtp:
            for error, expected in ((errors.SMTPServerDisconnected(), "unknown"), (TimeoutError(), "unknown"),
                                    (errors.SMTPDataError(451, b""), "retry"), (errors.SMTPDataError(552, b""), "failed"),
                                    (errors.SMTPRecipientsRefused({"a": (550, b"")}), "failed")):
                smtp.return_value.send_message.side_effect = error
                self.assertEqual(self.mail()[0], expected, repr(error))
            smtp.return_value.login.side_effect = errors.SMTPAuthenticationError(535, b"")
            self.assertEqual(self.mail()[0], "setup")
            smtp.side_effect = OSError()
            self.assertEqual(self.mail()[0], "retry")

    def test_person_can_send_an_unknown_email_again(self):
        campaign = self.ready_campaign()
        with patch.object(mailer, "send", return_value=("unknown", None, "Timeout")):
            while work.send_one():
                pass
        self.assertEqual(self.client.get(f"/api/campaigns/{campaign['id']}").json()["status"], "done")
        self.assertIsNone(work.send_one())
        job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs?state=unknown").json()[0]
        self.assertEqual(self.post(f"/api/jobs/{job['id']}/resend").status_code, 200)
        self.assertEqual(work.send_one(), "sent")
        job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs?state=simulated").json()[0]
        self.assertEqual([h["outcome"] for h in job["history"]], ["unknown", "simulated"])

    def test_retry_waits_and_gives_up_after_five_attempts(self):
        self.ready_campaign()
        with patch.object(mailer, "send", return_value=("retry", None, "Slow down")):
            for _ in range(5):
                self.assertEqual(work.send_one(), "sent")
                self.assertEqual(work.send_one(), "sent")
                self.assertIsNone(work.send_one())  # nothing is due until the waiting time passes
                with Session.begin() as db:
                    for job in db.scalars(select(Job).where(Job.state == "retry")):
                        job.next_at = now()
        with Session() as db:
            self.assertEqual({(j.state, j.attempt_count) for j in db.scalars(select(Job))}, {("failed", 5)})

    def test_sending_hours_hold_and_release(self):
        campaign = self.ready_campaign()
        hour = now().hour
        closed = (hour + 1, 24) if hour < 23 else (0, 1)
        self.hours(self.client, self.csrf, *closed)
        self.assertEqual(work.send_one(), "nothing sent")
        self.assertIsNone(work.send_one())
        job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()[0]
        self.assertIn("sending hours", job["reason"])
        self.hours(self.client, self.csrf, 0, 24)
        self.assertEqual(work.send_one(), "sent")

    def test_businesses_take_turns(self):
        self.ready_campaign()
        for email in ("two@example.com", "three@example.com"):
            self.client = TestClient(app)
            self.csrf = self.register(self.client, email)
            self.ready_campaign()
        order = []
        with patch.object(mailer, "send", side_effect=lambda **c: order.append(c["reply_to"]) or ("simulated", None, "")):
            while work.send_one():
                time.sleep(0.02)
        self.assertEqual(len(order), 6)
        self.assertEqual(len(set(order[:3])), 3)

    def test_cancelled_reminder_can_be_created_again(self):
        upload = self.upload()
        first = self.campaign(upload)
        self.post(f"/api/campaigns/{first['id']}/cancel")
        self.assertEqual(self.campaign(upload, "request-key-002")["counts"], {"pending": 2})

    # ---------- Accounts and intake ----------

    def test_practice_mode_without_code(self):
        guest = TestClient(app)
        token = self.register(guest, "guest@example.com", code="")
        self.assertFalse(guest.get("/api/me").json()["unlocked"])
        data = {"timezone": "UTC", "send_from_hour": 8, "send_to_hour": 20, "code": "wrong"}
        self.assertEqual(guest.post("/api/settings", headers={"X-CSRF-Token": token}, json=data).status_code, 403)
        data["code"] = "invite"
        self.assertEqual(guest.post("/api/settings", headers={"X-CSRF-Token": token}, json=data).status_code, 200)
        self.assertTrue(guest.get("/api/me").json()["unlocked"])

    def test_typed_customer_and_friendly_headers(self):
        good = self.post("/api/customers", json={"name": "Ali", "email": "ali@example.com", "due_date": "2027-02-01", "language": "ur"})
        self.assertEqual(good.json()["valid"], 1)
        self.assertEqual(self.post("/api/customers", json={"name": "Ali", "email": "ali@example.com"}).status_code, 422)
        rows = parse_file("x.csv", "Full Name,Email Address,Invoice Number,Language,\nعلی,a@example.com,7,Urdu,\n".encode())
        self.assertEqual((rows[0]["error"], rows[0]["language"], rows[0]["reference"]), ("", "ur", "7"))
        self.assertEqual(sum(not r["error"] for r in parse_file("sample.csv", open(ROOT / "static" / "sample.csv", "rb").read())), 5)

    def test_old_database_gets_new_columns(self):
        old = create_engine("sqlite://")
        with old.begin() as connection:
            connection.execute(text("CREATE TABLE businesses (id TEXT, name TEXT)"))
            connection.execute(text("INSERT INTO businesses VALUES ('1', 'Old shop')"))
            add_missing_columns(connection)
            add_missing_columns(connection)
            self.assertEqual(connection.execute(text("SELECT send_from_hour, live FROM businesses")).one(), (8, 0))
            self.assertIn("last_sent_at", {c["name"] for c in inspect(connection).get_columns("businesses")})

    def test_large_list(self):
        lines = "email,name,reference\n" + "".join(f"p{i}@example.com,Person,INV-{i}\n" for i in range(50000))
        upload = self.post("/api/uploads", files={"file": ("big.csv", lines)}).json()
        started = time.monotonic()
        self.assertEqual(self.campaign(upload["id"])["counts"], {"pending": 50000})
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(work.write_some(), 500)

    # ---------- Sending safety ----------

    def live(self, **more):
        """Pretend real sending is on. Nothing leaves, because each test replaces the last step."""
        return Settings(**{"send_mode": "live", "resend_key": "re_test", "mail_from": "a@shop.pk", "webhook_secret": "x", **more})

    def states(self, campaign):
        return self.client.get(f"/api/campaigns/{campaign['id']}").json()["counts"]

    def make_due(self):
        with Session.begin() as db:
            for job in db.scalars(select(Job)):
                job.next_at = now()

    def test_unclear_resend_answer_is_repeated_with_the_same_key(self):
        campaign = self.ready_campaign()
        with patch.object(mailer, "settings", self.live()), patch.object(work, "settings", self.live()), \
                patch.object(mailer, "reserved", return_value=False), patch.object(mailer.httpx, "post") as post:
            post.side_effect = mailer.httpx.ReadTimeout("slow")
            self.assertEqual([work.send_one(), work.send_one()], ["sent", "sent"])
            self.assertEqual(self.states(campaign), {"retry": 2})
            self.make_due()
            post.side_effect = [mailer.httpx.Response(200, json={"id": f"r{i}"}) for i in range(2)]
            while work.send_one():
                pass
            keys = [call.kwargs["headers"]["Idempotency-Key"] for call in post.call_args_list]
        self.assertEqual((len(keys), len(set(keys))), (4, 2))
        self.assertEqual(self.states(campaign), {"accepted": 2})

    def test_unclear_answer_is_not_repeated_after_the_key_expires(self):
        campaign = self.ready_campaign()
        with patch.object(mailer, "can_repeat", return_value=True), patch.object(mailer, "send", return_value=("unknown", None, "Timeout")) as send:
            work.send_one(), work.send_one()
            with Session.begin() as db:
                for job in db.scalars(select(Job)):
                    job.next_at, job.repeat_until = now(), now() - timedelta(minutes=1)
            while work.send_one():
                pass
            self.assertEqual(send.call_count, 2)
        self.assertEqual(self.states(campaign), {"unknown": 2})

    def test_wrong_mail_key_pauses_instead_of_failing(self):
        campaign = self.ready_campaign()
        with patch.object(mailer, "settings", self.live()), patch.object(mailer.httpx, "post", return_value=mailer.httpx.Response(401, json={})):
            self.assertEqual(mailer.send_resend("j", 1, "a", "b", "c", "s", "t", "h", {})[0], "setup")
        with patch.object(mailer, "send", return_value=("setup", None, "Check the key")):
            self.assertEqual(work.send_one(), "sent")
            self.assertIsNone(work.send_one())
        self.assertEqual(self.states(campaign), {"ready": 2})
        self.make_due()
        while work.send_one():
            pass
        self.assertEqual(self.states(campaign), {"simulated": 2})

    def test_late_event_settles_an_unknown_email(self):
        from remindwell.routes.public import save_event
        campaign = self.ready_campaign()
        with patch.object(mailer, "send", return_value=("unknown", None, "Timeout")):
            while work.send_one():
                pass
        job = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()[0]
        save_event("event-9", "resend-9", "email.delivered", job["id"])
        save_event("event-9", "resend-9", "email.delivered", job["id"])
        self.assertEqual(self.states(campaign), {"delivered": 1, "unknown": 1})

    def test_event_that_beats_the_answer_is_kept(self):
        from remindwell.routes.public import save_event
        campaign = self.ready_campaign()

        def send(job_id, **_):
            save_event("e-" + job_id, "p-" + job_id, "email.delivered", job_id)
            return "accepted", "p-" + job_id, ""
        with patch.object(mailer, "send", side_effect=send):
            while work.send_one():
                pass
        self.assertEqual(self.states(campaign), {"delivered": 2})

    def test_overlapping_send_again_clicks_send_once(self):
        self.ready_campaign()
        with patch.object(mailer, "send", return_value=("unknown", None, "Timeout")):
            work.send_one()
        with Session() as first, Session() as second:
            jobs = [db.scalar(select(Job).where(Job.state == "unknown")) for db in (first, second)]
            self.assertTrue(work.move(first, jobs[0], state="retry"))
            first.commit()
            self.assertFalse(work.move(second, jobs[1], state="retry"))

    def test_large_live_list_does_not_expire(self):
        with Session.begin() as db:
            db.scalar(select(Business)).daily_limit = 1
        with patch.object(work, "settings", self.live()):
            campaign = self.ready_campaign()
            clock = [now()]
            with patch.object(work, "now", lambda: clock[0]), patch.object(mailer, "send", return_value=("simulated", None, "")):
                for day in range(4):
                    while work.send_one():
                        pass
                    with Session.begin() as db:  # the attempt must carry the pretend date
                        for attempt in db.scalars(select(work.Attempt).where(work.Attempt.created_at > clock[0] - timedelta(hours=1))):
                            attempt.created_at = clock[0]
                    clock[0] += timedelta(days=1)
        self.assertEqual(self.states(campaign), {"simulated": 2})

    def test_same_list_on_another_day_is_skipped_unless_chosen(self):
        upload = self.upload()
        self.campaign(upload)
        data = {"upload_id": upload, "name": "Again", "kind": "invoice", "instruction": "Keep it polite", "permission": True,
                "send_at": (now() + timedelta(days=2)).replace(tzinfo=timezone.utc).isoformat()}
        self.assertEqual(self.post("/api/campaigns", json={**data, "request_key": "again-001"}).json()["counts"], {"skipped": 2})
        self.assertEqual(self.post("/api/campaigns", json={**data, "request_key": "again-002", "skip_recent": False}).json()["counts"], {"pending": 2})

    def test_too_many_bounces_pause_the_business(self):
        campaign = self.ready_campaign()
        with Session.begin() as db:
            job = db.scalar(select(Job))
            db.add_all(Job(business_id=job.business_id, campaign_id=job.campaign_id, customer_id=job.customer_id,
                           state="bounced" if i < 4 else "delivered") for i in range(60))
            db.flush()
            work.protect_reputation(db, job.business_id)
        self.assertTrue(self.client.get("/api/me").json()["paused"])
        self.assertTrue(campaign)

    def test_sign_in_limit_is_kept_in_the_database(self):
        guest = TestClient(app)
        codes = [guest.post("/api/login", json={"email": "owner@example.com", "password": "wrong"}).status_code for _ in range(16)]
        self.assertEqual((codes[0], codes[-1]), (401, 429))


if __name__ == "__main__":
    unittest.main()
