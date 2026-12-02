"""HTTP helpers for the server tests (same shape as the carried-over Studio tests)."""
import http.client
import json
import time


def req(srv, method, path, body=None, headers=None, token=True, host=None, raw=None, ctype="application/json"):
    """(status, parsed JSON or raw bytes, headers) of one request to ``srv``."""
    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
    h = {"Host": host or f"127.0.0.1:{srv.port}"}
    if token:
        h["X-Studio-Token"] = srv.token
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = ctype
    h.update(headers or {})
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    payload = r.read()
    c.close()
    try:
        return r.status, json.loads(payload), dict(r.getheaders())
    except ValueError:
        return r.status, payload, dict(r.getheaders())


def wait_job(srv, jid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s, v, _ = req(srv, "GET", f"/api/jobs/{jid}")
        if v["result"]["job"]["state"] in ("done", "failed", "cancelled"):
            return v["result"]
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def sse(srv, jid, timeout=60):
    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=timeout)
    c.request("GET", f"/api/jobs/{jid}/events?token={srv.token}", headers={"Host": f"127.0.0.1:{srv.port}"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/event-stream")
    events, ids = [], []
    while True:
        line = r.fp.readline()
        if not line:
            break
        line = line.decode().rstrip("\n")
        if line.startswith("id: "):
            ids.append(int(line[4:]))
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
        if line == "event: end":
            break
    c.close()
    return events, ids
