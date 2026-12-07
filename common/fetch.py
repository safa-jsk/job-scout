"""HTTP fetching shared by both scouts: robots.txt, per-host throttle, retries,
JS rendering (Playwright), PDF text and OCR (Tesseract)."""
from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
import warnings
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .robots import RobotsTxt

try:
    from pypdf import PdfReader
except ImportError:  # optional
    PdfReader = None

ROOT = Path(__file__).resolve().parent.parent   # repo root (tessdata/)
TIMEOUT = 25
MAX_PDF_BYTES = 15 * 1024 * 1024
MIN_HOST_GAP = 0.5   # seconds between two requests to the same host, across all threads
MAX_CRAWL_DELAY = 10.0   # a robots.txt Crawl-delay above this is capped

SKIP_EXT = re.compile(r"\.(?:zip|rar|docx?|xlsx?|pptx?|mp4|mp3|avi|css|js|ico|svg)(?:\?|$)", re.I)
IMG_EXT = re.compile(r"\.(?:jpe?g|png|webp|gif)(?:\?|$)", re.I)
PDF_EXT = re.compile(r"\.pdf(?:\?|$)", re.I)

log = logging.getLogger("scout.fetch")


def same_site(url: str, home: str) -> bool:
    a = urlparse(url).netloc.lower().removeprefix("www.")
    b = urlparse(home).netloc.lower().removeprefix("www.")
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def clean_url(base: str, href: str) -> str | None:
    if not href or href.startswith(("mailto:", "tel:", "javascript:")):
        return None
    if href.startswith("#") and not href.startswith(("#/", "#!/")):
        return None  # in-page anchor (but keep SPA hash routes)
    u, frag = urldefrag(urljoin(base, href.strip()))
    if frag.startswith(("/", "!/")):
        u += "#" + frag  # SPA hash route (e.g. career.bracu.ac.bd/#/jobs-details/249)
    return u if u.startswith("http") else None


META_CHARSET_RE = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-:.]+)""", re.I)


def decode_html(r) -> str:
    """Page text with the right charset. requests falls back to ISO-8859-1 when the header names
    no charset, which garbles UTF-8 pages ('Manager â Finance'): then use the page's
    <meta charset>, else UTF-8 if the bytes decode as UTF-8, else requests' guess."""
    if "charset" in (r.headers.get("content-type") or "").lower():
        return r.text
    raw = r.content
    m = META_CHARSET_RE.search(raw[:4096])
    for enc in ([m.group(1).decode("ascii", "ignore")] if m else []) + ["utf-8"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode(r.apparent_encoding or "latin-1", errors="replace")


class HostThrottle:
    """Keeps requests to one host at least `gap` seconds apart, across all worker threads.
    Each caller reserves the next free slot under a lock, then sleeps outside it."""

    def __init__(self, gap: float = MIN_HOST_GAP):
        self.gap = gap
        self._next: dict[str, float] = {}
        self._host_gap: dict[str, float] = {}   # longer gaps from robots.txt Crawl-delay
        self._lock = threading.Lock()

    def set_host_gap(self, url: str, gap: float):
        with self._lock:
            self._host_gap[urlparse(url).netloc.lower()] = gap

    def wait(self, url: str):
        host = urlparse(url).netloc.lower()
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next.get(host, 0.0))
            self._next[host] = slot + max(self.gap, self._host_gap.get(host, 0.0))
        if slot > now:
            time.sleep(slot - now)


class Fetcher:
    def __init__(self, ua: str, product_token: str, render: bool = False, ocr: bool = False,
                 respect_robots: bool = True, min_host_gap: float = MIN_HOST_GAP):
        self.ua = ua
        self.product_token = product_token   # name matched against robots.txt User-agent lines
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": ua, "Accept-Language": "en,bn;q=0.8"})
        self.render = render
        self.ocr = ocr
        self.respect_robots = respect_robots
        self.throttle = HostThrottle(min_host_gap)
        self._robots: dict[str, RobotsTxt | None] = {}
        self._robots_locks: dict[str, threading.Lock] = {}
        self._robots_guard = threading.Lock()
        self.failures: dict[str, str] = {}   # url -> why the last GET failed ("HTTP 403", "timeout"…)
        if render:
            try:
                from playwright.sync_api import sync_playwright  # noqa: F401
            except ImportError:
                log.warning("--render needs `pip install playwright && playwright install chromium`; ignoring")
                self.render = False
        self.ocr_lang = "eng"
        self.ocr_config = ""
        if ocr:
            self.ocr = self._setup_ocr()

    # ---- OCR setup -------------------------------------------------------- #
    def _setup_ocr(self) -> bool:
        """Find Tesseract (it is often installed but not on PATH) and pick languages.
        The repo's tessdata/ folder (eng + ben) is used when present."""
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
        except ImportError:
            log.warning("--ocr needs `pip install pytesseract pillow pypdfium2`; ignoring")
            return False
        import shutil
        cmd = shutil.which("tesseract")
        if not cmd:
            for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                      r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                      os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
                if os.path.exists(p):
                    cmd = p
                    break
        if not cmd:
            log.warning("--ocr: Tesseract not found (install it from "
                        "https://github.com/UB-Mannheim/tesseract/wiki); ignoring")
            return False
        pytesseract.pytesseract.tesseract_cmd = cmd
        local = ROOT / "tessdata"
        if local.is_dir():
            # Env var, not --tessdata-dir: pytesseract mangles quoted paths on Windows.
            os.environ["TESSDATA_PREFIX"] = str(local)
        try:
            langs = set(pytesseract.get_languages(config=self.ocr_config))
        except Exception as e:  # noqa: BLE001
            log.warning("--ocr: Tesseract failed to start (%s); ignoring", e)
            return False
        self.ocr_lang = "+".join(l for l in ("eng", "ben") if l in langs) or "eng"
        log.info("OCR enabled: %s, languages %s", cmd, self.ocr_lang)
        return True

    def _ocr_image(self, img) -> str:
        import pytesseract
        return pytesseract.image_to_string(img, lang=self.ocr_lang, config=self.ocr_config)

    # ---- robots.txt ------------------------------------------------------- #
    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        p = urlparse(url)
        root = f"{p.scheme}://{p.netloc}"
        with self._robots_guard:
            lock = self._robots_locks.setdefault(root, threading.Lock())
        with lock:  # one robots.txt fetch per host, even with many threads
            if root not in self._robots:
                self._robots[root] = self._fetch_robots(root)
        rp = self._robots[root]
        return True if rp is None else rp.can_fetch(self.product_token, url)

    def _fetch_robots(self, root: str) -> RobotsTxt | None:
        """None = no usable robots.txt (missing, error, non-200): everything allowed."""
        self.throttle.wait(root)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                r = self.session.get(root + "/robots.txt", timeout=10, verify=False)
        except requests.RequestException:
            return None
        if r.status_code != 200 or "html" in r.headers.get("content-type", "").lower():
            return None   # some sites answer robots.txt with their HTML homepage
        rp = RobotsTxt(r.text)
        delay = rp.crawl_delay(self.product_token)
        if delay:
            self.throttle.set_host_gap(root, min(delay, MAX_CRAWL_DELAY))
        return rp

    # ---- fetching --------------------------------------------------------- #
    def get(self, url: str, insecure_ok: bool = True) -> requests.Response | None:
        """GET with retries. Many BD sites have broken TLS chains, so with insecure_ok the
        request is retried without certificate verification (read-only public pages).
        ATS / JSON APIs pass insecure_ok=False."""
        if not self.allowed(url):
            log.debug("robots.txt disallows %s", url)
            self.failures[url] = "robots.txt disallows"
            return None
        verifies = (True, False) if insecure_ok else (True,)
        for attempt in range(2):
            for verify in verifies:
                try:
                    self.throttle.wait(url)
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        r = self.session.get(url, timeout=TIMEOUT, verify=verify, allow_redirects=True)
                    if r.status_code >= 400:
                        log.debug("HTTP %s for %s", r.status_code, url)
                        self.failures[url] = f"HTTP {r.status_code}"
                        return None
                    self.failures.pop(url, None)
                    return r
                except requests.exceptions.SSLError:
                    self.failures[url] = "TLS error"
                    continue
                except requests.RequestException as e:
                    log.debug("fetch error %s: %s", url, e)
                    self.failures[url] = ("timeout" if isinstance(e, requests.Timeout) else
                                          "DNS / connection failed" if isinstance(e, requests.ConnectionError)
                                          else type(e).__name__)
                    break
            time.sleep(1.5 * (attempt + 1))
        return None

    def request_json(self, method: str, url: str, *, json_body=None, params=None):
        """GET/POST a public JSON API (ATS boards). Certificates are always verified; robots.txt
        and the per-host throttle apply. Returns the decoded JSON, or None."""
        if not self.allowed(url):
            log.debug("robots.txt disallows %s", url)
            return None
        for attempt in range(2):
            try:
                self.throttle.wait(url)
                r = self.session.request(method, url, json=json_body, params=params, timeout=TIMEOUT,
                                         headers={"Accept": "application/json"})
            except requests.RequestException as e:
                log.debug("api error %s: %s", url, e)
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                log.debug("HTTP %s for %s", r.status_code, url)
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code >= 400:
                log.debug("HTTP %s for %s", r.status_code, url)
                return None
            try:
                return r.json()
            except ValueError:
                log.debug("not JSON: %s", url)
                return None
        return None

    def get_html(self, url: str) -> tuple[str, str] | None:
        """Return (final_url, html)."""
        r = self.get(url)
        if r is None:
            return None
        ctype = r.headers.get("content-type", "")
        if "html" not in ctype and "xml" not in ctype and ctype:
            return None
        text = decode_html(r)
        final = r.url
        spa_route = "#/" in url or "#!/" in url
        if spa_route:
            final = url  # requests drops the #/route; the browser needs it
        if self.render and (spa_route or self._needs_render(text)):
            rendered = self._render(final)
            if rendered:
                text = rendered
        return final, text

    @staticmethod
    def _needs_render(html: str) -> bool:
        """True for pages whose content/links are built by JavaScript: little visible
        text or almost no links once <script>/<style> are removed."""
        soup = BeautifulSoup(html, "html.parser")
        for t in soup(["script", "style", "noscript", "template"]):
            t.decompose()
        visible = len(soup.get_text(" ", strip=True))
        links = len(soup.find_all("a", href=True))
        return visible < 400 or links < 5

    def _render(self, url: str) -> str | None:
        self.throttle.wait(url)
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                b = pw.chromium.launch()
                try:
                    pg = b.new_page(user_agent=self.ua, ignore_https_errors=True)
                    # "networkidle" never fires on sites with constant analytics
                    # traffic, so wait for load and then give scripts a moment.
                    pg.goto(url, timeout=45000, wait_until="load")
                    try:
                        pg.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:  # noqa: BLE001 - busy page; use what has rendered
                        pass
                    pg.wait_for_timeout(1500)
                    return pg.content()
                finally:
                    b.close()
        except Exception as e:  # noqa: BLE001
            log.debug("render failed %s: %s", url, e)
            return None

    def get_pdf_text(self, url: str) -> str:
        if PdfReader is None:
            return ""
        r = self.get(url)
        if r is None or len(r.content) > MAX_PDF_BYTES:
            return ""
        try:
            reader = PdfReader(io.BytesIO(r.content))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:15])
        except Exception as e:  # noqa: BLE001
            log.debug("pdf parse failed %s: %s", url, e)
            return ""
        if len(text.strip()) < 40 and self.ocr:
            text = self._ocr_pdf(r.content) or text
        return text

    def _ocr_pdf(self, data: bytes) -> str:
        """OCR the first 4 pages of a scanned PDF. Uses pypdfium2 (pip only, no
        Poppler needed); falls back to pdf2image if that is what's installed."""
        try:
            try:
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(data)
                pages = [doc[i].render(scale=200 / 72).to_pil() for i in range(min(4, len(doc)))]
            except ImportError:
                from pdf2image import convert_from_bytes
                pages = convert_from_bytes(data, dpi=200, first_page=1, last_page=4)
            return "\n".join(self._ocr_image(p) for p in pages)
        except Exception as e:  # noqa: BLE001
            log.debug("pdf ocr failed: %s", e)
            return ""

    def get_image_text(self, url: str) -> str:
        if not self.ocr:
            return ""
        r = self.get(url)
        if r is None or len(r.content) > MAX_PDF_BYTES:
            return ""
        try:
            from PIL import Image
            return self._ocr_image(Image.open(io.BytesIO(r.content)))
        except Exception as e:  # noqa: BLE001
            log.debug("image ocr failed %s: %s", url, e)
            return ""
