"""Serveur statique de test qui imite GitHub Pages : en-tete Cache-Control max-age=600.
Usage : python3 serveur_test.py PORT DOSSIER"""
import sys, functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
class H(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "max-age=600")
        super().end_headers()
port, dossier = int(sys.argv[1]), sys.argv[2]
ThreadingHTTPServer(("", port), functools.partial(H, directory=dossier)).serve_forever()
