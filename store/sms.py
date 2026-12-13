"""BulkSMSBD (bulksmsbd.net) দিয়ে SMS পাঠানো। API key কখনো কোডে রাখা হয় না — env থেকে আসে।"""
import json
import logging
import re
import urllib.parse
import urllib.request

from django.conf import settings

logger = logging.getLogger("hullor.sms")

# BulkSMSBD এর response code → (log এর জন্য মানে, কাস্টমারকে দেখানোর মেসেজ)
CODES = {
    1001: ("Invalid Number", "মোবাইল নম্বরটি সঠিক নয়।"),
    1002: ("Sender id not correct / disabled", None),
    1003: ("Required fields missing", None),
    1005: ("Internal Error", None),
    1006: ("Balance validity not available", None),
    1007: ("Balance insufficient", None),
    1011: ("User id not found", None),
    1012: ("Masking SMS must be sent in Bengali", None),
    1013: ("Sender id has no gateway for this api key", None),
    1014: ("Sender type name not found", None),
    1015: ("Sender id has no valid gateway", None),
    1018: ("Account owner is disabled", None),
    1031: ("Account not verified", None),
    1032: ("IP not whitelisted — BulkSMSBD ড্যাশবোর্ডে IP whitelist বন্ধ রাখুন (Render এর IP বদলায়)", None),
}
GENERIC = "এই মুহূর্তে SMS পাঠানো যাচ্ছে না। একটু পরে আবার চেষ্টা করুন।"


class SmsError(Exception):
    def __init__(self, user_message, code=None, meaning=""):
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code
        self.meaning = meaning  # শুধু অ্যাডমিন ডায়াগনস্টিকে দেখানো হয়


def to_intl(phone):
    """01XXXXXXXXX -> 8801XXXXXXXXX"""
    phone = re.sub(r"\D", "", phone or "")
    return phone if phone.startswith("88") else "88" + phone


def is_configured():
    return bool(settings.BULKSMSBD_API_KEY and settings.BULKSMSBD_SENDER_ID)


UA = "Mozilla/5.0 (compatible; HullorSMS/1.0)"  # কিছু গেটওয়ে/WAF ডিফল্ট Python User-Agent ব্লক করে


def _urls():
    """https আগে, তারপর কনফিগ করা URL (http হলে সেটা)। GET ব্যবহার হয়, যাতে redirect এ ডাটা হারায় না।"""
    given = settings.BULKSMSBD_URL
    https = given.replace("http://", "https://", 1)
    return [https] if https == given else [https, given]


def _call(base, params):
    url = base + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/plain, */*"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "replace")


def _parse_code(raw):
    try:
        return int(json.loads(raw).get("response_code"))
    except Exception:
        m = re.search(r"\b(\d{3,4})\b", raw)
        return int(m.group(1)) if m else 0


def send_sms(phone, message):
    if not is_configured():
        raise SmsError(GENERIC, code="not_configured", meaning="BULKSMSBD_API_KEY / BULKSMSBD_SENDER_ID সেট করা নেই")
    params = {
        "api_key": settings.BULKSMSBD_API_KEY,
        "type": "text",
        "number": to_intl(phone),
        "senderid": settings.BULKSMSBD_SENDER_ID,
        "message": message,
    }
    last = "no response"
    for base in _urls():
        try:
            raw = _call(base, params)
        except Exception as exc:  # network / timeout / HTTP error — পরের URL চেষ্টা
            last = f"{type(exc).__name__}: {exc}"
            logger.error("BulkSMSBD request failed (%s): %s", base.split("//")[0], last)
            continue
        code = _parse_code(raw)
        if code == 202:
            return True
        if code == 0:  # বোঝা যায়নি — পরের URL চেষ্টা
            last = f"unreadable response: {raw[:120]}"
            logger.error("BulkSMSBD unreadable response (%s): %s", base.split("//")[0], raw[:200])
            continue
        meaning, user_msg = CODES.get(code, ("Unknown response", None))
        logger.error("BulkSMSBD rejected SMS: code=%s (%s) raw=%s", code, meaning, raw[:200])
        raise SmsError(user_msg or GENERIC, code=code, meaning=meaning)
    raise SmsError(GENERIC, code="network", meaning=last)


def balance():
    """BulkSMSBD ব্যালেন্স রেসপন্স (ডায়াগনস্টিকের জন্য)। ব্যর্থ হলে {"error": ...}।"""
    if not settings.BULKSMSBD_API_KEY:
        return {"error": "BULKSMSBD_API_KEY সেট করা নেই"}
    last = ""
    for base in _urls():
        url = base.rsplit("/", 1)[0] + "/getBalanceApi"
        try:
            raw = _call(url, {"api_key": settings.BULKSMSBD_API_KEY})
            try:
                return json.loads(raw)
            except Exception:
                return {"raw": raw[:200]}
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
    return {"error": last}
