"""Optional HTTPS acknowledgement relay. Deploy on reachable host; no GitHub state.

Not connected to game adapters in this prerelease. Bind localhost for tests.
"""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import ssl
import uuid
from .store import Store
from .team import Protocol


def server(address, protocol):
    latest = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log identities, credentials or packet contents.

        def do_POST(self):
            try:
                if self.path != "/v1/state":
                    raise ValueError("Unknown endpoint")
                n=int(self.headers.get("Content-Length", "0"))
                if not 1<=n<=16384:
                    raise ValueError("Invalid packet length")
                self.connection.settimeout(5)
                packet=json.loads(self.rfile.read(n))
                result=protocol.receive(packet)
                if result["fresh"]:
                    latest[result["sender"]]=result["body"]
                payload=json.dumps({"ack":result["ack"],"states":latest}).encode()
                self.send_response(200)
            except (ValueError, KeyError, TypeError, OSError):
                payload=b'{"error":"Packet rejected"}'
                self.send_response(400)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return HTTPServer(address,Handler)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--config",type=Path,required=True)
    args=p.parse_args()
    config=json.loads(args.config.read_text())
    store=Store(args.config.parent/"relay.sqlite")
    # A fresh session after server restart invalidates old traffic and requires regroup.
    session=uuid.uuid4().hex
    protocol=Protocol(store,session,config["identities"],{k:bytes.fromhex(v) for k,v in config["keys"].items()})
    httpd=server((config.get("bind","127.0.0.1"),config.get("port",8443)),protocol)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(config["cert"],config["key"])
    httpd.socket=ctx.wrap_socket(httpd.socket,server_side=True)
    print("Relay session:",session,flush=True)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        store.close()


if __name__=="__main__":
    main()
