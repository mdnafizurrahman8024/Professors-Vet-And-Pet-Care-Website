from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Pet
from core.templatetags.clinic import t
from shop.pricing import PricingError

from .models import Review
from .services import add_review, toggle_like


def community_page(request):
    user = request.user if request.user.is_authenticated else None
    form = {}
    if request.method == 'POST':
        if not user:
            return redirect('/accounts/login/?next=/community/')
        form = request.POST
        try:
            add_review(user, request.POST, request.FILES.get('photo'))
            messages.success(request, t('Thank you. Your review shows here once the clinic approves it.',
                                        'ধন্যবাদ। ক্লিনিক অনুমোদন করলেই আপনার রিভিউ এখানে দেখা যাবে।'))
            return redirect('community')
        except PricingError as error:
            messages.error(request, str(error))
    public = Review.objects.public()
    return render(request, 'community/list.html', {
        'summary': public.summary(),
        'RATINGS': [('helped', t('How much it helped', 'কতটা উপকার হলো')), ('treatment', t('Treatment', 'চিকিৎসা')),
                    ('service', t('Service', 'সেবা'))], 'form': form, 'species': Pet.SPECIES_CHOICES,
        'page': Paginator(public.for_reader(user), 12).get_page(request.GET.get('page')),
        'mine': Review.objects.filter(user=user).exclude(status='APPROVED') if user else [],
    })


@login_required
@require_POST
def like(request, pk):
    review = get_object_or_404(Review.objects.public(), pk=pk)
    return JsonResponse({'liked': toggle_like(request.user, review), 'count': review.likes.count()})


@login_required
@require_POST
def delete(request, pk):
    get_object_or_404(Review, pk=pk, user=request.user).delete()
    messages.success(request, t('Your review was deleted.', 'আপনার রিভিউ মুছে ফেলা হয়েছে।'))
    return redirect('community')
