"""Real framed TCP exchange for connection-local, metadata-only diagnostics."""
import socket
import threading
import unittest

from client.network.tcp_client import TCPClient, TCPClientError
from shared.network.protocol import recv_frame, send_frame


class MonitorHistoryTests(unittest.TestCase):
    def test_real_frames_metadata_and_connection_isolation(self):
        # Local TCP listener; no database or Qt dependency.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            seen = []

            def serve():
                with listener.accept()[0] as conn:
                    for success in (True, False):
                        req = recv_frame(conn)
                        seen.append(req["request_id"])
                        send_frame(conn, {
                            "request_id": req["request_id"],
                            "success": success,
                            "data": {"session_token": "never-store-this-token"},
                            "error": None if success else "private error text",
                        })

            worker = threading.Thread(target=serve, daemon=True)
            worker.start()
            client = TCPClient("127.0.0.1", port, timeout=2)
            client.connect()
            try:
                first = client.send("LOGIN", {"password": "private-password"})
                second = client.send("PING")
                self.assertTrue(first.success)
                self.assertFalse(second.success)
                history = client.get_request_log()
                self.assertEqual([row["request_id"] for row in history], seen[::-1])
                self.assertTrue(all(row["response_received"] for row in history))
                self.assertEqual(history[0]["error"], "SERVER_ERROR")
                self.assertEqual(history[1]["payload"], {"password": "***"})
                self.assertNotIn("never-store-this-token", repr(history))
                self.assertNotIn("private-password", repr(history))
                self.assertNotIn("private error text", repr(history))
                self.assertEqual(TCPClient().get_request_log(), [])
                history[1]["payload"]["password"] = "changed"
                self.assertEqual(client.get_request_log()[1]["payload"]["password"], "***")
            finally:
                client.disconnect()
                worker.join(3)

    def test_failure_and_bounded_history(self):
        client = TCPClient()
        for i in range(105):
            with self.assertRaises(TCPClientError):
                client.send("PING", request_id=str(i))
        history = client.get_request_log()
        self.assertEqual(len(history), 100)
        self.assertEqual(history[0]["request_id"], "104")
        self.assertFalse(history[0]["response_received"])
        self.assertEqual(history[0]["error"], "NotConnectedError")


if __name__ == "__main__":
    unittest.main()
