"""Regression checks for production TCP marketplace routing."""
import sqlite3
import threading
import time
import unittest

from app.utils.constants import APP_VERSION
from client.network.tcp_client import TCPClient
from server.database.direct_invitation_migration import migrate_direct_invitations
from server.database.marketplace_migration import migrate_job_marketplace
from server.network.session_manager import TCPSessionManager
from server.network.tcp_server import SkillProofTCPServer


class TestMarketplaceRouting(unittest.TestCase):
    def setUp(self):
        # Real migration constraints and TCP framing, isolated from the demo DB.
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
            CREATE TABLE users(
                id INTEGER PRIMARY KEY, full_name TEXT, email TEXT, role TEXT,
                is_active INTEGER DEFAULT 1, is_deleted INTEGER DEFAULT 0
            );
            CREATE TABLE candidate_profiles(
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                headline TEXT, bio TEXT, portfolio_url TEXT, years_experience INTEGER
            );
            CREATE TABLE company_profiles(
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                company_name TEXT
            );
            CREATE TABLE job_postings(
                id INTEGER PRIMARY KEY, company_id INTEGER REFERENCES users(id),
                title TEXT, status TEXT, description TEXT, requirements TEXT,
                location TEXT, created_at TEXT
            );
            INSERT INTO users(id, full_name, email, role) VALUES
                (1,'Company','company@test.local','company'),
                (2,'Candidate A','a@test.local','candidate'),
                (3,'Candidate B','b@test.local','candidate');
            INSERT INTO users VALUES
                (4,'Deleted','d@test.local','candidate',1,1);
            INSERT INTO job_postings(id,company_id,title,status) VALUES
                (1,1,'Java Developer','published'), (2,1,'Python Developer','published');
        """)
        migrate_job_marketplace(self.conn)
        migrate_direct_invitations(self.conn)
        self.conn.execute("INSERT INTO candidate_profiles(user_id,is_discoverable) VALUES(4,1)")
        self.conn.commit()
        self.addCleanup(self.conn.close)

        manager = TCPSessionManager.instance()
        self.tokens = {}
        for actor, role in ((1, "company"), (2, "candidate"), (3, "candidate")):
            token = manager.create_session(actor, f"{actor}@test.local", str(actor), role)
            self.tokens[actor] = token
            self.addCleanup(manager.destroy_session, token)

        class IsolatedServer(SkillProofTCPServer):
            def _open_db(inner_self):
                return self.conn

        server = IsolatedServer(host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.stop(), thread.join(timeout=5)))
        for _ in range(150):
            sock = server._server_sock
            if sock is not None:
                port = sock.getsockname()[1]
                if port:
                    break
            time.sleep(0.02)
        else:
            self.fail("TCP server did not start")
        self.clients = {}
        for actor in self.tokens:
            client = TCPClient("127.0.0.1", port, timeout=3)
            client.connect()
            self.clients[actor] = client
            self.addCleanup(client.disconnect)

    def send(self, actor, action, **payload):
        return self.clients[actor].send(action, {"session_token": self.tokens[actor], **payload})

    def ok(self, actor, action, **payload):
        result = self.send(actor, action, **payload)
        self.assertTrue(result.success, str(result))
        return result.data

    def test_candidate_privacy_round_trip_and_discovery(self):
        self.assertIs(self.ok(2, "MARKETPLACE_GET_DISCOVERABLE")["discoverable"], False)
        self.assertEqual(self.ok(1, "MARKETPLACE_DISCOVER_CANDIDATES")["candidates"], [])
        self.ok(2, "MARKETPLACE_SET_DISCOVERABLE", visible=True)
        self.assertIs(self.ok(2, "MARKETPLACE_GET_DISCOVERABLE")["discoverable"], True)
        self.assertEqual([r["id"] for r in self.ok(1, "MARKETPLACE_DISCOVER_CANDIDATES", search="Candidate")["candidates"]], [2])
        self.assertIs(self.ok(3, "MARKETPLACE_GET_DISCOVERABLE")["discoverable"], False)
        self.ok(2, "MARKETPLACE_SET_DISCOVERABLE", visible=False)
        self.assertEqual(self.ok(1, "MARKETPLACE_DISCOVER_CANDIDATES")["candidates"], [])

    def test_direct_invite_round_trip(self):
        self.assertEqual(self.ok(2, "DIRECT_INVITE_RECEIVED")["invitations"], [])
        self.assertEqual(self.ok(1, "DIRECT_INVITE_SENT")["invitations"], [])
        self.ok(2, "MARKETPLACE_SET_DISCOVERABLE", visible=True)
        invitation_id = self.ok(1, "DIRECT_INVITE_SEND", job_id=1, candidate_id=2, message="Interview")["invitation_id"]
        self.assertEqual(self.ok(2, "DIRECT_INVITE_RECEIVED")["invitations"][0]["id"], invitation_id)
        self.assertEqual(self.ok(3, "DIRECT_INVITE_RECEIVED")["invitations"], [])
        self.assertFalse(self.send(3, "DIRECT_INVITE_RESPOND", invitation_id=invitation_id, accepted=True).success)
        self.ok(2, "DIRECT_INVITE_RESPOND", invitation_id=invitation_id, accepted=True)
        self.assertEqual(self.ok(1, "DIRECT_INVITE_SENT")["invitations"][0]["status"], "accepted")
        second = self.ok(1, "DIRECT_INVITE_SEND", job_id=2, candidate_id=2)["invitation_id"]
        self.ok(1, "DIRECT_INVITE_CANCEL", invitation_id=second)
        self.assertEqual({r["id"]: r["status"] for r in self.ok(2, "DIRECT_INVITE_RECEIVED")["invitations"]}[second], "cancelled")

    def test_role_and_auth_checks(self):
        self.assertFalse(self.clients[1].send("DIRECT_INVITE_RECEIVED").success)
        self.assertFalse(self.clients[2].send("MARKETPLACE_GET_DISCOVERABLE").success)
        for actor, action, payload in (
            (1, "MARKETPLACE_GET_DISCOVERABLE", {}),
            (1, "MARKETPLACE_SET_DISCOVERABLE", {"visible": True}),
            (2, "MARKETPLACE_SET_DISCOVERABLE", {"visible": "true"}),
            (2, "MARKETPLACE_DISCOVER_CANDIDATES", {}),
            (1, "DIRECT_INVITE_RECEIVED", {}),
            (2, "DIRECT_INVITE_SENT", {}),
        ):
            self.assertFalse(self.send(actor, action, **payload).success)
        self.assertIs(self.ok(2, "MARKETPLACE_GET_DISCOVERABLE")["discoverable"], False)

    def test_server_info_returns_current_app_version(self):
        result = self.clients[1].send("SERVER_INFO")
        self.assertTrue(result.success)
        self.assertEqual(result.data["app_version"], APP_VERSION)

    def test_application_duplicate_and_company_listing(self):
        self.ok(2, "MARKETPLACE_SAVE_JOB", job_id=1)
        first = self.ok(2, "MARKETPLACE_BROWSE_JOBS", search="Java")["jobs"]
        self.assertEqual(len(first), 1)
        self.assertEqual((first[0]["saved"], first[0]["applied"]), (1, 0))
        submitted = self.ok(2, "MARKETPLACE_APPLY", job_id=1, cover_letter="First application")
        duplicate = self.send(2, "MARKETPLACE_APPLY", job_id=1, cover_letter="Duplicate")
        self.assertFalse(duplicate.success)
        self.assertIn("đã nộp đơn", duplicate.error)
        jobs = self.ok(2, "MARKETPLACE_BROWSE_JOBS", search="Java")["jobs"]
        self.assertEqual(jobs[0]["applied"], 1)
        mine = self.ok(2, "MARKETPLACE_MY_APPLICATIONS")["applications"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["title"], "Java Developer")
        applicants = self.ok(1, "MARKETPLACE_APPLICANTS", job_id=1)["applications"]
        self.assertEqual(len(applicants), 1)
        self.assertEqual(applicants[0]["id"], submitted["application_id"])
        self.assertEqual(applicants[0]["full_name"], "Candidate A")
        self.assertEqual(applicants[0]["cover_letter"], "First application")
        self.assertEqual(self.ok(1, "MARKETPLACE_APPLICANTS", job_id=2)["applications"], [])
        self.assertEqual(self.ok(3, "MARKETPLACE_MY_APPLICATIONS")["applications"], [])
        self.assertFalse(self.send(1, "MARKETPLACE_BROWSE_JOBS").success)
        self.assertFalse(self.send(2, "MARKETPLACE_APPLICANTS", job_id=1).success)
