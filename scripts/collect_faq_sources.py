"""Cache the user-selected FAQ privately and inventory source hashes/headings."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "research/tmp/faq"
BASE = "https://www.riftboundfaq.com"
CACHE.mkdir(parents=True, exist_ok=True)


class Parse(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.text, self.headings = set(), [], []
        self.heading = None
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.add(attrs["href"])
        if tag in {"h1", "h2", "h3"}:
            self.heading = []
    def handle_endtag(self, tag):
        if tag in {"h1", "h2", "h3"} and self.heading is not None:
            self.headings.append(" ".join(self.heading))
            self.heading = None
    def handle_data(self, data):
        data = data.strip()
        if data:
            self.text.append(data)
            if self.heading is not None:
                self.heading.append(data)


def fetch(url):
    path = urlparse(url).path
    stem = path.strip("/").replace("/", "__") or "home"
    target = CACHE / (stem + ".html")
    if target.exists():
        raw = target.read_text(encoding="utf-8")
    else:
        request = Request(url, headers={"User-Agent": "RiftLab rules conformance source audit"})
        with urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
        target.write_text(raw, encoding="utf-8")
    clean = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", raw, flags=re.S | re.I)
    all_content = Parse()
    all_content.feed(clean)
    main = re.search(r"<main\b[^>]*>(.*?)</main>", clean, flags=re.S | re.I)
    body = Parse()
    body.feed(main.group(1) if main else clean)
    (CACHE / (stem + ".txt")).write_text("\n".join(body.text), encoding="utf-8")
    return {"url": url, "sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "retrieved_at": datetime.now(timezone.utc).isoformat(), "headings": body.headings,
            "local_cache": str(target.relative_to(ROOT)).replace("\\", "/")}, all_content.links


home, links = fetch(BASE + "/")
about, extra = fetch(BASE + "/about-riftbound-faq")
urls = sorted({urljoin(BASE, link).split("#")[0] for link in links | extra
               if link.startswith("/") and ("/rulings/" in link or "/rules" in link)})
with ThreadPoolExecutor(max_workers=4) as pool:
    entries = [result[0] for result in pool.map(fetch, urls)]
inventory = {"priority": "FAQ rulings first, official rules otherwise, as requested by user",
             "note": "Raw reading cache is private/ignored; deliverables paraphrase rulings and cite URLs.",
             "sources": [home, about, *entries]}
output = ROOT / "research/audit/faq-source-index.json"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
print("Inventoried", len(inventory["sources"]), "sources")
for entry in entries:
    if "/cards/" not in entry["url"] or any(card in entry["url"] for card in
       ("irelia", "vex-apathetic", "star-crossed", "abandon", "sunken", "/flash")):
        print(entry["url"], entry["headings"])
