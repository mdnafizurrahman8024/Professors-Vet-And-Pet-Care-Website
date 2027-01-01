"""The doctor's prescription as a real PDF, opened by a signed link that cannot be guessed."""
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.http import Http404, HttpResponse
from django.urls import reverse
from fpdf import FPDF

from accounts.models import Pet
from core.bangla import MONTHS, digits, is_bangla, name, say
from core.models import ClinicInfo
from core.templatetags.clinic import label, t

from .models import Appointment

_SALT = 'prescription'
_DAYS = 30
_FONTS = Path(settings.BASE_DIR) / 'core' / 'fonts'
_LOGO = Path(settings.BASE_DIR) / 'static' / 'images' / 'logo.png'
_GREEN, _INK, _QUIET, _LINE = (4, 120, 87), (15, 23, 42), (100, 116, 139), (226, 232, 240)


def prescription_url(visit):
    """Empty until the doctor finished the visit and wrote something the owner needs."""
    if visit.status != 'COMPLETED' or not (visit.prescribed_medicines or visit.doctor_advice):
        return ''
    return reverse('prescription', args=[signing.dumps(visit.pk, salt=_SALT)])


class _Paper(FPDF):
    def __init__(self, clinic, foot):
        super().__init__(format='A4')
        self.clinic, self.foot = clinic, foot
        self.add_font('Hind', '', _FONTS / 'HindSiliguri_400Regular.ttf')
        self.add_font('Hind', 'B', _FONTS / 'HindSiliguri_600SemiBold.ttf')
        self.set_text_shaping(True)  # joins the Bangla letters the right way
        self.set_margins(18, 16, 18)
        self.c_margin = 0
        self.set_auto_page_break(True, margin=26)

    def words(self, text, size=10.5, style='', color=_INK, height=None, **more):
        self.set_font('Hind', style, size)
        self.set_text_color(*color)
        self.multi_cell(0, height or size * 0.56, text, new_x='LMARGIN', new_y='NEXT', align='L', **more)

    def header(self):
        clinic = self.clinic
        with self.local_context(fill_opacity=0.06, stroke_opacity=0.06):
            self.image(_LOGO, x=50, y=95, w=110)
        self.image(_LOGO, x=18, y=14, w=20)
        self.set_left_margin(42)
        self.set_xy(42, 14)
        self.words(clinic.tr.clinic_name or "Professor's Vet & Pet Care", 15, 'B', _GREEN)
        self.words(clinic.tr.doctor_name or '', 11, 'B')
        self.words(', '.join(x for x in (clinic.tr.doctor_degrees, clinic.tr.doctor_designation) if x), 9, color=_QUIET)
        self.words(', '.join(x for x in (clinic.tr.clinic_physical_address, clinic.cell_number) if x), 9, color=_QUIET)
        self.set_left_margin(18)
        self.set_xy(18, max(self.get_y() + 4, 38))
        self.set_draw_color(*_GREEN)
        self.set_line_width(0.6)
        self.line(18, self.get_y(), 192, self.get_y())
        self.ln(5)

    def footer(self):
        self.set_y(-20)
        self.set_draw_color(*_LINE)
        self.set_line_width(0.2)
        self.line(18, self.get_y(), 192, self.get_y())
        self.ln(2)
        self.words(self.foot, 8.5, color=_QUIET)

    def facts(self, pairs):
        """Two columns of small label and value."""
        pairs = [(title, value) for title, value in pairs if value]
        for left in range(0, len(pairs), 2):
            top = bottom = self.get_y()
            for column, (title, value) in enumerate(pairs[left:left + 2]):
                self.set_xy(18 + column * 88, top)
                self.set_font('Hind', '', 9)
                self.set_text_color(*_QUIET)
                self.cell(26, 6, title)
                self.set_font('Hind', 'B', 10)
                self.set_text_color(*_INK)
                self.multi_cell(58, 6, value, new_x='LMARGIN', new_y='NEXT', align='L')
                bottom = max(bottom, self.get_y())
            self.set_xy(18, bottom)

    def part(self, title, text):
        if text:
            self.ln(4)
            self.words(title, 10, 'B', _GREEN)
            self.ln(0.5)
            self.words(text, 11, height=6.6)


def build(visit, bangla):
    clinic = ClinicInfo.current()
    n = digits if bangla else str

    def date(value):
        return f'{digits(value.day)} {MONTHS[value.month - 1]} {digits(value.year)}' if bangla else f'{value.day} {value:%B %Y}'

    weight = f'{visit.weight_kg:f}'.rstrip('0').rstrip('.') if visit.weight_kg else ''
    pdf = _Paper(clinic, t('Made from the clinic\'s records. Give medicines only as the doctor wrote. Emergency:',
                           'ক্লিনিকের রেকর্ড থেকে তৈরি। ডাক্তার যেভাবে লিখেছেন সেভাবেই ওষুধ দিন। জরুরি প্রয়োজনে:')
                 + f' {clinic.emergency_contact or clinic.cell_number}')
    pdf.set_title(f'Prescription {visit.booking_id}')
    pdf.set_author("Professor's Vet & Pet Care")
    pdf.add_page()
    pdf.words(t('Prescription', 'প্রেসক্রিপশন'), 14, 'B')
    pdf.ln(2)
    kind = dict(Pet.SPECIES_CHOICES).get(visit.pet_species, visit.pet_species)
    pdf.facts([
        (t('Pet', 'প্রাণী'), visit.pet_name),
        (t('Date', 'তারিখ'), date(visit.appointment_date)),
        (t('Kind', 'ধরন'), ', '.join(x for x in (label(kind), visit.pet_breed, label(visit.get_breed_type_display())) if x)),
        (t('Reference', 'নম্বর'), visit.booking_id),
        (t('Sex and age', 'লিঙ্গ ও বয়স'), ', '.join(x for x in (label(visit.get_pet_gender_display()), say(visit.pet_age or '')) if x)),
        (t('Owner', 'মালিক'), visit.owner_name),
        (t('Weight', 'ওজন'), f'{n(weight)} {t("kg", "কেজি")}' if weight else ''),
        (t('Temperature', 'তাপমাত্রা'), f'{n(visit.temperature_c)} °C' if visit.temperature_c else ''),
        (t('Service', 'সেবা'), name(visit.service_type)),
    ])
    pdf.part(t('Problem', 'সমস্যা'), visit.symptoms)
    pdf.part(t('Found', 'যা পাওয়া গেছে'), say(visit.diagnosis))
    pdf.part(t('Tests', 'পরীক্ষা'), visit.tests)
    if visit.prescribed_medicines:
        pdf.ln(3)
        pdf.words('Rx', 16, 'B', _GREEN)
        pdf.words(visit.prescribed_medicines, 12, height=7.4)
    pdf.part(t('Advice', 'পরামর্শ'), visit.doctor_advice)
    vaccines = [say(v.name) + (f', {t("next on", "পরের তারিখ")} {date(v.next_due)}' if v.next_due else '') for v in visit.vaccines.all()]
    pdf.part(t('Vaccines given', 'দেওয়া টিকা'), '\n'.join(vaccines))
    if visit.follow_up_date:
        pdf.part(t('Come again on', 'আবার আসবেন'), date(visit.follow_up_date))
    if pdf.get_y() > 235:
        pdf.add_page()
    pdf.set_y(max(pdf.get_y() + 18, 240))
    pdf.set_draw_color(*_QUIET)
    pdf.line(132, pdf.get_y(), 192, pdf.get_y())
    pdf.set_xy(122, pdf.get_y() + 1.5)
    pdf.set_font('Hind', '', 9.5)
    pdf.set_text_color(*_INK)
    pdf.cell(70, 5, clinic.tr.doctor_name or '', align='R')
    return bytes(pdf.output())


def prescription(request, token):
    """?lang=bn or ?lang=en chooses the language."""
    try:
        pk = signing.loads(token, salt=_SALT, max_age=_DAYS * 24 * 3600)
    except signing.BadSignature:
        raise Http404('This link is no longer valid. Open it again from your account.')
    visit = Appointment.objects.filter(pk=pk).prefetch_related('vaccines').first()
    if not visit or not prescription_url(visit):
        raise Http404
    return HttpResponse(build(visit, is_bangla()), content_type='application/pdf', headers={
        'Content-Disposition': f'inline; filename="prescription-{visit.booking_id}.pdf"',
        'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer', 'X-Robots-Tag': 'noindex'})
