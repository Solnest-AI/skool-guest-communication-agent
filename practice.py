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
    def test_access_review_before_model(self):
        from guest import receive

        props = {"demo": "One parking space."}
        secret = secrets.token_bytes(32)

        def unexpected(*args):
            raise AssertionError("Access text reached the model")

        with closing(connect(":memory:")) as db:
            for i, question in enumerate(
                (
                    "What is the door code?",
                    "I am locked out",
                    "Keypad PIN?",
                    "How do we get in?",
                    "lock-box combination",
                    "Where are the keys?",
                )
            ):
                raw = json.dumps(
                    {
                        "action": "message.created",
                        "data": {
                            "id": str(i),
                            "property": {"id": "demo"},
                            "conversation_id": "test",
                            "body": question,
                            "sender_type": "guest",
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        },
                    }
                ).encode()
                self.assertEqual(
                    receive(
                        db,
                        raw,
                        hmac.new(secret, raw, hashlib.sha256).hexdigest(),
                        secret,
                        props,
                    ),
                    200,
                )
                self.assertTrue(step(db, props, unexpected))
                row = db.execute(
                    "SELECT state,reason,draft FROM jobs WHERE id=?", (str(i),)
                ).fetchone()
                self.assertEqual(tuple(row), ("review", "private access request", ""))

    def test_structured_model_request(self):
        import io, os
        from unittest.mock import patch
        from guest import ask

        msg = {"review": False, "draft": "One space."}
        result = {
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps(msg)}],
        }
        with (
            patch.dict(
                os.environ,
                {"ANTHROPIC_API_KEY": "sample", "ANTHROPIC_MODEL": "example"},
            ),
            patch("urllib.request.build_opener") as build,
        ):
            client = build.return_value
            client.open.return_value = io.BytesIO(json.dumps(result).encode())
            self.assertEqual(ask("One space.", "Parking?"), msg)
            req = client.open.call_args.args[0]
            fmt = json.loads(req.data)["output_config"]["format"]
            self.assertEqual(fmt["type"], "json_schema")
            self.assertEqual(set(fmt["schema"]["required"]), {"review", "draft"})
            self.assertFalse(fmt["schema"]["additionalProperties"])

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
