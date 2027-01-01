from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from core.storages import private_storage


class Entry(models.Model):
    """Money the clinic wrote down by hand. Paid visits and sales are never copied here, book.py adds them."""
    COSTS = [
        ('STOCK', 'Stock for the shop (দোকানের মাল কেনা)'), ('MEDICINE', 'Medicine (ওষুধ)'), ('SUPPLIES', 'Accessories and tools (সরঞ্জাম)'),
        ('SALARY', 'Salary (বেতন)'), ('RENT', 'Rent (ভাড়া)'), ('BILLS', 'Bills (বিদ্যুৎ, পানি, ইন্টারনেট)'),
        ('TRAVEL', 'Travel and delivery (যাতায়াত ও ডেলিভারি)'), ('OTHER_COST', 'Other cost (অন্য খরচ)'),
    ]
    INCOMES = [('TREATMENT', 'Treatment (চিকিৎসা)'), ('SALE', 'Sale (বিক্রি)'), ('OTHER_INCOME', 'Other income (অন্য আয়)')]

    category = models.CharField(max_length=20, choices=COSTS + INCOMES)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(1)])
    day = models.DateField(db_index=True)
    note = models.CharField(max_length=200, blank=True)
    receipt = models.FileField(upload_to='receipts/', storage=private_storage, blank=True)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-day', '-pk']
        verbose_name_plural = 'entries'

    @property
    def is_cost(self):
        return self.category in dict(self.COSTS)

    def __str__(self):
        return f'{self.day} {self.category} {self.amount}'
