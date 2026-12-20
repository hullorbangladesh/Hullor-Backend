"""Meta (Facebook) Conversions API — সার্ভার-সাইড ইভেন্ট। ব্রাউজারের Pixel ইভেন্টের সাথে একই event_id দিলে Meta ডুপ্লিকেট বাদ দেয়।
কোনো নতুন প্যাকেজ লাগে না (urllib)। টোকেন কখনো লগে/রেসপন্সে যায় না।"""
import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger("hullor.meta")

ALLOWED_RELAY_EVENTS = {"PageView", "ViewContent", "InitiateCheckout", "Contact"}
CUSTOM_DATA_KEYS = {"value", "currency", "content_ids", "content_type", "content_name", "contents", "num_items"}
DEFAULT_VERSION = "v25.0"


def _sha(value):
    value = (value or "").strip().lower()
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else None


def normalize_phone(phone):
    """01712345678 -> 8801712345678 (Meta: দেশের কোডসহ শুধু ডিজিট)"""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("01") and len(digits) == 11:
        digits = "88" + digits
    return digits


def build_user_data(*, phone="", name="", district="", ip=None, user_agent="", fbp="", fbc=""):
    first, _, last = (name or "").strip().partition(" ")
    data = {
        "ph": _sha(normalize_phone(phone)),
        "fn": _sha(first),
        "ln": _sha(last),
        "ct": _sha(re.sub(r"[^\w]", "", (district or "").lower())),
        "country": _sha("bd"),
        "client_ip_address": ip or None,
        "client_user_agent": user_agent or None,
        "fbp": fbp or None,
        "fbc": fbc or None,
    }
    return {k: v for k, v in data.items() if v}


def resolve_config(landing):
    """(pixel_id, token, test_code, version) — পেজের মান না থাকলে সেটিংসের ডিফল্ট।"""
    from .models import SiteSetting

    st = SiteSetting.load()
    pixel = (landing.pixel_id or st.meta_pixel_id or "").strip()
    token = (landing.capi_token or st.meta_capi_token or "").strip()
    test = (landing.test_event_code or st.meta_test_event_code or "").strip()
    return pixel, token, test, (st.meta_graph_version or DEFAULT_VERSION).strip()


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:400]
    except Exception as exc:
        return 0, f"{type(exc).__name__}"


def _deliver(pixel, token, version, payload):
    url = f"https://graph.facebook.com/{version}/{pixel}/events?{urllib.parse.urlencode({'access_token': token})}"
    status, text = _post(url, payload)
    if status != 200:
        logger.error("Meta CAPI failed: pixel=%s status=%s body=%s", pixel, status, text.replace(token, "***"))
    return status, text


def send_event(landing, event_name, *, event_id, url, user_data, custom_data=None):
    """CAPI কনফিগার না থাকলে কিছুই করে না (False)। settings.META_CAPI_ASYNC=True হলে ব্যাকগ্রাউন্ডে পাঠায়।"""
    pixel, token, test, version = resolve_config(landing)
    if not pixel or not token:
        return False
    event = {
        "event_name": event_name,
        "event_time": int(time.time()),
        "event_id": event_id,
        "event_source_url": url or "",
        "action_source": "website",
        "user_data": user_data,
    }
    if custom_data:
        event["custom_data"] = custom_data
    payload = {"data": [event]}
    if test:
        payload["test_event_code"] = test
    if getattr(settings, "META_CAPI_ASYNC", True):
        threading.Thread(target=_deliver, args=(pixel, token, version, payload), daemon=True).start()
    else:
        _deliver(pixel, token, version, payload)
    return True


def clean_custom_data(raw):
    if not isinstance(raw, dict):
        return {}
    out = {k: v for k, v in raw.items() if k in CUSTOM_DATA_KEYS}
    if "currency" not in out and "value" in out:
        out["currency"] = "BDT"
    return out
