"""Regenere web/index.html a partir du gabarit et du style du prototype."""
import re, pathlib
r = pathlib.Path(__file__).resolve().parent.parent
g = (r / "scripts/gabarit_index.html").read_text()
m = re.search(r"<style>.*?</style>", (r / "prototype/index.html").read_text(), re.S)
(r / "web/index.html").write_text(g.replace("%%CSS%%", m.group(0)))
