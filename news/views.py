from django.shortcuts import get_object_or_404, render

from .models import NewsPost


def news_list(request):
    posts = NewsPost.objects.visible()
    kind = request.GET.get('kind', '')
    if kind in dict(NewsPost.KIND_CHOICES):
        posts = posts.filter(kind=kind)
    return render(request, 'news/list.html', {
        'posts': posts[:60], 'kinds': NewsPost.KIND_CHOICES, 'selected_kind': kind,
    })


def news_detail(request, pk):
    post = get_object_or_404(NewsPost.objects.visible(), pk=pk)
    return render(request, 'news/detail.html', {
        'post': post, 'more_posts': NewsPost.objects.visible().exclude(pk=pk)[:3],
    })
