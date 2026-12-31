from .models import ClinicInfo, NoticeOffer


def global_context(request):
    # The staff panel and the API do not show the public header.
    if request.path.startswith(('/manage/', '/api/', '/admin/')):
        return {}
    live = list(NoticeOffer.objects.live())
    return {
        'clinic': ClinicInfo.current(),
        'marquee_notices': [n for n in live if n.is_marquee],
        'banner_offers': [n for n in live if n.is_banner],
    }
