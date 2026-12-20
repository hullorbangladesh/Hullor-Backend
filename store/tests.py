from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Category, Coupon, Order, Product, ProductVariant, SiteSetting

User = get_user_model()


@override_settings(OTP_DEV_ECHO=True, REGISTER_REQUIRES_OTP=False)  # SMS কনফিগার ছাড়া টেস্টে OTP রেসপন্সে ফেরত আসে
class ShopFlowTests(APITestCase):
    def setUp(self):
        self.cat = Category.objects.create(name="শার্ট", slug="shirt")
        self.p = Product.objects.create(name="Test Shirt", code="tsh1", category=self.cat, price=500, old_price=800)
        self.v = ProductVariant.objects.create(product=self.p, size="M", color="Red", stock=5)
        self.v2 = ProductVariant.objects.create(product=self.p, size="L", color="Red", stock=1)
        Coupon.objects.create(code="SAVE10", discount_type="percent", value=10, min_order=500)

    def register(self, phone="01711111111"):
        r = self.client.post("/api/auth/register/", {"name": "Rakib", "phone": phone, "password": "secret1"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["access"])
        return r.data

    def checkout_payload(self, **kw):
        base = {"items": [{"variant_id": self.v.id, "quantity": 2}], "name": "Rakib", "phone": "+880 1711-111111",
                "district": "Dhaka", "address": "House 1, Road 2, Dhanmondi", "coupon_code": "save10"}
        base.update(kw)
        return base

    def test_auth_flow(self):
        self.register()
        self.assertEqual(self.client.get("/api/auth/me/").data["phone"], "01711111111")
        self.client.credentials()
        r = self.client.post("/api/auth/login/", {"identifier": "০১৭১১১১১১১১", "password": "secret1"}, format="json")
        self.assertEqual(r.status_code, 200)
        bad = self.client.post("/api/auth/login/", {"identifier": "01711111111", "password": "nope"}, format="json")
        self.assertEqual(bad.status_code, 400)
        dup = self.client.post("/api/auth/register/", {"name": "X", "phone": "01711111111", "password": "secret1"}, format="json")
        self.assertEqual(dup.status_code, 400)
        ref = self.client.post("/api/auth/refresh/", {"refresh": r.data["refresh"]}, format="json")
        self.assertEqual(ref.status_code, 200)

    def test_catalog(self):
        r = self.client.get("/api/products/?category=shirt&search=tsh")
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(r.data["results"][0]["discount_percent"], 38)
        d = self.client.get("/api/products/tsh1/")
        self.assertEqual(d.status_code, 200)
        self.assertEqual(len(d.data["variants"]), 2)
        self.assertEqual(self.client.get("/api/categories/").data[0]["product_count"], 1)
        self.assertEqual(self.client.get("/api/products/?ordering=price_asc&in_stock=1").data["count"], 1)

    def test_cart_validate(self):
        r = self.client.post("/api/cart/validate/", {"items": [{"variant_id": self.v.id, "quantity": 2}], "coupon_code": "SAVE10"}, format="json")
        self.assertEqual(r.data["subtotal"], 1000)
        self.assertEqual(r.data["discount"], 100)
        self.assertEqual(r.data["total"], 900)
        over = self.client.post("/api/cart/validate/", {"items": [{"variant_id": self.v2.id, "quantity": 3}]}, format="json")
        self.assertFalse(over.data["ok"])

    # ------------------------------------------------------------ guest checkout + OTP
    def _verify_phone(self, phone="01711111111"):
        sent = self.client.post("/api/otp/send/", {"phone": phone}, format="json")
        self.assertEqual(sent.status_code, 200, sent.data)
        code = sent.data["dev_code"]  # SMS কনফিগার না থাকলে টেস্টে কোড ফেরত আসে
        ok = self.client.post("/api/otp/verify/", {"phone": phone, "code": code}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        return ok.data["otp_token"]

    def test_guest_order_needs_otp(self):
        SiteSetting.objects.update_or_create(pk=1, defaults={"require_otp": True})
        r = self.client.post("/api/orders/", self.checkout_payload(), format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "otp_required")
        self.assertEqual(Order.objects.count(), 0)

    def test_guest_order_with_otp_and_track(self):
        SiteSetting.objects.update_or_create(pk=1, defaults={"require_otp": True})
        token = self._verify_phone()
        r = self.client.post("/api/orders/", self.checkout_payload(otp_token=token), format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertIsNone(Order.objects.get().user)
        self.v.refresh_from_db()
        self.assertEqual(self.v.stock, 3)
        # একই token দিয়ে দ্বিতীয় অর্ডার হবে না
        again = self.client.post("/api/orders/", self.checkout_payload(otp_token=token), format="json")
        self.assertEqual(again.status_code, 400)
        # গেস্ট নম্বর+ফোন দিয়ে ট্র্যাক করতে পারবে, ভুল ফোনে পারবে না
        num = r.data["number"]
        ok = self.client.get(f"/api/orders/track/?number={num}&phone=01711111111")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get(f"/api/orders/track/?number={num}&phone=01799999999").status_code, 404)
        # গেস্ট অর্ডার লিস্ট দেখতে পারবে না
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)

    def test_otp_token_bound_to_phone_and_wrong_code(self):
        SiteSetting.objects.update_or_create(pk=1, defaults={"require_otp": True})
        token = self._verify_phone("01711111111")
        r = self.client.post("/api/orders/", self.checkout_payload(otp_token=token, phone="01822222222"), format="json")
        self.assertEqual(r.status_code, 400)
        self.client.post("/api/otp/send/", {"phone": "01833333333"}, format="json")
        bad = self.client.post("/api/otp/verify/", {"phone": "01833333333", "code": "000000"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.data["code"], "otp_invalid")

    def test_otp_resend_cooldown(self):
        self.client.post("/api/otp/send/", {"phone": "01711111111"}, format="json")
        r = self.client.post("/api/otp/send/", {"phone": "01711111111"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "otp_wait")

    def test_guest_order_without_otp_by_default(self):
        self.assertFalse(SiteSetting.load().require_otp)
        r = self.client.post("/api/orders/", self.checkout_payload(), format="json")
        self.assertEqual(r.status_code, 201, r.data)

    def test_otp_sms_gateway(self):
        from unittest import mock

        from django.test import override_settings

        with override_settings(BULKSMSBD_API_KEY="k", BULKSMSBD_SENDER_ID="880961", OTP_DEV_ECHO=False):
            captured = {}

            class Resp:
                def __init__(self, body): self.body = body
                def read(self): return self.body
                def __enter__(self): return self
                def __exit__(self, *a): return False

            def fake_ok(req, timeout=0):
                captured["body"] = req.full_url
                return Resp(b'{"response_code":202,"success_message":"SMS Submitted Successfully"}')

            with mock.patch("store.sms.urllib.request.urlopen", fake_ok):
                r = self.client.post("/api/otp/send/", {"phone": "01711111111"}, format="json")
            self.assertEqual(r.status_code, 200, r.data)
            self.assertNotIn("dev_code", r.data)
            self.assertIn("number=8801711111111", captured["body"])
            self.assertIn("senderid=880961", captured["body"])
            # গেটওয়ে ব্যর্থ (যেমন ব্যালেন্স শেষ 1007) হলে ক্লিন এরর, OTP row থাকে না
            Order.objects.all().delete()
            from .models import PhoneOTP
            PhoneOTP.objects.all().delete()
            with mock.patch("store.sms.urllib.request.urlopen", lambda req, timeout=0: Resp(b'{"response_code":1007}')):
                r = self.client.post("/api/otp/send/", {"phone": "01711111111"}, format="json")
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.data["code"], "sms_failed")
            self.assertEqual(PhoneOTP.objects.count(), 0)

    def test_sms_not_configured_in_production(self):
        from django.test import override_settings

        with override_settings(OTP_DEV_ECHO=False):
            r = self.client.post("/api/otp/send/", {"phone": "01711111111"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "sms_unavailable")

    # ------------------------------------------------------------ bilingual customer data + content
    def test_order_language_fields(self):
        self.client.post("/api/orders/", self.checkout_payload(name="Rakib Hasan", address="House 1, Road 2, Dhanmondi", note="Call me", coupon_code=""), format="json")
        self.client.post("/api/orders/", self.checkout_payload(name="রাকিব", address="বাসা ১, রোড ২, ধানমন্ডি", note="", coupon_code=""), format="json")
        en_o, bn_o = Order.objects.order_by("id")
        self.assertEqual((en_o.customer_name_en, en_o.customer_name_bn, en_o.address_en, en_o.address_bn, en_o.note_en, en_o.note_bn),
                         ("Rakib Hasan", "", "House 1, Road 2, Dhanmondi", "", "Call me", ""))
        self.assertEqual((bn_o.customer_name_bn, bn_o.customer_name_en, bn_o.address_bn, bn_o.address_en, bn_o.note_bn, bn_o.note_en),
                         ("রাকিব", "", "বাসা ১, রোড ২, ধানমন্ডি", "", "", ""))
        self.assertEqual(bn_o.customer_name, "রাকিব")

    def test_public_lang_param(self):
        s = SiteSetting.load()
        self.assertEqual(self.client.get("/api/settings/").data["announcement"], "সারা বাংলাদেশে ক্যাশ অন ডেলিভারি")
        self.assertEqual(self.client.get("/api/settings/?lang=en").data["announcement"], "Cash on delivery across Bangladesh")
        s.announcement_en = ""; s.save()
        self.assertEqual(self.client.get("/api/settings/?lang=en").data["announcement"], "সারা বাংলাদেশে ক্যাশ অন ডেলিভারি")
        self.p.name, self.p.name_en = "টেস্ট শার্ট", "Test Shirt EN"; self.p.save()
        self.cat.name_en = "Shirts"; self.cat.save()
        bn = self.client.get(f"/api/products/{self.p.slug}/").data
        en = self.client.get(f"/api/products/{self.p.slug}/?lang=en").data
        self.assertEqual((bn["name"], bn["category"]["name"]), ("টেস্ট শার্ট", "শার্ট"))
        self.assertEqual((en["name"], en["category"]["name"]), ("Test Shirt EN", "Shirts"))

    def test_order_cod_stock_and_cancel(self):
        self.register()
        r = self.client.post("/api/orders/", self.checkout_payload(), format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["total"], 900)
        self.assertEqual(r.data["payment_method"], "cod")
        self.assertEqual(r.data["phone"], "01711111111")
        self.v.refresh_from_db()
        self.assertEqual(self.v.stock, 3)
        self.assertEqual(Coupon.objects.get(code="SAVE10").used_count, 1)
        num = r.data["number"]
        self.assertEqual(len(self.client.get("/api/orders/").data["results"]), 1)
        self.assertEqual(self.client.get(f"/api/orders/{num}/").data["items"][0]["quantity"], 2)
        c = self.client.post(f"/api/orders/{num}/cancel/")
        self.assertEqual(c.data["status"], "cancelled")
        self.v.refresh_from_db()
        self.assertEqual(self.v.stock, 5)

    def test_oversell_blocked(self):
        self.register()
        r = self.client.post("/api/orders/", self.checkout_payload(items=[{"variant_id": self.v2.id, "quantity": 2}], coupon_code=""), format="json")
        self.assertEqual(r.status_code, 400)
        self.v2.refresh_from_db()
        self.assertEqual(self.v2.stock, 1)

    def test_other_user_cannot_see_order(self):
        self.register()
        num = self.client.post("/api/orders/", self.checkout_payload(), format="json").data["number"]
        self.register("01822222222")
        self.assertEqual(self.client.get(f"/api/orders/{num}/").status_code, 404)

    def test_delivery_charge(self):
        s = SiteSetting.load()
        s.delivery_charge_dhaka, s.delivery_charge_outside = 60, 120
        s.save()
        d = self.client.post("/api/cart/validate/", {"items": [{"variant_id": self.v.id, "quantity": 1}], "district": "Dhaka"}, format="json").data
        o = self.client.post("/api/cart/validate/", {"items": [{"variant_id": self.v.id, "quantity": 1}], "district": "Sylhet"}, format="json").data
        self.assertEqual((d["delivery_charge"], o["delivery_charge"]), (60, 120))

    def test_wishlist_and_review(self):
        self.register()
        self.assertTrue(self.client.post("/api/wishlist/", {"product_id": self.p.id}, format="json").data["wishlisted"])
        self.assertEqual(self.client.get("/api/wishlist/").data["ids"], [self.p.id])
        self.assertEqual(self.client.post("/api/products/tsh1/reviews/", {"rating": 5}, format="json").status_code, 403)
        num = self.client.post("/api/orders/", self.checkout_payload(coupon_code=""), format="json").data["number"]
        order = Order.objects.get(number=num)
        from .services import set_order_status
        set_order_status(order, "delivered")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "paid")
        r = self.client.post("/api/products/tsh1/reviews/", {"rating": 4, "comment": "ভালো"}, format="json")
        self.assertEqual(r.data["count"], 1)
        self.assertEqual(self.client.get("/api/products/").data["results"][0]["rating_avg"], 4.0)


class AdminApiTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("01700000000", "pw12345", name="Admin")
        self.user = User.objects.create_user("01711111111", "pw12345", name="User")

    def login(self, user):
        r = self.client.post("/api/auth/login/", {"identifier": user.phone, "password": "pw12345"}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["access"])

    def test_customer_forbidden(self):
        self.login(self.user)
        self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, 403)
        self.client.credentials()
        self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, 401)

    def test_admin_settings_bilingual_and_about_image(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        self.login(self.admin)
        buf = io.BytesIO(); Image.new("RGB", (30, 30), "blue").save(buf, "PNG")
        r = self.client.patch("/api/admin/settings/", {
            "announcement": "সারা বাংলাদেশে ক্যাশ অন ডেলিভারি", "announcement_en": "Cash on delivery nationwide",
            "about_title_en": "Our story", "about_text_en": "Para one\n\nPara two", "require_otp": "false",
            "free_delivery_above": "", "delivery_charge_dhaka": "60",
            "about_image": SimpleUploadedFile("a.png", buf.getvalue(), content_type="image/png"),
        }, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["about_image_src"])
        self.assertIsNone(r.data["free_delivery_above"])
        self.assertFalse(r.data["require_otp"])
        self.client.credentials()
        pub = self.client.get("/api/settings/?lang=en").data
        self.assertEqual(pub["announcement"], "Cash on delivery nationwide")
        self.assertEqual(pub["about_title"], "Our story")
        self.assertTrue(pub["about_image"])
        self.assertNotIn("require_otp", pub)
        self.login(self.admin)
        b = self.client.post("/api/admin/banners/", {"button_text": "কিনুন", "button_text_en": "Shop now", "link": "/shop"}, format="json")
        self.assertEqual(b.status_code, 201, b.data)
        self.client.credentials()
        self.assertEqual(self.client.get("/api/banners/?lang=en").data[0]["button_text"], "Shop now")
        self.assertEqual(self.client.get("/api/banners/").data[0]["button_text"], "কিনুন")

    def test_admin_catalog_crud_and_orders(self):
        self.login(self.admin)
        c = self.client.post("/api/admin/categories/", {"name": "Polo"}, format="json")
        self.assertEqual(c.status_code, 201, c.data)
        p = self.client.post("/api/admin/products/", {
            "name": "Polo Shirt", "category": c.data["id"], "price": 400, "old_price": 600,
            "variants": [{"size": "M", "color": "Green", "stock": 10}, {"size": "L", "color": "Green", "stock": 0}],
        }, format="json")
        self.assertEqual(p.status_code, 201, p.data)
        self.assertTrue(p.data["code"].startswith("HL"))
        self.assertEqual(p.data["total_stock"], 10)
        pid, vid = p.data["id"], p.data["variants"][0]["id"]
        u = self.client.patch(f"/api/admin/products/{pid}/", {"variants": [{"id": vid, "size": "M", "color": "Green", "stock": 7}]}, format="json")
        self.assertEqual(u.status_code, 200, u.data)
        self.assertEqual(len(u.data["variants"]), 1)
        img = self.client.post(f"/api/admin/products/{pid}/images/", {"url": "https://example.com/a.jpg"}, format="json")
        self.assertEqual(img.status_code, 201, img.data)
        self.assertEqual(self.client.delete(f"/api/admin/products/{pid}/images/{img.data[0]['id']}/").status_code, 204)

        # customer places order
        self.login(self.user)
        o = self.client.post("/api/orders/", {"items": [{"variant_id": vid, "quantity": 2}], "name": "U", "phone": "01711111111",
                                              "district": "Dhaka", "address": "Somewhere long address"}, format="json")
        self.assertEqual(o.status_code, 201, o.data)
        self.login(self.admin)
        lst = self.client.get("/api/admin/orders/?status=pending")
        self.assertEqual(lst.data["count"], 1)
        st = self.client.post(f"/api/admin/orders/{o.data['id']}/status/", {"status": "shipped", "note": "Pathao"}, format="json")
        self.assertEqual(st.data["status"], "shipped")
        self.assertEqual(len(st.data["history"]), 2)
        self.client.post(f"/api/admin/orders/{o.data['id']}/status/", {"status": "cancelled"}, format="json")
        self.assertEqual(self.client.get(f"/api/admin/products/{pid}/").data["total_stock"], 7)
        d = self.client.get("/api/admin/dashboard/")
        self.assertEqual(d.status_code, 200)
        self.assertEqual(len(d.data["sales_by_day"]), 14)
        self.assertEqual(self.client.get("/api/admin/customers/").data["count"], 2)
        self.assertEqual(self.client.get("/api/admin/orders/counts/").data["cancelled"], 1)
        self.assertEqual(self.client.patch("/api/admin/settings/", {"delivery_charge_outside": 120}, format="json").data["delivery_charge_outside"], 120)
        cp = self.client.post("/api/admin/coupons/", {"code": "x1", "discount_type": "fixed", "value": 50}, format="json")
        self.assertEqual(cp.data["code"], "X1")


@override_settings(OTP_DEV_ECHO=True, REGISTER_REQUIRES_OTP=True)
class AccountOtpTests(APITestCase):
    def send(self, phone, purpose):
        r = self.client.post("/api/otp/send/", {"phone": phone, "purpose": purpose}, format="json")
        return r

    def test_register_needs_otp(self):
        payload = {"name": "Rakib", "phone": "01711111111", "password": "secret1"}
        r = self.client.post("/api/auth/register/", payload, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "otp_required")
        self.assertFalse(User.objects.exists())
        bad = self.client.post("/api/auth/register/", {**payload, "code": "123456"}, format="json")
        self.assertEqual(bad.status_code, 400)  # কোড পাঠানোই হয়নি
        sent = self.send("01711111111", "register")
        self.assertEqual(sent.status_code, 200, sent.data)
        wrong = self.client.post("/api/auth/register/", {**payload, "code": "000000"}, format="json")
        self.assertEqual(wrong.data["code"], "otp_invalid")
        ok = self.client.post("/api/auth/register/", {**payload, "code": sent.data["dev_code"]}, format="json")
        self.assertEqual(ok.status_code, 201, ok.data)
        self.assertTrue(User.objects.filter(phone="01711111111").exists())
        # একই কোড দ্বিতীয়বার চলে না
        again = self.client.post("/api/auth/register/", {**payload, "phone": "01711111111", "code": sent.data["dev_code"]}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_register_code_is_bound_to_phone_and_purpose(self):
        sent = self.send("01711111111", "register")
        other = self.client.post("/api/auth/register/", {"name": "X", "phone": "01822222222", "password": "secret1", "code": sent.data["dev_code"]}, format="json")
        self.assertEqual(other.status_code, 400)
        # reset এর কোড দিয়ে রেজিস্টার হয় না
        User.objects.create_user(phone="01833333333", password="oldpass1", name="Old")
        reset_sent = self.send("01833333333", "reset")
        self.send("01944444444", "register")
        r = self.client.post("/api/auth/register/", {"name": "Y", "phone": "01944444444", "password": "secret1", "code": reset_sent.data["dev_code"]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_register_existing_phone_sends_no_sms(self):
        User.objects.create_user(phone="01711111111", password="secret1", name="A")
        r = self.send("01711111111", "register")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "phone_taken")

    def test_password_reset_flow(self):
        User.objects.create_user(phone="01711111111", password="oldpass1", name="A")
        sent = self.send("01711111111", "reset")
        self.assertEqual(sent.status_code, 200, sent.data)
        bad = self.client.post("/api/auth/password/reset/", {"phone": "01711111111", "code": "000000", "new_password": "newpass1"}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/auth/password/reset/", {"phone": "01711111111", "code": sent.data["dev_code"], "new_password": "newpass1"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(self.client.post("/api/auth/login/", {"identifier": "01711111111", "password": "oldpass1"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/auth/login/", {"identifier": "01711111111", "password": "newpass1"}, format="json").status_code, 200)
        reuse = self.client.post("/api/auth/password/reset/", {"phone": "01711111111", "code": sent.data["dev_code"], "new_password": "hacked12"}, format="json")
        self.assertEqual(reuse.status_code, 400)

    def test_reset_unknown_number_gives_no_hint_and_no_code(self):
        from .models import PhoneOTP
        r = self.send("01799999999", "reset")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("dev_code", r.data)
        self.assertEqual(PhoneOTP.objects.count(), 0)

    def test_admin_account_cannot_be_reset_by_sms(self):
        from .models import PhoneOTP
        User.objects.create_user(phone="01700000001", password="adminpass1", name="Boss", is_staff=True)
        r = self.send("01700000001", "reset")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("dev_code", r.data)
        self.assertEqual(PhoneOTP.objects.count(), 0)


class ImageUrlAndDiagnosticsTests(APITestCase):
    def test_public_domain_is_derived_from_endpoint_and_bucket(self):
        import os
        from importlib import reload
        from unittest import mock

        import config.settings as cs

        env = {"SUPABASE_S3_ENDPOINT": "https://abcd.supabase.co/storage/v1/s3", "SUPABASE_S3_BUCKET": "hullor_images"}
        with mock.patch.dict(os.environ, {**env, "SUPABASE_S3_PUBLIC_DOMAIN": "https://abcd.supabase.co/storage/v1/object/public/WRONG/"}):
            self.assertEqual(cs._supabase_public_domain("hullor_images"), "abcd.supabase.co/storage/v1/object/public/hullor_images")
        with mock.patch.dict(os.environ, {**env, "SUPABASE_S3_PUBLIC_DOMAIN": ""}):
            self.assertEqual(cs._supabase_public_domain("hullor_images"), "abcd.supabase.co/storage/v1/object/public/hullor_images")
        with mock.patch.dict(os.environ, {"SUPABASE_S3_ENDPOINT": "https://abcd.storage.supabase.co/storage/v1/s3", "SUPABASE_S3_BUCKET": "hullor_images", "SUPABASE_S3_PUBLIC_DOMAIN": ""}):
            self.assertEqual(cs._supabase_public_domain("hullor_images"), "abcd.supabase.co/storage/v1/object/public/hullor_images")
        with mock.patch.dict(os.environ, {**env, "SUPABASE_S3_PUBLIC_DOMAIN": "https://cdn.tryhullor.com"}):
            self.assertEqual(cs._supabase_public_domain("hullor_images"), "cdn.tryhullor.com")

    def test_system_check_and_sms_test_are_admin_only(self):
        self.assertEqual(self.client.get("/api/admin/system-check/").status_code, 401)
        admin = User.objects.create_user(phone="01700000009", password="adminpass1", name="A", is_staff=True)
        self.client.force_authenticate(admin)
        r = self.client.get("/api/admin/system-check/")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data["sms"]["configured"])
        self.assertTrue(r.data["storage"]["hints"])  # Supabase বন্ধ থাকলে হিন্ট দেয়
        t = self.client.post("/api/admin/sms-test/", {"phone": "01711111111"}, format="json")
        self.assertEqual(t.status_code, 200)
        self.assertFalse(t.data["ok"])
        self.assertEqual(t.data["code"], "not_configured")


class SubCategoryTests(APITestCase):
    """তিন স্তর: Category → Sub-category → Collection।"""

    def setUp(self):
        from .models import Category as Cat
        self.Cat = Cat
        self.admin = User.objects.create_user(phone="01700000009", password="adminpass1", name="A", is_staff=True)
        self.fashion = Cat.objects.create(name="ফ্যাশন", name_en="Fashion", slug="fashion")
        self.men = Cat.objects.create(name="পুরুষ", name_en="Men", slug="men", parent=self.fashion)
        self.women = Cat.objects.create(name="নারী", name_en="Women", slug="women", parent=self.fashion)
        self.shirts = Cat.objects.create(name="শার্ট", name_en="Shirts", slug="shirts", parent=self.men)       # কালেকশন
        self.pants = Cat.objects.create(name="প্যান্ট", name_en="Pants", slug="pants", parent=self.men)       # কালেকশন
        self.elec = Cat.objects.create(name="ইলেকট্রনিক্স", slug="electronics")
        def mk(name, cat, code):
            p = Product.objects.create(name=name, category=cat, price=500, code=code)
            ProductVariant.objects.create(product=p, size="M", color="", stock=5)
            return p
        self.p_shirt = mk("Casual Shirt", self.shirts, "S1")
        self.p_pant = mk("Chino Pant", self.pants, "P1")
        self.p_men = mk("Men Belt", self.men, "M1")        # সাব-ক্যাটাগরিতে সরাসরি পণ্য
        self.p_women = mk("Women Kurti", self.women, "W1")  # কালেকশন ছাড়া সাব-ক্যাটাগরি
        self.p_fashion = mk("Fashion Scarf", self.fashion, "F1")
        self.p_elec = mk("Headphones", self.elec, "E1")

    def test_levels_are_computed(self):
        for c in (self.fashion, self.men, self.shirts, self.elec):
            c.refresh_from_db()
        self.assertEqual([self.fashion.level, self.men.level, self.shirts.level, self.elec.level], [1, 2, 3, 1])

    def test_public_tree_three_levels_with_counts(self):
        data = self.client.get("/api/categories/").data
        self.assertEqual(sorted(c["slug"] for c in data), ["electronics", "fashion"])
        fashion = next(c for c in data if c["slug"] == "fashion")
        self.assertEqual(sorted(k["slug"] for k in fashion["children"]), ["men", "women"])
        men = next(k for k in fashion["children"] if k["slug"] == "men")
        self.assertEqual(sorted(k["slug"] for k in men["children"]), ["pants", "shirts"])
        women = next(k for k in fashion["children"] if k["slug"] == "women")
        self.assertEqual(women["children"], [])                         # সবার কালেকশন থাকতে হবে না
        self.assertEqual(men["children"][0]["children"], [])            # কালেকশনের নিচে কিছু নেই
        self.assertEqual(fashion["product_count"], 5)                   # নিজের ১ + পুরুষ(১+২) + নারী ১
        self.assertEqual(men["product_count"], 3)                       # নিজের ১ + শার্ট ১ + প্যান্ট ১
        shirts = next(k for k in men["children"] if k["slug"] == "shirts")
        self.assertEqual(shirts["product_count"], 1)
        en = self.client.get("/api/categories/?lang=en").data
        en_men = next(k for k in next(c for c in en if c["slug"] == "fashion")["children"] if k["slug"] == "men")
        self.assertEqual(sorted(k["name"] for k in en_men["children"]), ["Pants", "Shirts"])   # ?lang=en এ ইংরেজি নাম

    def test_inactive_nodes_hide_their_subtree(self):
        self.men.is_active = False; self.men.save()
        fashion = next(c for c in self.client.get("/api/categories/").data if c["slug"] == "fashion")
        self.assertEqual([k["slug"] for k in fashion["children"]], ["women"])
        self.pants.is_active = False; self.pants.save(); self.men.is_active = True; self.men.save()
        men = next(k for k in next(c for c in self.client.get("/api/categories/").data if c["slug"] == "fashion")["children"] if k["slug"] == "men")
        self.assertEqual([k["slug"] for k in men["children"]], ["shirts"])

    def test_filter_includes_all_levels_below(self):
        names = lambda r: sorted(p["name"] for p in r.data["results"])
        self.assertEqual(names(self.client.get("/api/products/?category=fashion")), ["Casual Shirt", "Chino Pant", "Fashion Scarf", "Men Belt", "Women Kurti"])
        self.assertEqual(names(self.client.get("/api/products/?category=men")), ["Casual Shirt", "Chino Pant", "Men Belt"])
        self.assertEqual(names(self.client.get("/api/products/?category=shirts")), ["Casual Shirt"])
        self.assertEqual(names(self.client.get("/api/products/?category=women")), ["Women Kurti"])
        self.assertEqual(names(self.client.get("/api/products/?category=electronics")), ["Headphones"])

    def test_search_by_any_ancestor_name(self):
        r = self.client.get("/api/products/?search=" + "ফ্যাশন")
        self.assertIn("Casual Shirt", [p["name"] for p in r.data["results"]])   # দুই স্তর ওপরের নামে

    def test_product_category_chain_for_breadcrumb(self):
        d = self.client.get(f"/api/products/{self.p_shirt.slug}/?lang=en").data["category"]
        self.assertEqual([d["name"], d["parent"]["name"], d["parent"]["parent"]["name"]], ["Shirts", "Men", "Fashion"])
        self.assertIsNone(d["parent"]["parent"]["parent"])
        direct = self.client.get(f"/api/products/{self.p_men.slug}/?lang=en").data["category"]
        self.assertEqual([direct["name"], direct["parent"]["name"], direct["parent"]["parent"]], ["Men", "Fashion", None])
        top = self.client.get(f"/api/products/{self.p_elec.slug}/").data["category"]
        self.assertIsNone(top["parent"])

    def test_admin_creates_each_level_with_its_page(self):
        self.client.force_authenticate(self.admin)
        post = lambda body: self.client.post("/api/admin/categories/", body, format="json")
        cat = post({"name": "Home", "target_level": 1}); self.assertEqual(cat.status_code, 201, cat.data); self.assertEqual(cat.data["level_name"], "Category")
        sub = post({"name": "Kitchen", "parent": cat.data["id"], "target_level": 2}); self.assertEqual(sub.status_code, 201, sub.data); self.assertEqual(sub.data["level"], 2)
        col = post({"name": "Cookware", "parent": sub.data["id"], "target_level": 3}); self.assertEqual(col.status_code, 201, col.data)
        self.assertEqual(col.data["parent_path"], "Home › Kitchen"); self.assertEqual(col.data["full_path"], "Home › Kitchen › Cookware")
        # ভুল স্তরের parent
        self.assertEqual(post({"name": "x", "parent": cat.data["id"], "target_level": 3}).status_code, 400)   # কালেকশনের parent সাব-ক্যাটাগরি হতে হবে
        self.assertEqual(post({"name": "x", "target_level": 2}).status_code, 400)                              # সাব-ক্যাটাগরির parent লাগবে
        self.assertEqual(post({"name": "x", "parent": sub.data["id"], "target_level": 2}).status_code, 400)   # সাব-ক্যাটাগরির parent ক্যাটাগরি হতে হবে
        self.assertEqual(post({"name": "x", "parent": cat.data["id"], "target_level": 1}).status_code, 400)   # ক্যাটাগরির parent থাকে না
        # কালেকশনের নিচে আর নয়
        self.assertEqual(post({"name": "x", "parent": col.data["id"]}).status_code, 400)

    def test_admin_level_filter_and_counts(self):
        self.client.force_authenticate(self.admin)
        lv = lambda n: sorted(c["slug"] for c in self.client.get(f"/api/admin/categories/?level={n}").data)
        self.assertEqual(lv(1), ["electronics", "fashion"]); self.assertEqual(lv(2), ["men", "women"]); self.assertEqual(lv(3), ["pants", "shirts"])
        men = next(c for c in self.client.get("/api/admin/categories/?level=2").data if c["slug"] == "men")
        self.assertEqual((men["children_count"], men["product_count"], men["parent_path"]), (2, 1, "ফ্যাশন"))

    def test_moving_rules_and_levels_follow(self):
        self.client.force_authenticate(self.admin)
        patch = lambda pk, body: self.client.patch(f"/api/admin/categories/{pk}/", body, format="json")
        # নিজের বা নিজের নিচের ভেতরে নয়
        self.assertEqual(patch(self.fashion.pk, {"parent": self.fashion.pk}).status_code, 400)
        self.assertEqual(patch(self.fashion.pk, {"parent": self.shirts.pk}).status_code, 400)
        # যে ক্যাটাগরির নিচে সাব+কালেকশন আছে সেটা অন্যের নিচে সরানো যাবে না (৪ স্তর হয়ে যাবে)
        self.assertEqual(patch(self.fashion.pk, {"parent": self.elec.pk}).status_code, 400)
        # সাব-ক্যাটাগরি (কালেকশনসহ) আরেক ক্যাটাগরির নিচে সরানো যায়; তখন level ঠিক থাকে
        ok = patch(self.men.pk, {"parent": self.elec.pk}); self.assertEqual(ok.status_code, 200, ok.data)
        self.shirts.refresh_from_db(); self.assertEqual(self.shirts.level, 3)
        self.assertEqual(self.client.get(f"/api/admin/categories/?level=3").data[0]["parent_path"].startswith("ইলেকট্রনিক্স"), True)
        # সাব-ক্যাটাগরিকে ক্যাটাগরি বানানো (parent সরানো) → কালেকশন হয়ে যায় সাব-ক্যাটাগরি
        up = patch(self.men.pk, {"parent": None}); self.assertEqual(up.status_code, 200)
        self.men.refresh_from_db(); self.shirts.refresh_from_db()
        self.assertEqual((self.men.level, self.shirts.level), (1, 2))

    def test_delete_is_blocked_while_it_has_children(self):
        self.client.force_authenticate(self.admin)
        blocked = self.client.delete(f"/api/admin/categories/{self.men.pk}/")
        self.assertEqual(blocked.status_code, 400)
        self.assertTrue(self.Cat.objects.filter(pk=self.men.pk).exists())
        self.assertEqual(self.client.delete(f"/api/admin/categories/{self.shirts.pk}/").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/admin/categories/{self.pants.pk}/").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/admin/categories/{self.men.pk}/").status_code, 204)

    def test_django_admin_style_delete_keeps_levels_consistent(self):
        self.men.delete()   # সরাসরি মুছলে সন্তানরা টপ-লেভেল হয়ে যায়, level ঠিক থাকে
        self.shirts.refresh_from_db()
        self.assertEqual((self.shirts.parent_id, self.shirts.level), (None, 1))

    def test_admin_product_category_name_is_full_path(self):
        self.client.force_authenticate(self.admin)
        rows = self.client.get("/api/admin/products/").data
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertIn("ফ্যাশন › পুরুষ › শার্ট", [r["category_name"] for r in rows])
        # অ্যাডমিন প্রোডাক্ট ফিল্টার: ক্যাটাগরি দিলে নিচের সব স্তর
        ids = lambda cat: sorted(p["name"] for p in (lambda d: d["results"] if isinstance(d, dict) else d)(self.client.get(f"/api/admin/products/?category={cat.pk}").data))
        self.assertEqual(ids(self.men), ["Casual Shirt", "Chino Pant", "Men Belt"])


class HealthCheckTests(APITestCase):
    """UptimeRobot / Render: GET ও HEAD দুটোতেই 200, রিডাইরেক্ট ছাড়া, লগইন ছাড়া।"""

    PATHS = ["/api/health/", "/api/health", "/healthz", "/"]

    def test_get_and_head_return_200_without_redirect(self):
        for path in self.PATHS:
            g = self.client.get(path)
            self.assertEqual(g.status_code, 200, path)
            self.assertEqual(g.json()["status"], "ok", path)
            h = self.client.head(path)
            self.assertEqual(h.status_code, 200, f"HEAD {path}")

    def test_not_cached_and_no_auth_or_throttle(self):
        r = self.client.get("/api/health/", HTTP_AUTHORIZATION="Bearer invalid.token.value")
        self.assertEqual(r.status_code, 200)  # ভুল টোকেন থাকলেও ঠিক থাকে
        self.assertEqual(r["Cache-Control"], "no-store")
        for _ in range(120):  # ঘন ঘন পিং করলেও 429 নয়
            self.assertEqual(self.client.get("/api/health/").status_code, 200)

    def test_deep_check_reports_database(self):
        r = self.client.get("/api/health/?deep=1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["db"], "ok")

    def test_deep_check_returns_503_when_database_is_down(self):
        from unittest import mock
        with mock.patch("store.views.connection.cursor", side_effect=Exception("db down")):
            r = self.client.get("/api/health/?deep=1")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["status"], "error")
            # সাধারণ হেলথ চেক (Render) DB ছাড়াই 200 দেয়
            self.assertEqual(self.client.get("/api/health/").status_code, 200)
            self.assertEqual(self.client.head("/api/health/?deep=1").status_code, 503)


class SystemCheckStorageDetectionTests(APITestCase):
    def test_s3_storage_is_detected_even_behind_lazy_default_storage(self):
        """আগে lazy wrapper এর নাম (DefaultStorage) দেখে ভুল করে 'Supabase OFF' বলত।"""
        from unittest import mock

        class S3Storage:  # django-storages এর S3Storage এর মতো নামের ডামি
            custom_domain = "abcd.supabase.co/storage/v1/object/public/hullor_images"

        admin = User.objects.create_user(phone="01700000009", password="adminpass1", name="A", is_staff=True)
        self.client.force_authenticate(admin)
        with mock.patch("django.core.files.storage.storages", {"default": S3Storage()}):
            r = self.client.get("/api/admin/system-check/")
        st = r.data["storage"]
        self.assertTrue(st["supabase"])
        self.assertEqual(st["public_base"], "abcd.supabase.co/storage/v1/object/public/hullor_images")
        self.assertFalse([h for h in st["hints"] if "চালু নেই" in h])


class HeroBannerTests(APITestCase):
    """হোমপেজ: বামে আয়তাকার স্লাইডার (একাধিক), ডানে একক বর্গ ব্যানার; টাইটেল/সাবটাইটেল নেই; বাটন ঐচ্ছিক।"""

    def setUp(self):
        from .models import Banner
        self.Banner = Banner
        self.admin = User.objects.create_user(phone="01700000009", password="adminpass1", name="A", is_staff=True)

    def test_banner_needs_no_title_and_button_is_optional(self):
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/admin/banners/", {"image_url": "https://x.test/a.png"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["placement"], "slider")
        self.assertEqual(r.data["button_text"], "")   # বাটন লেখা খালি = কিছুই দেখাবে না
        self.assertEqual(r.data["link"], "")

    def test_public_api_exposes_placement_button_and_link_only(self):
        self.Banner.objects.create(placement="slider", image_url="https://x.test/1.png", position=1, button_text="কিনুন", button_text_en="Shop now", link="/shop")
        self.Banner.objects.create(placement="square", image_url="https://x.test/2.png", position=2)
        self.Banner.objects.create(placement="slider", image_url="https://x.test/3.png", position=3, is_active=False)
        data = self.client.get("/api/banners/").data
        self.assertEqual([b["placement"] for b in data], ["slider", "square"])  # নিষ্ক্রিয়টা নেই, position অনুযায়ী
        self.assertEqual(set(data[0].keys()), {"id", "placement", "button_text", "link", "image"})  # title/subtitle নেই
        self.assertEqual(data[1]["button_text"], "")
        en = self.client.get("/api/banners/?lang=en").data
        self.assertEqual(en[0]["button_text"], "Shop now")

    def test_placement_is_validated_and_editable(self):
        self.client.force_authenticate(self.admin)
        bad = self.client.post("/api/admin/banners/", {"placement": "huge"}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/admin/banners/", {"placement": "square", "image_url": "https://x.test/s.png"}, format="json")
        self.assertEqual(ok.status_code, 201)
        chg = self.client.patch(f"/api/admin/banners/{ok.data['id']}/", {"placement": "slider"}, format="json")
        self.assertEqual(chg.data["placement"], "slider")

    def test_footer_text_is_configurable_in_both_languages(self):
        self.client.force_authenticate(self.admin)
        r = self.client.patch("/api/admin/settings/", {"footer_text": "ফুটারের লেখা", "footer_text_en": "Footer text EN"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.client.credentials()
        self.assertEqual(self.client.get("/api/settings/").data["footer_text"], "ফুটারের লেখা")
        self.assertEqual(self.client.get("/api/settings/?lang=en").data["footer_text"], "Footer text EN")
        SiteSetting.objects.update(footer_text_en="")
        self.assertEqual(self.client.get("/api/settings/?lang=en").data["footer_text"], "ফুটারের লেখা")  # English খালি = বাংলাটাই


@override_settings(META_CAPI_ASYNC=False)
class LandingPageTests(APITestCase):
    """Meta বিজ্ঞাপনের জন্য একটা-পণ্যের ল্যান্ডিং পেজ: কার্ট ছাড়া সরাসরি অর্ডার + Pixel/CAPI।"""

    def setUp(self):
        import hashlib
        from .models import LandingPage
        self.sha = lambda v: hashlib.sha256(v.encode()).hexdigest()
        self.LandingPage = LandingPage
        st = SiteSetting.load(); st.delivery_charge_dhaka = 60; st.delivery_charge_outside = 120; st.free_delivery_above = None; st.require_otp = True; st.save()
        self.cat = Category.objects.create(name="C", slug="c")
        self.product = Product.objects.create(name="পণ্য", name_en="Gadget", category=self.cat, price=1000, old_price=1300, code="G1")
        self.v1 = ProductVariant.objects.create(product=self.product, size="M", color="Red", stock=5)
        self.v2 = ProductVariant.objects.create(product=self.product, size="L", color="Red", stock=0)
        self.lp = LandingPage.objects.create(
            title="Gadget offer", slug="gadget", product=self.product, lang="en", headline="Get the Gadget", offer_price=900, old_price=1200,
            bundles=[{"qty": 2, "label": "2 pcs combo", "total": 1700}], max_quantity=4, capi_token="SECRET-TOKEN", pixel_id="123456789", test_event_code="TEST123")
        self.admin = User.objects.create_user(phone="01700000009", password="adminpass1", name="A", is_staff=True)

    def body(self, **kw):
        d = {"name": "Rakib Hasan", "phone": "01712345678", "district": "Dhaka", "address": "House 5, Road 3, Dhanmondi", "variant_id": self.v1.pk, "quantity": 1}
        d.update(kw); return d

    def order(self, **kw):
        return self.client.post("/api/landing/gadget/order/", self.body(**kw), format="json")

    def test_public_payload_and_no_secret_leak(self):
        r = self.client.get("/api/landing/gadget/")
        self.assertEqual(r.status_code, 200)
        d = r.data
        self.assertEqual((d["lang"], d["headline"], d["product"]["name"]), ("en", "Get the Gadget", "Gadget"))
        self.assertEqual(d["offer"], {"price": 900, "old_price": 1200, "discount_percent": 25})
        self.assertEqual(d["bundles"], [{"qty": 2, "label": "2 pcs combo", "total": 1700}])
        self.assertEqual(d["tracking"]["pixel_id"], "123456789"); self.assertTrue(d["tracking"]["capi"])
        self.assertNotIn("SECRET-TOKEN", str(d)); self.assertNotIn("capi_token", d["tracking"])
        self.assertEqual([v["available"] for v in d["product"]["variants"]], [True, False])
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_missing_or_inactive_page_is_404_and_global_pixel_fallback(self):
        self.assertEqual(self.client.get("/api/landing/nope/").status_code, 404)
        self.lp.is_active = False; self.lp.save()
        self.assertEqual(self.client.get("/api/landing/gadget/").status_code, 404)
        self.assertEqual(self.order().status_code, 404)
        self.lp.is_active = True; self.lp.pixel_id = ""; self.lp.save()
        st = SiteSetting.load(); st.meta_pixel_id = "999"; st.save()
        self.assertEqual(self.client.get("/api/landing/gadget/").data["tracking"]["pixel_id"], "999")

    def test_guest_order_without_login_or_otp_and_pricing(self):
        r = self.order(note="call me", utm={"utm_source": "facebook", "utm_campaign": "dec", "junk": "x"}, fbp="fb.1.1.2", fbc="fb.1.1.abc", event_id="evt-1")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["subtotal"], r.data["delivery_charge"], r.data["total"]), (900, 60, 960))
        o = Order.objects.get(number=r.data["number"])
        self.assertEqual((o.source, o.landing_page_id, o.user_id), ("landing", self.lp.pk, None))
        self.assertEqual(o.utm, {"utm_source": "facebook", "utm_campaign": "dec"})
        self.assertEqual((o.fbp, o.fbc, o.event_id), ("fb.1.1.2", "fb.1.1.abc", "evt-1"))
        self.assertEqual(o.customer_name_en, "Rakib Hasan"); self.assertEqual(o.items.first().price, 900)
        self.v1.refresh_from_db(); self.assertEqual(self.v1.stock, 4)

    def test_bundle_discount_and_outside_delivery_and_override(self):
        r = self.order(quantity=2, district="Chattogram")
        self.assertEqual((r.data["subtotal"], r.data["discount"], r.data["delivery_charge"], r.data["total"]), (1800, 100, 120, 1820))
        self.lp.delivery_override = 0; self.lp.save()
        r2 = self.order(quantity=3, phone="01800000000")
        self.assertEqual((r2.data["subtotal"], r2.data["discount"], r2.data["delivery_charge"], r2.data["total"]), (2700, 0, 0, 2700))

    def test_validation_rules(self):
        self.assertEqual(self.order(variant_id=self.v2.pk).data["code"], "out_of_stock")
        self.assertEqual(self.order(quantity=5).status_code, 400)
        self.assertEqual(self.order(quantity=6).status_code, 400)
        self.assertEqual(self.order(phone="12345").status_code, 400)
        self.assertEqual(self.order(address="x").status_code, 400)
        other = Product.objects.create(name="Other", category=self.cat, price=10, code="O1"); ov = ProductVariant.objects.create(product=other, size="M", color="", stock=9)
        self.assertEqual(self.order(variant_id=ov.pk).data["code"], "variant")
        self.assertEqual(Order.objects.count(), 0)

    def test_honeypot_creates_no_order(self):
        r = self.order(website="http://spam.test")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Order.objects.count(), 0)

    def test_double_tap_returns_same_order_without_second_stock_cut(self):
        a = self.order(); b = self.order()
        self.assertEqual(a.data["number"], b.data["number"]); self.assertTrue(b.data["duplicate"])
        self.assertEqual(Order.objects.count(), 1)
        self.v1.refresh_from_db(); self.assertEqual(self.v1.stock, 4)
        self.assertEqual(self.order(phone="01999999999").data["duplicate"], False)

    def test_purchase_is_sent_server_side_with_same_event_id_and_hashed_data(self):
        from unittest import mock
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post:
            r = self.order(event_id="purchase-evt-9", fbp="fb.1.1.2", fbc="fb.1.1.abc", source_url="https://t.test/lp/gadget")
        self.assertEqual(r.status_code, 201)
        url, body = post.call_args[0]
        self.assertIn("graph.facebook.com/v25.0/123456789/events", url); self.assertIn("access_token=SECRET-TOKEN", url)
        ev = body["data"][0]
        self.assertEqual((ev["event_name"], ev["event_id"], ev["action_source"], ev["event_source_url"]), ("Purchase", "purchase-evt-9", "website", "https://t.test/lp/gadget"))
        self.assertEqual(ev["custom_data"]["value"], 960); self.assertEqual(ev["custom_data"]["currency"], "BDT")
        self.assertEqual(ev["custom_data"]["content_ids"], ["G1"]); self.assertEqual(ev["custom_data"]["order_id"], r.data["number"])
        ud = ev["user_data"]
        self.assertEqual(ud["ph"], self.sha("8801712345678"))
        self.assertEqual((ud["fn"], ud["ln"]), (self.sha("rakib"), self.sha("hasan")))
        self.assertEqual((ud["ct"], ud["country"]), (self.sha("dhaka"), self.sha("bd")))
        self.assertEqual((ud["fbp"], ud["fbc"]), ("fb.1.1.2", "fb.1.1.abc"))
        self.assertNotIn("01712345678", str(body))
        self.assertEqual(body["test_event_code"], "TEST123")

    def test_default_mode_sends_purchase_at_order_and_never_again_on_confirm(self):
        from unittest import mock
        from .services import set_order_status
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post:
            r = self.order(event_id="evt-off")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args[0][1]["data"][0]["event_name"], "Purchase")
        o = Order.objects.get(number=r.data["number"]); self.assertTrue(o.meta_purchase_sent)
        for on in (False, True):   # বন্ধ বা পরে চালু — কনফার্মে আর Purchase যায় না
            self.lp.purchase_on_confirm = on; self.lp.save()
            with mock.patch("store.meta._post", return_value=(200, "{}")) as post2, self.captureOnCommitCallbacks(execute=True):
                o = set_order_status(o, "confirmed")
            self.assertEqual(post2.call_count, 0)
            o = set_order_status(o, "pending")

    def test_confirm_mode_sends_lead_then_purchase_once(self):
        from unittest import mock
        self.lp.purchase_on_confirm = True; self.lp.save()
        from django.test import TestCase
        from .services import set_order_status
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post:
            r = self.order(event_id="purchase-evt-9", fbp="fb.1.1.2", fbc="fb.1.1.abc", source_url="https://t.test/lp/gadget")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(post.call_count, 1)
        lead = post.call_args[0][1]["data"][0]
        self.assertEqual((lead["event_name"], lead["event_id"], lead["event_source_url"]), ("Lead", "purchase-evt-9", "https://t.test/lp/gadget"))
        self.assertNotIn("value", lead["custom_data"])
        order = Order.objects.get(number=r.data["number"])
        self.assertEqual((order.source_url, order.meta_purchase_sent), ("https://t.test/lp/gadget", False))
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post, self.captureOnCommitCallbacks(execute=True):
            set_order_status(order, "confirmed")
        self.assertEqual(post.call_count, 1)
        url, body = post.call_args[0]
        self.assertIn("graph.facebook.com/v25.0/123456789/events", url); self.assertIn("access_token=SECRET-TOKEN", url)
        ev = body["data"][0]
        self.assertEqual((ev["event_name"], ev["event_id"], ev["action_source"], ev["event_source_url"]), ("Purchase", "purchase-evt-9", "website", "https://t.test/lp/gadget"))
        self.assertEqual(ev["custom_data"]["value"], 960); self.assertEqual(ev["custom_data"]["currency"], "BDT")
        self.assertEqual(ev["custom_data"]["content_ids"], ["G1"]); self.assertEqual(ev["custom_data"]["order_id"], r.data["number"])
        ud = ev["user_data"]
        self.assertEqual(ud["ph"], self.sha("8801712345678"))
        self.assertEqual((ud["fn"], ud["ln"]), (self.sha("rakib"), self.sha("hasan")))
        self.assertEqual((ud["ct"], ud["country"]), (self.sha("dhaka"), self.sha("bd")))
        self.assertEqual((ud["fbp"], ud["fbc"]), ("fb.1.1.2", "fb.1.1.abc"))
        self.assertNotIn("01712345678", str(body))
        self.assertEqual(body["test_event_code"], "TEST123")

    def test_confirm_mode_purchase_only_once_and_not_for_pending_cancelled_or_old_orders(self):
        from unittest import mock
        self.lp.purchase_on_confirm = True; self.lp.save()
        from .services import set_order_status
        r = self.order(phone="01811111111")
        o = Order.objects.get(number=r.data["number"])
        sent = []

        def move(order, status):
            with mock.patch("store.meta._post", return_value=(200, "{}")) as post, self.captureOnCommitCallbacks(execute=True):
                order = set_order_status(order, status)
            sent.append(post.call_count)
            return order

        o = move(o, "cancelled"); o = move(o, "pending")          # বাতিল/পেন্ডিং → কিছু যায় না
        o = move(o, "confirmed")                                  # প্রথম কনফার্ম → ১টা
        o = move(o, "cancelled"); o = move(o, "confirmed")        # আবার কনফার্ম → ডুপ্লিকেট না
        o = move(o, "shipped"); o = move(o, "delivered")
        self.assertEqual(sent, [0, 0, 1, 0, 0, 0, 0])
        old = Order.objects.get(number=self.order(phone="01822222222").data["number"])
        Order.objects.filter(pk=old.pk).update(meta_purchase_sent=True)   # মাইগ্রেশনে আগের অর্ডার = True
        move(old, "confirmed")
        plain = Order.objects.create(customer_name="A B", phone="01833333333", district="Dhaka", address="x" * 10)   # ল্যান্ডিং না
        move(plain, "confirmed")
        self.assertEqual(sent[-2:], [0, 0])

    def test_no_capi_call_without_token_or_when_purchase_disabled_or_duplicate(self):
        from unittest import mock
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post:
            self.lp.ev_purchase = False; self.lp.save(); self.order()
            self.lp.ev_purchase = True; self.lp.capi_token = ""; self.lp.save(); self.order(phone="01800000001")
            self.assertEqual(post.call_count, 0)
            self.lp.capi_token = "T"; self.lp.save(); self.order(phone="01800000002"); self.assertEqual(post.call_count, 1)
            self.order(phone="01800000002")
            self.assertEqual(post.call_count, 1)

    def test_browser_event_relay(self):
        from unittest import mock
        with mock.patch("store.meta._post", return_value=(200, "{}")) as post:
            ok = self.client.post("/api/landing/gadget/event/", {"event_name": "ViewContent", "event_id": "e1", "fbp": "fb.1.1.2", "url": "https://t.test/lp/gadget",
                                  "custom_data": {"value": 900, "content_ids": ["G1"], "hack": "x"}}, format="json", HTTP_USER_AGENT="UA-Test", REMOTE_ADDR="203.0.113.7")
            self.assertEqual(ok.status_code, 204)
            ev = post.call_args[0][1]["data"][0]
            self.assertEqual((ev["event_name"], ev["event_id"]), ("ViewContent", "e1"))
            self.assertEqual(ev["custom_data"], {"value": 900, "content_ids": ["G1"], "currency": "BDT"})
            self.assertEqual((ev["user_data"]["client_user_agent"], ev["user_data"]["client_ip_address"]), ("UA-Test", "203.0.113.7"))
            self.assertEqual(self.client.post("/api/landing/gadget/event/", {"event_name": "Purchase", "event_id": "x"}, format="json").status_code, 400)
            self.assertEqual(self.client.post("/api/landing/gadget/event/", {"event_name": "ViewContent"}, format="json").status_code, 400)
            n = post.call_count
            self.lp.ev_view_content = False; self.lp.save()
            self.assertEqual(self.client.post("/api/landing/gadget/event/", {"event_name": "ViewContent", "event_id": "e2"}, format="json").status_code, 204)
            self.assertEqual(post.call_count, n)

    def test_admin_crud_sanitizing_and_token_masking(self):
        self.assertEqual(self.client.get("/api/admin/landing-pages/").status_code, 401)
        self.client.force_authenticate(self.admin)
        r = self.client.post("/api/admin/landing-pages/", {
            "title": "New offer", "product": self.product.pk, "lang": "bn", "capi_token": "ABC123", "pixel_id": "555",
            "benefits": [{"title": "Fast", "text": "Quick delivery", "evil": "x"}, {"title": "", "text": ""}],
            "faqs": [{"q": "Q1", "a": "A1"}], "reviews": [{"name": "Rina", "rating": 9, "text": "Great"}],
            "bundles": [{"qty": "3", "label": "3 pcs", "total": "2500"}, {"qty": 2, "total": 0}], "accent_color": "#aabbcc"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertNotIn("capi_token", r.data); self.assertTrue(r.data["capi_token_set"])
        self.assertEqual(r.data["benefits"], [{"title": "Fast", "text": "Quick delivery"}])
        self.assertEqual(r.data["reviews"][0]["rating"], 5); self.assertEqual(r.data["bundles"], [{"qty": 3, "label": "3 pcs", "total": 2500}])
        self.assertTrue(r.data["slug"]); self.assertEqual(r.data["public_path"], f"/lp/{r.data['slug']}")
        pk = r.data["id"]
        self.client.patch(f"/api/admin/landing-pages/{pk}/", {"headline": "H"}, format="json")
        self.assertEqual(self.LandingPage.objects.get(pk=pk).capi_token, "ABC123")
        self.client.patch(f"/api/admin/landing-pages/{pk}/", {"capi_token": ""}, format="json")
        self.assertEqual(self.LandingPage.objects.get(pk=pk).capi_token, "")
        self.assertEqual(self.client.post("/api/admin/landing-pages/", {"title": "x", "product": self.product.pk, "slug": "gadget"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/admin/landing-pages/", {"title": "x", "product": self.product.pk, "accent_color": "red"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/admin/landing-pages/", {"title": "x", "product": self.product.pk, "pixel_id": "abc"}, format="json").status_code, 400)

    def test_landing_page_needs_a_product_with_options(self):
        self.client.force_authenticate(self.admin)
        bare = Product.objects.create(name="No options", category=self.cat, price=100, code="NO1")
        r = self.client.post("/api/admin/landing-pages/", {"title": "x", "product": bare.pk}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("product", r.data["errors"])
        ProductVariant.objects.create(product=bare, size="Free", color="", stock=3)
        self.assertEqual(self.client.post("/api/admin/landing-pages/", {"title": "x", "product": bare.pk}, format="json").status_code, 201)

    def test_admin_images_duplicate_stats_and_order_filters(self):
        import io
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        self.client.force_authenticate(self.admin)
        buf = io.BytesIO(); Image.new("RGB", (20, 20), "red").save(buf, "PNG")
        up = self.client.post(f"/api/admin/landing-pages/{self.lp.pk}/images/", {"kind": "review", "image": SimpleUploadedFile("r.png", buf.getvalue(), content_type="image/png")}, format="multipart")
        self.assertEqual(up.status_code, 201, up.data); self.assertEqual(up.data[0]["kind"], "review")
        pub = self.client.get("/api/landing/gadget/").data
        self.assertEqual(len(pub["review_images"]), 1)
        bad = self.client.post(f"/api/admin/landing-pages/{self.lp.pk}/images/", {"image": SimpleUploadedFile("x.png", b"notimage", content_type="image/png")}, format="multipart")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.delete(f"/api/admin/landing-pages/{self.lp.pk}/images/{up.data[0]['id']}/").status_code, 204)
        self.client.credentials(); a = self.order(); self.order(phone="01800000003"); self.client.force_authenticate(self.admin)
        cancelled = Order.objects.get(number=a.data["number"]); cancelled.status = Order.CANCELLED; cancelled.save()
        row = next(x for x in self.client.get("/api/admin/landing-pages/").data if x["id"] == self.lp.pk)
        self.assertEqual((row["orders_count"], row["revenue"]), (1, 960))
        rowsof = lambda url: (lambda d: d["results"] if isinstance(d, dict) else d)(self.client.get(url).data)
        rows = rowsof("/api/admin/orders/?source=landing")
        self.assertEqual(len(rows), 2); self.assertEqual({r["landing_slug"] for r in rows}, {"gadget"})
        self.assertEqual(len(rowsof(f"/api/admin/orders/?landing={self.lp.pk}")), 2)
        self.assertEqual(len(rowsof("/api/admin/orders/?source=web")), 0)
        detail = self.client.get(f"/api/admin/orders/{cancelled.pk}/").data
        self.assertEqual((detail["source"], detail["landing_title"]), ("landing", "Gadget offer"))
        dup = self.client.post(f"/api/admin/landing-pages/{self.lp.pk}/duplicate/")
        self.assertEqual(dup.status_code, 201); self.assertFalse(dup.data["is_active"]); self.assertEqual(dup.data["title"], "Gadget offer (copy)")
        self.assertNotEqual(dup.data["slug"], "gadget")

    def test_global_meta_settings_are_masked(self):
        self.client.force_authenticate(self.admin)
        r = self.client.patch("/api/admin/settings/", {"meta_pixel_id": "777", "meta_capi_token": "GLOBAL-TOKEN", "meta_test_event_code": "TEST9"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["meta_pixel_id"], r.data["meta_capi_token_set"], r.data["meta_graph_version"]), ("777", True, "v25.0"))
        self.assertNotIn("GLOBAL-TOKEN", str(self.client.get("/api/admin/settings/").data))
        self.client.credentials()
        self.assertNotIn("meta_capi_token", str(self.client.get("/api/settings/").data))
