from django.shortcuts import get_object_or_404, render

from core.models import NoticeOffer

from .models import NewsPost


def news_list(request):
    """Everything the clinic announces: offers first, then news."""
    return render(request, 'news/list.html', {
        'offers': NoticeOffer.objects.live(), 'posts': NewsPost.objects.visible()[:60]})


def news_detail(request, pk):
    post = get_object_or_404(NewsPost.objects.visible(), pk=pk)
    return render(request, 'news/detail.html', {
        'post': post, 'more_posts': NewsPost.objects.visible().exclude(pk=pk)[:3],
    })
