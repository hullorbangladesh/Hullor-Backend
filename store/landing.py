"""ল্যান্ডিং পেজ: পাবলিক ডাটা, দাম হিসাব ও সরাসরি অর্ডার তৈরি (কার্ট ছাড়া)।"""
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import meta
from .lang import split_bn_en
from .models import LandingImage, Order, OrderItem, OrderStatusHistory, ProductVariant, SiteSetting
from .services import MAX_QTY_PER_LINE, _stock_minus, delivery_charge_for
from .utils import file_url, product_image_urls

DUPLICATE_WINDOW = timedelta(minutes=10)
UTM_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "fbclid", "ad_id", "adset_id", "campaign_id", "placement")


def _bundles(landing):
    out = []
    for b in landing.bundles or []:
        try:
            qty, total = int(b.get("qty")), int(b.get("total"))
        except (TypeError, ValueError, AttributeError):
            continue
        if qty >= 1 and total > 0:
            out.append({"qty": qty, "label": str(b.get("label") or "")[:60], "total": total})
    return sorted(out, key=lambda x: x["qty"])


def unit_price(landing):
    return landing.offer_price if landing.offer_price is not None else landing.product.price


def old_price(landing):
    return landing.old_price if landing.old_price is not None else landing.product.old_price


def price_landing(landing, quantity, district):
    unit = unit_price(landing)
    subtotal = unit * quantity
    discount = 0
    for b in _bundles(landing):
        if b["qty"] == quantity:
            discount = max(0, subtotal - b["total"])
    after = subtotal - discount
    delivery = landing.delivery_override if landing.delivery_override is not None else delivery_charge_for(after, district)
    return {"unit_price": unit, "subtotal": subtotal, "discount": discount, "delivery_charge": delivery, "total": after + delivery}


def public_payload(landing, request):
    p = landing.product
    en = landing.lang == "en"
    st = SiteSetting.load()
    product_images = product_image_urls(p, request)
    gallery = [file_url(i.image, i.url, request) for i in landing.images.all() if i.kind == LandingImage.GALLERY]
    reviews_img = [file_url(i.image, i.url, request) for i in landing.images.all() if i.kind == LandingImage.REVIEW]
    pixel, token, _test, _ver = meta.resolve_config(landing)
    unit, old = unit_price(landing), old_price(landing)
    return {
        "slug": landing.slug, "lang": landing.lang, "accent_color": landing.accent_color,
        "badge": landing.badge, "headline": landing.headline or (p.name_en if en and p.name_en else p.name), "subheadline": landing.subheadline,
        "description": landing.description, "cta_text": landing.cta_text,
        "product": {
            "id": p.pk, "code": p.code, "name": p.name_en if en and p.name_en else p.name,
            "images": product_images,
            "variants": [{"id": v.pk, "size": v.size, "color": v.color, "color_hex": v.color_hex, "stock": v.stock, "available": v.stock > 0} for v in p.variants.all()],
        },
        "gallery": gallery, "review_images": reviews_img,
        "offer": {"price": unit, "old_price": old if old and old > unit else None, "discount_percent": round((1 - unit / old) * 100) if old and old > unit else 0},
        "bundles": _bundles(landing),
        "delivery": {"dhaka": st.delivery_charge_dhaka, "outside": st.delivery_charge_outside, "free_above": st.free_delivery_above, "override": landing.delivery_override},
        "max_quantity": min(landing.max_quantity or 5, MAX_QTY_PER_LINE),
        "benefits": landing.benefits or [], "faqs": landing.faqs or [], "reviews": landing.reviews or [], "video_url": landing.video_url,
        "countdown": {"enabled": landing.show_countdown, "minutes": landing.countdown_minutes},
        "stock_note": landing.stock_note, "ask_note": landing.ask_note, "show_call_button": landing.show_call_button,
        "contact": {"phone": st.phone, "whatsapp": st.whatsapp},
        "thanks": {"title": landing.thanks_title, "text": landing.thanks_text},
        "seo": {"noindex": landing.noindex, "meta_title": landing.meta_title, "meta_description": landing.meta_description,
                "og_image": (gallery or product_images or [None])[0]},
        "tracking": {
            "pixel_id": pixel, "capi": bool(pixel and token),
            "events": {"view_content": landing.ev_view_content, "initiate_checkout": landing.ev_initiate_checkout, "purchase": landing.ev_purchase, "contact": landing.ev_contact},
            "purchase_on_confirm": landing.purchase_on_confirm,
            "custom_head_code": landing.custom_head_code,
        },
        "business": {"name": st.store_name, "phone": st.phone, "email": st.email, "address": st.address_en if en and st.address_en else st.address},
    }


def _clean_utm(raw):
    if not isinstance(raw, dict):
        return {}
    return {k: str(raw[k])[:200] for k in UTM_KEYS if raw.get(k)}


@transaction.atomic
def create_landing_order(landing, data, *, ip=None, user_agent=""):
    """(order, duplicate) — একই ফোনে ১০ মিনিটে একই অর্ডার আবার এলে (ডাবল ট্যাপ) আগেরটাই ফেরত দেয়।"""
    product = landing.product
    if not landing.is_active or not product.is_active:
        raise ValidationError({"detail": "This offer is no longer available.", "code": "inactive"})
    max_qty = min(landing.max_quantity or 5, MAX_QTY_PER_LINE)
    qty = int(data["quantity"])
    if qty < 1 or qty > max_qty:
        raise ValidationError({"detail": f"Quantity must be between 1 and {max_qty}.", "code": "quantity"})
    variant = ProductVariant.objects.select_for_update(of=("self",)).filter(pk=data["variant_id"], product=product).first()
    if variant is None:
        raise ValidationError({"detail": "Please choose a valid option.", "code": "variant"})
    if variant.stock < qty:
        msg = "Sorry, this option is out of stock." if variant.stock == 0 else f"Only {variant.stock} left in stock."
        raise ValidationError({"detail": msg, "code": "out_of_stock"})

    priced = price_landing(landing, qty, data["district"])
    since = timezone.now() - DUPLICATE_WINDOW
    dup = (Order.objects.filter(landing_page=landing, phone=data["phone"], created_at__gte=since, total=priced["total"])
           .exclude(status__in=[Order.CANCELLED, Order.RETURNED]).order_by("-id").first())
    if dup is not None:
        return dup, True

    name_bn, name_en = split_bn_en(data["name"])
    addr_bn, addr_en = split_bn_en(data["address"])
    note_bn, note_en = split_bn_en(data.get("note", ""))
    order = Order.objects.create(
        user=None, customer_name=data["name"], customer_name_bn=name_bn, customer_name_en=name_en, phone=data["phone"],
        district=data["district"], address=data["address"], address_bn=addr_bn, address_en=addr_en,
        note=data.get("note", ""), note_bn=note_bn, note_en=note_en,
        subtotal=priced["subtotal"], discount=priced["discount"], delivery_charge=priced["delivery_charge"], total=priced["total"],
        coupon_code="", source="landing", landing_page=landing, utm=_clean_utm(data.get("utm")),
        fbp=(data.get("fbp") or "")[:120], fbc=(data.get("fbc") or "")[:200], event_id=(data.get("event_id") or uuid.uuid4().hex)[:64], source_url=(data.get("source_url") or "")[:500],
        client_ip=ip, user_agent=(user_agent or "")[:300],
    )
    images = product_image_urls(product, None)
    OrderItem.objects.create(order=order, product=product, variant=variant, name=product.name, code=product.code, size=variant.size,
                             color=variant.color, price=priced["unit_price"], quantity=qty, image=(images[0] if images else ""))
    ProductVariant.objects.filter(pk=variant.pk).update(stock=_stock_minus({"quantity": qty}))
    OrderStatusHistory.objects.create(order=order, status=Order.PENDING, note=f"অর্ডার করা হয়েছে (ল্যান্ডিং পেজ: {landing.slug})")
    return order, False


def _order_user_data(order):
    return meta.build_user_data(phone=order.phone, name=order.customer_name, district=order.district, ip=order.client_ip,
                                user_agent=order.user_agent, fbp=order.fbp, fbc=order.fbc)


def notify_order_placed(landing, order, source_url=""):
    """অর্ডার জমা হওয়ার পর Meta কে কী পাঠানো হবে।
    - purchase_on_confirm বন্ধ (ডিফল্ট): আগের মতো তখনই Purchase যায়; meta_purchase_sent=True করে রাখি, যাতে পরে কনফার্ম করলে দ্বিতীয়বার না যায়।
    - চালু: Lead যায়; Purchase যাবে অ্যাডমিনে কনফার্ম করলে (services.set_order_status)।"""
    if landing.purchase_on_confirm:
        return send_lead(landing, order, source_url)
    from .models import Order
    Order.objects.filter(pk=order.pk).update(meta_purchase_sent=True)
    order.meta_purchase_sent = True
    return send_purchase(landing, order, source_url)


def send_lead(landing, order, source_url=""):
    """অর্ডার ফর্ম জমা হলে সার্ভার-সাইড Lead (CAPI) — থ্যাংক-ইউ পেজের ব্রাউজার Lead এর সাথে একই event_id।
    (Purchase এখন এখানে যায় না; অ্যাডমিনে কনফার্ম করলে send_purchase চলে।)"""
    if not landing.ev_purchase:
        return False
    item = order.items.first()
    custom = {"content_type": "product", "content_ids": [item.code if item else str(landing.product_id)], "num_items": item.quantity if item else 1}
    return meta.send_event(landing, "Lead", event_id=order.event_id, url=source_url or order.source_url, user_data=_order_user_data(order), custom_data=custom)


def send_purchase(landing, order, source_url=""):
    """সার্ভার-সাইড Purchase (CAPI) — অ্যাডমিনে অর্ডার কনফার্ম (বা তার পরের ধাপ) হলে একবার যায়।"""
    if not landing.ev_purchase:
        return False
    item = order.items.first()
    user_data = _order_user_data(order)
    source_url = source_url or order.source_url or f"{(getattr(settings, 'SITE_URL', '') or 'https://www.tryhullor.com').rstrip('/')}/lp/{landing.slug}"
    custom = {"currency": "BDT", "value": order.total, "content_type": "product", "content_ids": [item.code if item else str(landing.product_id)],
              "contents": [{"id": item.code, "quantity": item.quantity, "item_price": item.price}] if item else [],
              "num_items": item.quantity if item else 1, "order_id": order.number}
    return meta.send_event(landing, "Purchase", event_id=order.event_id, url=source_url, user_data=user_data, custom_data=custom)
