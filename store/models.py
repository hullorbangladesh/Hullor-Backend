import random
import string
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify


def _unique_slug(model, base, instance_pk=None, fallback="item"):
    base = slugify(base or "", allow_unicode=True)[:90] or f"{fallback}-{uuid.uuid4().hex[:6]}"
    slug, n = base, 2
    qs = model.objects.all()
    if instance_pk:
        qs = qs.exclude(pk=instance_pk)
    while qs.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


class SiteSetting(models.Model):
    """একটাই row (pk=1). Admin panel থেকে এডিট হয়।"""

    store_name = models.CharField(max_length=80, default="HULLOR")
    tagline = models.CharField(max_length=160, default="Stay true to your style.")
    phone = models.CharField(max_length=20, default="01863709122")
    whatsapp = models.CharField(max_length=20, default="8801863709122", help_text="88 সহ, শুরুতে + ছাড়া")
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=255, blank=True)
    announcement = models.CharField(max_length=200, blank=True, default="সারা বাংলাদেশে ক্যাশ অন ডেলিভারি", help_text="বাংলা")
    # --- English সংস্করণ (খালি থাকলে English সাইটেও বাংলা লেখাটাই দেখাবে) ---
    tagline_en = models.CharField(max_length=160, blank=True, default="Stay true to your style.")
    announcement_en = models.CharField(max_length=200, blank=True, default="Cash on delivery across Bangladesh")
    address_en = models.CharField(max_length=255, blank=True)
    # --- About us ---
    about_image = models.ImageField(upload_to="site/", blank=True)
    about_image_url = models.CharField(max_length=500, blank=True)
    about_title = models.CharField(max_length=160, blank=True)
    about_title_en = models.CharField(max_length=160, blank=True)
    about_text = models.TextField(blank=True, help_text="প্যারাগ্রাফ আলাদা করতে ফাঁকা লাইন দিন")
    about_text_en = models.TextField(blank=True)
    # Meta (Facebook) Pixel / Conversions API — ল্যান্ডিং পেজের ডিফল্ট; প্রতিটি পেজে আলাদা দেওয়া যায়
    meta_pixel_id = models.CharField(max_length=32, blank=True)
    meta_capi_token = models.CharField(max_length=500, blank=True)
    meta_test_event_code = models.CharField(max_length=40, blank=True)
    meta_graph_version = models.CharField(max_length=10, blank=True, default="v25.0")
    # ফুটারে লোগোর নিচের লেখা (খালি থাকলে ডিফল্ট লেখা দেখায়)
    footer_text = models.TextField(blank=True, default="বাংলাদেশের অনলাইন শপ — ইলেকট্রনিক্স, ঘর-গৃহস্থালি, ফ্যাশন, বিউটিসহ সব ধরনের পণ্য এক জায়গায়, সারা দেশে হোম ডেলিভারি।")
    footer_text_en = models.TextField(blank=True, default="Stay true to your style. A Bangladeshi online shop — electronics, home, fashion, beauty and more, all in one place with home delivery nationwide.")
    # --- Checkout ---
    require_otp = models.BooleanField(default=False, help_text="লগইন ছাড়া অর্ডারে মোবাইল নম্বর OTP দিয়ে যাচাই (ডিফল্ট বন্ধ)")
    facebook_url = models.URLField(blank=True)
    instagram_url = models.URLField(blank=True)
    delivery_charge_dhaka = models.PositiveIntegerField(default=0)
    delivery_charge_outside = models.PositiveIntegerField(default=0)
    free_delivery_above = models.PositiveIntegerField(null=True, blank=True, help_text="এই টাকার উপরে অর্ডারে ডেলিভারি ফ্রি (খালি = কখনো না)")

    class Meta:
        verbose_name = "site setting"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return "Site settings"


class Category(models.Model):
    name = models.CharField(max_length=80)
    name_en = models.CharField(max_length=80, blank=True)
    # তিন স্তর: ক্যাটাগরি (level 1) → সাব-ক্যাটাগরি (level 2) → কালেকশন (level 3)।
    # parent না থাকলে ক্যাটাগরি; parent একটা ক্যাটাগরি হলে সাব-ক্যাটাগরি; parent একটা সাব-ক্যাটাগরি হলে কালেকশন।
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    level = models.PositiveSmallIntegerField(default=1, editable=False, db_index=True)
    slug = models.SlugField(max_length=100, unique=True, allow_unicode=True, blank=True)
    image = models.ImageField(upload_to="categories/", blank=True)
    image_url = models.CharField(max_length=500, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "name"]
        verbose_name_plural = "categories"

    MAX_LEVEL = 3
    LEVEL_NAMES = {1: "Category", 2: "Sub-category", 3: "Collection"}

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(Category, self.name, self.pk, "cat")
        old_level = self.level
        self.level = self.parent.level + 1 if self.parent_id else 1
        super().save(*args, **kwargs)
        if self.level != old_level:       # parent বদলালে নিচের সবার level ঠিক করা
            for child in self.children.all():
                child.save()

    def ancestors(self):
        """উপরের দিকের পূর্বপুরুষ, ওপর থেকে নিচে (নিজে বাদে)।"""
        out, node = [], self.parent
        while node is not None:
            out.insert(0, node)
            node = node.parent
        return out

    def full_path(self, sep=" › "):
        return sep.join([c.name for c in self.ancestors()] + [self.name])

    def subtree_height(self):
        """নিচে আর কত স্তর আছে (সন্তান না থাকলে 0)।"""
        kids = list(self.children.all())
        return 0 if not kids else 1 + max(k.subtree_height() for k in kids)

    @classmethod
    def subtree_ids(cls, root_ids):
        """দেওয়া ক্যাটাগরি(গুলো) + তাদের সব নিচের স্তরের id।"""
        ids = set(root_ids)
        frontier = set(root_ids)
        while frontier:
            frontier = set(cls.objects.filter(parent_id__in=frontier).values_list("id", flat=True)) - ids
            ids |= frontier
        return ids

    def __str__(self):
        return self.name


class Product(models.Model):
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="products")
    name = models.CharField(max_length=200)
    name_en = models.CharField(max_length=200, blank=True)
    code = models.CharField(max_length=40, unique=True, blank=True, help_text="কাস্টমার-ফেসিং প্রোডাক্ট কোড (যেমন FMSH001)")
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    description_en = models.TextField(blank=True)
    fabric = models.CharField(max_length=160, blank=True)
    fit = models.CharField(max_length=160, blank=True)
    care = models.CharField(max_length=255, blank=True)
    price = models.PositiveIntegerField()
    old_price = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        if not self.code:
            while True:
                candidate = "HL" + "".join(random.choices(string.digits, k=5))
                if not Product.objects.filter(code=candidate).exists():
                    self.code = candidate
                    break
        if not self.slug:
            self.slug = _unique_slug(Product, self.code, self.pk, "p")
        super().save(*args, **kwargs)

    @property
    def discount_percent(self):
        if self.old_price and self.old_price > self.price:
            return round((self.old_price - self.price) * 100 / self.old_price)
        return 0

    def __str__(self):
        return f"{self.code} - {self.name}"


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/", blank=True)
    url = models.CharField(max_length=500, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]


class ProductVariant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.CharField(max_length=30, default="Free")
    color = models.CharField(max_length=40, blank=True)
    color_hex = models.CharField(max_length=9, blank=True)
    stock = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["product", "size", "color"], name="uniq_variant")]

    def __str__(self):
        return f"{self.product.code} {self.size} {self.color}".strip()


class Banner(models.Model):
    """হোমপেজ ব্যানার। placement: slider = আয়তাকার (2:1) স্লাইডার, square = ডানের একক বর্গ (1:1) ছবি।
    title/subtitle এখন সাইটে দেখানো হয় না (পুরনো ডাটা ঠিক রাখতে ফিল্ড আছে)। বাটন ঐচ্ছিক — button_text খালি থাকলে কিছুই দেখায় না।"""

    SLIDER, SQUARE = "slider", "square"
    PLACEMENTS = [(SLIDER, "Rectangle slider (2:1)"), (SQUARE, "Square (1:1)")]
    placement = models.CharField(max_length=10, choices=PLACEMENTS, default=SLIDER)
    title = models.CharField(max_length=140, blank=True, default="")
    title_en = models.CharField(max_length=140, blank=True)
    subtitle = models.CharField(max_length=255, blank=True)
    subtitle_en = models.CharField(max_length=255, blank=True)
    button_text = models.CharField(max_length=40, blank=True, default="")
    button_text_en = models.CharField(max_length=40, blank=True, default="")
    link = models.CharField(max_length=255, blank=True, default="")
    image = models.ImageField(upload_to="banners/", blank=True)
    image_url = models.CharField(max_length=500, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]


class Coupon(models.Model):
    PERCENT, FIXED = "percent", "fixed"
    code = models.CharField(max_length=30, unique=True)
    discount_type = models.CharField(max_length=10, choices=[(PERCENT, "Percent"), (FIXED, "Fixed")], default=PERCENT)
    value = models.PositiveIntegerField()
    min_order = models.PositiveIntegerField(default=0)
    max_discount = models.PositiveIntegerField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    used_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def evaluate(self, subtotal):
        """(discount, error_message)"""
        now = timezone.now()
        if not self.is_active:
            return 0, "এই কুপনটি এখন সক্রিয় নেই।"
        if self.starts_at and now < self.starts_at:
            return 0, "এই কুপনটি এখনও শুরু হয়নি।"
        if self.expires_at and now > self.expires_at:
            return 0, "কুপনের মেয়াদ শেষ হয়ে গেছে।"
        if self.usage_limit is not None and self.used_count >= self.usage_limit:
            return 0, "এই কুপনের ব্যবহারের সীমা শেষ।"
        if subtotal < self.min_order:
            return 0, f"এই কুপনের জন্য সর্বনিম্ন অর্ডার ৳{self.min_order}।"
        if self.discount_type == self.PERCENT:
            discount = subtotal * min(self.value, 100) // 100
            if self.max_discount:
                discount = min(discount, self.max_discount)
        else:
            discount = self.value
        return min(discount, subtotal), None

    def __str__(self):
        return self.code


class Order(models.Model):
    PENDING, CONFIRMED, PROCESSING, SHIPPED, DELIVERED, CANCELLED, RETURNED = (
        "pending", "confirmed", "processing", "shipped", "delivered", "cancelled", "returned",
    )
    STATUS_CHOICES = [
        (PENDING, "Pending"), (CONFIRMED, "Confirmed"), (PROCESSING, "Processing"),
        (SHIPPED, "Shipped"), (DELIVERED, "Delivered"), (CANCELLED, "Cancelled"), (RETURNED, "Returned"),
    ]
    ACTIVE_FLOW = [PENDING, CONFIRMED, PROCESSING, SHIPPED, DELIVERED]

    number = models.CharField(max_length=24, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="orders")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    payment_method = models.CharField(max_length=10, default="cod")
    payment_status = models.CharField(max_length=10, choices=[("unpaid", "Unpaid"), ("paid", "Paid")], default="unpaid")
    customer_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True)
    district = models.CharField(max_length=60)
    address = models.TextField()
    note = models.TextField(blank=True)
    # কাস্টমার যে ভাষায় লিখেছেন সেই ভাষার ফিল্ডে সেভ হয় (বাংলা অক্ষর থাকলে _bn, নাহলে _en); অন্যটা খালি থাকে।
    customer_name_bn = models.CharField(max_length=120, blank=True)
    customer_name_en = models.CharField(max_length=120, blank=True)
    address_bn = models.TextField(blank=True)
    address_en = models.TextField(blank=True)
    note_bn = models.TextField(blank=True)
    note_en = models.TextField(blank=True)
    # কোথা থেকে অর্ডার এলো (ল্যান্ডিং পেজ হলে source="landing") + বিজ্ঞাপনের তথ্য
    source = models.CharField(max_length=20, blank=True, default="", db_index=True)
    landing_page = models.ForeignKey("LandingPage", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    utm = models.JSONField(default=dict, blank=True)
    fbp = models.CharField(max_length=120, blank=True)
    fbc = models.CharField(max_length=200, blank=True)
    event_id = models.CharField(max_length=64, blank=True)
    source_url = models.CharField(max_length=500, blank=True)   # যে ল্যান্ডিং URL থেকে অর্ডার এসেছে (Meta Purchase এ লাগে)
    meta_purchase_sent = models.BooleanField(default=False)   # কনফার্ম করার পর Meta তে Purchase একবার গেছে কি না
    client_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    subtotal = models.PositiveIntegerField(default=0)
    delivery_charge = models.PositiveIntegerField(default=0)
    discount = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    coupon_code = models.CharField(max_length=30, blank=True)
    stock_restored = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self.number:
            for _ in range(20):
                candidate = f"HL-{timezone.localtime().strftime('%y%m%d')}-{random.randint(1000, 9999)}"
                if not Order.objects.filter(number=candidate).exists():
                    self.number = candidate
                    break
            else:
                self.number = f"HL-{uuid.uuid4().hex[:10].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.number


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, null=True, on_delete=models.SET_NULL, related_name="order_items")
    variant = models.ForeignKey(ProductVariant, null=True, on_delete=models.SET_NULL, related_name="order_items")
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=40)
    size = models.CharField(max_length=30, blank=True)
    color = models.CharField(max_length=40, blank=True)
    price = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    image = models.CharField(max_length=500, blank=True)

    @property
    def line_total(self):
        return self.price * self.quantity


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="history")
    status = models.CharField(max_length=12)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class WishlistItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlist")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="wishlisted")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="uniq_wish")]


class Review(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="uniq_review")]


class PhoneOTP(models.Model):
    """মোবাইল নম্বর যাচাইয়ের OTP (কোড সরাসরি রাখা হয় না, শুধু hash)।"""

    phone = models.CharField(max_length=15, db_index=True)
    purpose = models.CharField(max_length=12, default="checkout")  # checkout | register | reset
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    consumed = models.BooleanField(default=False)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.phone} @ {self.created_at:%Y-%m-%d %H:%M}"


@receiver(pre_delete, sender=Category)
def _detach_children_before_delete(sender, instance, **kwargs):
    """Django admin থেকে সরাসরি মুছলেও সন্তানদের level ঠিক থাকে (তারা টপ-লেভেল হয়ে যায়)।"""
    for child in list(instance.children.all()):
        child.parent = None
        child.save()


class LandingPage(models.Model):
    """Meta (Facebook/Instagram) বিজ্ঞাপনের জন্য একটা পণ্যের ল্যান্ডিং পেজ — /lp/<slug>। কার্ট নেই, সরাসরি অর্ডার ফর্ম।"""

    LANGS = [("bn", "বাংলা"), ("en", "English")]

    title = models.CharField(max_length=160, help_text="অ্যাডমিনের জন্য নাম (সাইটে দেখায় না)")
    slug = models.SlugField(max_length=100, unique=True, allow_unicode=True)
    is_active = models.BooleanField(default=True)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="landing_pages")
    lang = models.CharField(max_length=2, choices=LANGS, default="bn")

    # --- কনটেন্ট (পেজের ভাষায় লিখুন) ---
    badge = models.CharField(max_length=60, blank=True)
    headline = models.CharField(max_length=200, blank=True)
    subheadline = models.CharField(max_length=300, blank=True)
    description = models.TextField(blank=True)
    cta_text = models.CharField(max_length=60, blank=True)
    benefits = models.JSONField(default=list, blank=True)   # [{"title": "", "text": ""}]
    faqs = models.JSONField(default=list, blank=True)       # [{"q": "", "a": ""}]
    reviews = models.JSONField(default=list, blank=True)    # [{"name": "", "rating": 5, "text": ""}]
    video_url = models.CharField(max_length=300, blank=True)

    # --- অফার ---
    offer_price = models.PositiveIntegerField(null=True, blank=True, help_text="খালি = পণ্যের নিজের দাম")
    old_price = models.PositiveIntegerField(null=True, blank=True, help_text="খালি = পণ্যের পুরনো দাম")
    bundles = models.JSONField(default=list, blank=True)    # [{"qty": 2, "label": "2 pcs", "total": 1800}]
    delivery_override = models.PositiveIntegerField(null=True, blank=True, help_text="খালি = সাইটের ডেলিভারি চার্জ (ঢাকা/বাইরে)")
    max_quantity = models.PositiveSmallIntegerField(default=5)

    # --- ঐচ্ছিক (ডিফল্ট বন্ধ) ---
    show_countdown = models.BooleanField(default=False)
    countdown_minutes = models.PositiveSmallIntegerField(default=60)
    stock_note = models.CharField(max_length=100, blank=True)
    ask_note = models.BooleanField(default=False)
    show_call_button = models.BooleanField(default=True)

    # --- থিম / SEO / ধন্যবাদ ---
    accent_color = models.CharField(max_length=9, default="#1f4a37")
    noindex = models.BooleanField(default=True)
    meta_title = models.CharField(max_length=160, blank=True)
    meta_description = models.CharField(max_length=300, blank=True)
    thanks_title = models.CharField(max_length=160, blank=True)
    thanks_text = models.TextField(blank=True)

    # --- ট্র্যাকিং (শুধু এই পেজে লোড হয়) ---
    pixel_id = models.CharField(max_length=32, blank=True, help_text="খালি = সেটিংসের ডিফল্ট Pixel")
    capi_token = models.CharField(max_length=500, blank=True)
    test_event_code = models.CharField(max_length=40, blank=True)
    ev_view_content = models.BooleanField(default=True)
    ev_initiate_checkout = models.BooleanField(default=True)
    ev_purchase = models.BooleanField(default=True)
    ev_contact = models.BooleanField(default=True)
    purchase_on_confirm = models.BooleanField(default=False, help_text="চালু = অর্ডার দিলে Lead, অ্যাডমিনে কনফার্ম করলে Purchase যাবে। বন্ধ = অর্ডার দিলেই Purchase (আগের মতো)")
    custom_head_code = models.TextField(blank=True, help_text="অন্য পিক্সেল/GTM/GA4 স্ক্রিপ্ট (শুধু এই পেজে)")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(LandingPage, self.title, self.pk, "offer")
        super().save(*args, **kwargs)


class LandingImage(models.Model):
    GALLERY, REVIEW = "gallery", "review"
    KINDS = [(GALLERY, "Gallery"), (REVIEW, "Review screenshot")]

    landing = models.ForeignKey(LandingPage, on_delete=models.CASCADE, related_name="images")
    kind = models.CharField(max_length=10, choices=KINDS, default=GALLERY)
    image = models.ImageField(upload_to="landing/", blank=True)
    url = models.CharField(max_length=500, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
