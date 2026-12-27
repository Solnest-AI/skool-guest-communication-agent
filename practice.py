"""Send fictional signed deliveries to a temporary loopback server only."""

import hashlib
import hmac
import http.client
import json
import secrets
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from guest import Handler, ThreadingHTTPServer, connect, step


class Practice(unittest.TestCase):
    def test_flow(self):
        secret = secrets.token_bytes(32)
        props = {"cedar": "One space.", "pine": "Two spaces."}
        with (
            tempfile.TemporaryDirectory() as tmp,
            ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
        ):
            path = Path(tmp) / "test.sqlite"
            server.dbpath, server.secret, server.properties = path, secret, props
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def send(
                mid, sign=True, action="message.created", header="Signature", **kw
            ):
                data = dict(
                    id=mid,
                    sender_role="guest",
                    sender_type="user",
                    property={"id": "cedar"},
                    conversation_id="c",
                    created_at=datetime.now(timezone.utc).isoformat(),
                    body="Parking?",
                )
                data.update(kw)
                raw = json.dumps(dict(action=action, data=data)).encode()
                sig = hmac.new(secret, raw, hashlib.sha256).hexdigest()
                with closing(
                    http.client.HTTPConnection(*server.server_address, timeout=6)
                ) as c:
                    c.request(
                        "POST",
                        "/webhook/message",
                        raw if sign else raw + b" ",
                        {header: sig},
                    )
                    return c.getresponse().status

            try:
                self.assertEqual(send("a", False), 401)
                self.assertEqual(send("a", header="x-hospitable-signature"), 401)
                self.assertEqual(send("host", sender_role="host"), 200)
                self.assertEqual(send("other", action="reservation.created"), 200)
                self.assertEqual(send(""), 400)
                self.assertEqual(send("unknown", sender_role=None), 200)
                self.assertEqual(send("unknown-home", property={"id": "other"}), 200)
                self.assertEqual(send("old", created_at="2021-01-01T01:00:00Z"), 200)
                server.dbpath = Path(tmp)
                self.assertEqual(send("a"), 503)
                server.dbpath = path
                with ThreadPoolExecutor(4) as pool:
                    self.assertEqual(list(pool.map(send, ["a"] * 6)), [200] * 6)
                now = int(time.time())

                def fail(*_):
                    raise TimeoutError()

                with closing(connect(path)) as db:
                    self.assertEqual(
                        dict(db.execute("select id,state from jobs")),
                        {
                            "a": "pending",
                            "unknown": "review",
                            "unknown-home": "review",
                            "old": "review",
                        },
                    )
                    self.assertTrue(step(db, props, fail, now))
                    self.assertFalse(step(db, props, fail, now + 10))
                self.assertEqual(send("a"), 200)
                calls = []

                def mock(facts, body):
                    calls.append((facts, body))
                    return {"review": False, "draft": "One parking space is available."}

                with closing(connect(path)) as db:
                    self.assertTrue(step(db, props, mock, now + 31))
                    self.assertEqual(calls, [("One space.", "Parking?")])
                    self.assertFalse(step(db, props, mock, now + 32))
                    self.assertEqual(
                        tuple(
                            db.execute(
                                "select state,attempts from jobs where id='a'"
                            ).fetchone()
                        ),
                        ("draft", 2),
                    )
                    self.assertEqual(send("b"), 200)
                    for i in range(4):
                        self.assertTrue(step(db, props, fail, now + 1000 * i))
                    self.assertEqual(
                        db.execute("select state from jobs where id='b'").fetchone()[0],
                        "review",
                    )
                    self.assertEqual(send("d"), 200)
                    db.execute(
                        "update jobs set state='working',due=1,attempts=1 where id='d'"
                    )
                    self.assertTrue(step(db, props, mock))
                    self.assertEqual(
                        db.execute(
                            "select count(*) from jobs where state='draft'"
                        ).fetchone()[0],
                        2,
                    )
                    print(
                        "PASS. Expected simulated storage failure returned 503. Two private drafts, no guest sends."
                    )
            finally:
                server.shutdown()


if __name__ == "__main__":
    unittest.main()
