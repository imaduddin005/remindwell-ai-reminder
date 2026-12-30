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
os.environ["OPENAI_API_KEY"] = ""
os.environ["SIGNUP_CODE"] = ""

from fastapi.testclient import TestClient
from sqlalchemy import select
from openpyxl import Workbook

from remindwell.db import Base, Session, engine, init_db, now
from remindwell.models import Block, Campaign, Job, MailEvent
from remindwell.security import unsubscribe_token, verify_webhook
from remindwell import work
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

    def register(self, client, email):
        response = client.post("/api/register", json={"business": "Test business", "email": email,
                               "password": "long-test-password", "timezone": "UTC"})
        self.assertEqual(response.status_code, 200, response.text)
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
        while work.write_one():
            pass
        detail = self.client.get(f"/api/campaigns/{campaign['id']}").json()
        self.assertEqual(detail["status"], "waiting_approval")
        jobs = self.client.get(f"/api/campaigns/{campaign['id']}/jobs").json()
        self.assertEqual(len(jobs), 2)
        self.assertIn("محترم", jobs[1]["body"])
        self.assertEqual(jobs[0]["writer"], "template/reminder-v1")
        edit = self.client.patch(f"/api/jobs/{jobs[0]['id']}", headers={"X-CSRF-Token": self.csrf},
                                 json={"subject": "Reminder", "body": "Hello Amina, please review."})
        self.assertEqual(edit.status_code, 200)
        self.assertEqual(self.post(f"/api/campaigns/{campaign['id']}/approve").status_code, 200)
        with patch.object(work, "allowed_time", side_effect=lambda stamp, zone: stamp):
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
        while work.write_one():
            pass
        self.assertEqual(self.client.get(f"/api/campaigns/{campaign['id']}").json()["counts"], {"skipped": 2})

    def test_uncertain_send_is_never_automatically_retried(self):
        campaign = self.campaign(self.upload())
        while work.write_one():
            pass
        self.post(f"/api/campaigns/{campaign['id']}/approve")
        with patch.object(work, "allowed_time", side_effect=lambda stamp, zone: stamp):
            with patch.object(work, "provider_send", return_value=("unknown", None, "Timeout")):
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
        while work.write_one():
            pass
        self.post(f"/api/campaigns/{campaign['id']}/approve")
        self.post("/api/business/pause")
        with patch.object(work, "allowed_time", side_effect=lambda stamp, zone: stamp):
            self.assertIsNone(work.send_one())
            self.post("/api/business/resume")
            self.assertIsNotNone(work.send_one())

    def test_scheduled_worker_lease(self):
        from remindwell.scheduled import acquire, run_tick
        from remindwell.models import WorkerLease
        owner = acquire()
        self.assertIsNotNone(owner)
        self.assertIsNone(acquire())
        self.assertEqual(run_tick(), {"busy": True})
        with Session.begin() as db:
            db.get(WorkerLease, "scheduled").expires_at = now() - timedelta(seconds=1)
        self.assertEqual(run_tick(), {"written": 0, "processed": 0})
        self.assertIsNotNone(acquire())


if __name__ == "__main__":
    unittest.main()
