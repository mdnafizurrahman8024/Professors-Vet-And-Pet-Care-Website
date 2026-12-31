from .models import ClinicInfo, NoticeOffer
from .templatetags.clinic import bangla


def global_context(request):
    # The staff panel and the API do not show the public header.
    if request.path.startswith(('/manage/', '/api/', '/admin/')):
        return {}
    first = request.path.strip('/').split('/')[0]
    live = list(NoticeOffer.objects.live())
    return {
        'LANGS': [('en', 'English'), ('bn', 'বাংলা')], 'is_bangla': bangla(),
        'nav_section': {'': 'home', 'appointments': 'book', 'shop': 'shop', 'gallery': 'gallery', 'news': 'offers', 'messages': 'messages',
                        'community': 'community'}.get(first, ''),
        'clinic': ClinicInfo.current(),
        'marquee_notices': [n for n in live if n.is_marquee],
        'banner_offers': [n for n in live if n.is_banner],
    }
