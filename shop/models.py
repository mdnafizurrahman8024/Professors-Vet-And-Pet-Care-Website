from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from core.bilingual import Bilingual
from core.storages import private_storage
from core.youtube import embed_url, validate_youtube
import uuid
from django.utils.text import slugify


def unique_slug(model, name, pk=None):
    """Web address from the name. Bangla names have no ASCII letters, so fall back to a short code."""
    base = slugify(name)[:40] or f'item-{uuid.uuid4().hex[:6]}'
    slug, n = base, 2
    while model.objects.filter(slug=slug).exclude(pk=pk).exists():
        slug, n = f'{base}-{n}', n + 1
    return slug


class Category(Bilingual):
    BANGLA = ('name', 'description')
    NAME_CHOICES = [
        ('Pet Food', 'Pet Food (খাবার)'),
        ('Veterinary Medicine', 'Veterinary Medicine (ওষুধ)'),
        ('Toys', 'Toys & Play (খেলনা)'),
        ('Accessories', 'Accessories & Collars (এক্সেসরিজ)'),
        ('Gadgets', 'Gadgets (গ্যাজেট)'),
        ('Grooming & Hygiene', 'Grooming & Hygiene (পরিচর্যা)'),
    ]

    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, blank=True, help_text="Leave empty to create it from the name")
    icon = models.CharField(max_length=50, default="package", help_text="Lucide icon name")
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to='categories/', blank=True, null=True)

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Category, self.name, self.pk)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(Bilingual):
    BANGLA = ('name', 'short_description', 'description', 'manufacturer')
    PET_CHOICES = [
        ('ALL', 'All Pets (সকল পোষা প্রাণী)'),
        ('DOG', 'Dogs (কুকুর)'),
        ('CAT', 'Cats (বিড়াল)'),
        ('BIRD', 'Birds (পাখি)'),
        ('RABBIT', 'Rabbits (খরগোশ)'),
    ]

    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, blank=True, help_text="Leave empty to create it from the name")
    sku = models.CharField(max_length=50, unique=True, blank=True, help_text="Stock code. Leave empty to create one")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='products')
    target_pet = models.CharField(max_length=20, choices=PET_CHOICES, default='ALL')
    
    short_description = models.CharField(max_length=255, help_text="Brief highlight shown in product card")
    description = models.TextField(help_text="Detailed product specification and usage instructions")
    
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)], help_text="Regular price in BDT")
    discount_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text="Discounted price in BDT")
    
    stock_quantity = models.PositiveIntegerField(default=10, help_text="Units available in clinic inventory")
    is_prescription_required = models.BooleanField(
        default=False, 
        help_text="Check if this medicine requires doctor prescription upload"
    )
    
    image = models.ImageField(upload_to='products/', blank=True, null=True)
    video_url = models.URLField(blank=True, default='', validators=[validate_youtube], help_text="YouTube link (optional)")
    manufacturer = models.CharField(max_length=150, blank=True, default="Professor's Vet Care & Pharma")
    expiry_date = models.DateField(null=True, blank=True, help_text="Important for veterinary medicines")
    
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_featured', '-created_at']

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.discount_price is not None and self.price is not None and self.discount_price >= self.price:
            raise ValidationError({'discount_price': 'The sale price must be lower than the regular price.'})

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(Product, self.name, self.pk)
        if not self.sku:
            self.sku = f'PV-{uuid.uuid4().hex[:8].upper()}'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.category.name}) - Stock: {self.stock_quantity}"

    @property
    def active_offer(self):
        """The live automatic offer that gives this product its lowest price, if any."""
        from .pricing import best_offer
        return best_offer(self)[1]

    @property
    def current_price(self):
        from .pricing import best_offer
        return best_offer(self)[0]

    @property
    def has_discount(self):
        return self.current_price < self.price

    @property
    def savings(self):
        return self.price - self.current_price

    @property
    def discount_percentage(self):
        if self.has_discount and self.price > 0:
            return int(self.savings / self.price * 100)
        return 0

    @property
    def youtube_embed(self):
        return embed_url(self.video_url)

    @property
    def is_in_stock(self):
        return self.stock_quantity > 0

    @property
    def stock_status(self):
        if self.stock_quantity == 0:
            return 'out_of_stock'
        elif self.stock_quantity <= 5:
            return 'low_stock'
        return 'in_stock'


class PaymentMethod(Bilingual):
    """How customers can pay. Staff edit numbers and instructions without code."""
    BANGLA = ('name', 'account_type', 'instructions')
    CODE_CHOICES = [
        ('COD', 'Cash on Delivery / at the chamber'),
        ('BKASH', 'bKash'),
        ('NAGAD', 'Nagad'),
        ('ROCKET', 'Rocket'),
        ('BANK', 'Bank transfer'),
    ]
    code = models.CharField(max_length=20, choices=CODE_CHOICES, unique=True)
    name = models.CharField(max_length=60)
    account_number = models.CharField(max_length=60, blank=True)
    account_type = models.CharField(max_length=40, blank=True, help_text="Personal, Merchant, Agent...")
    instructions = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'name']

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.is_active and self.needs_transaction and not self.account_number.strip():
            raise ValidationError({'account_number': 'Add the account number before turning this method on.'})

    def __str__(self):
        return self.name

    @property
    def needs_transaction(self):
        return self.code != 'COD'


class Order(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending (অপেক্ষমাণ)'),
        ('CONFIRMED', 'Confirmed (নিশ্চিত)'),
        ('PROCESSING', 'Processing (প্রক্রিয়াধীন)'),
        ('SHIPPED', 'Shipped / Out for Delivery (ডেলিভারিতে আছে)'),
        ('DELIVERED', 'Delivered (ডেলিভার সম্পন্ন)'),
        ('CANCELLED', 'Cancelled (বাতিল)'),
    ]

    PAYMENT_METHOD_CHOICES = [
        ('COD', 'Cash on Delivery (ক্যাশ অন ডেলিভারি)'),
        ('BKASH', 'bKash Online / Send Money (বিকাশ)'),
        ('NAGAD', 'Nagad Online (নগদ)'),
        ('ROCKET', 'Rocket (রকেট)'),
        ('BANK', 'Bank transfer (ব্যাংক)'),
        ('CARD', 'Debit / Credit Card (ভিসা / মাস্টারকার্ড)'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('UNPAID', 'Unpaid (অপরিশোধিত)'),
        ('SUBMITTED', 'Payment being checked (যাচাই চলছে)'),
        ('REJECTED', 'Payment not found (পেমেন্ট পাওয়া যায়নি)'),
        ('PAID', 'Paid (পরিশোধিত)'),
        ('REFUNDED', 'Refunded (ফেরত)'),
    ]

    order_number = models.CharField(max_length=32, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='orders'
    )
    
    # Billing & Shipping
    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=20)
    shipping_address = models.TextField()
    city = models.CharField(max_length=100, default="Rajshahi")
    postal_code = models.CharField(max_length=20, blank=True, default="6205")
    order_notes = models.TextField(blank=True, null=True)

    # Prescription for restricted meds
    prescription_file = models.FileField(upload_to='order_prescriptions/', storage=private_storage, blank=True, null=True)

    # Financials
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=60.00) # Inside Rajshahi
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    coupon_code = models.CharField(max_length=50, blank=True, default='')
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)

    # Payment
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='COD')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='UNPAID')
    transaction_id = models.CharField(max_length=100, blank=True, null=True, help_text="bKash/Nagad TrxID")
    payment_proof = models.ImageField(upload_to='payment_proofs/', storage=private_storage, blank=True, null=True)
    staff_note = models.CharField(max_length=255, blank=True, default='', help_text="Shown to the customer")
    source = models.CharField(max_length=10, default='WEB', editable=False)
    
    # Order Lifecycle
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = f"ORD-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order_number} - {self.full_name} (BDT {self.total_amount})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    product_name = models.CharField(max_length=200)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)
    total_price = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def shown_name(self):
        """The name when it was sold, in Bangla only while the product still has that name."""
        return self.product.tr.name if self.product and self.product.name == self.product_name else self.product_name

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"


class PaymentEvent(models.Model):
    """Who approved, rejected or refunded a payment, and when. Only ever added to."""
    order = models.ForeignKey(Order, on_delete=models.CASCADE, null=True, blank=True, related_name='payment_events')
    visit = models.ForeignKey('appointments.Appointment', on_delete=models.CASCADE, null=True, blank=True,
                              related_name='payment_events')
    status = models.CharField(max_length=20, choices=Order.PAYMENT_STATUS_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20)
    transaction_id = models.CharField(max_length=100, blank=True, default='')
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.get_status_display()} {self.amount}'
