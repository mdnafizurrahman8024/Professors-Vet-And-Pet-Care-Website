const BN = document.documentElement.lang.startsWith('bn');
// A number as the page writes numbers: 1,250 or ১,২৫০.
const num = (value) => {
    const text = Math.round(value).toLocaleString('en-US');
    return BN ? text.replace(/[0-9]/g, (d) => '০১২৩৪৫৬৭৮৯'[d]) : text;
};
// Global Shopping Cart & Live Inventory Management JS
function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function showToastNotification(message, type = 'success') {
    const existing = document.getElementById('global-toast-container');
    let container = existing;
    if (!container) {
        container = document.createElement('div');
        container.id = 'global-toast-container';
        container.className = 'fixed bottom-28 inset-x-4 sm:left-auto sm:right-5 items-end z-50 flex flex-col gap-2 pointer-events-none';
        document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    const isError = type === 'error';
    const bgClass = isError ? 'bg-rose-600 text-white' : 'bg-slate-900 text-white dark:bg-white dark:text-slate-900';
    const iconClass = isError ? 'fa-circle-exclamation' : 'fa-circle-check';

    toast.className = `${bgClass} px-4 py-3 rounded-xl shadow-xl flex items-center gap-2 text-sm font-medium transition-[transform,opacity] duration-300 translate-y-4 opacity-0 pointer-events-auto max-w-sm`;
    toast.innerHTML = `<i class="fa-solid ${iconClass} text-sm"></i> <span></span>`;
    toast.lastElementChild.textContent = message;
    
    container.appendChild(toast);

    // Animate in
    setTimeout(() => {
        toast.classList.remove('translate-y-4', 'opacity-0');
        toast.classList.add('translate-y-0', 'opacity-100');
    }, 10);

    // Auto remove after 3.5s
    setTimeout(() => {
        toast.classList.add('opacity-0', 'translate-y-2');
        setTimeout(() => toast.remove(), 300);
    }, 3500);
}

function addToCart(productId, quantity = 1) {
    const csrftoken = getCookie('csrftoken');
    const btn = document.getElementById(`add-btn-${productId}`);
    let originalHtml = '';
    let allTaken = false;
    if (btn) {
        originalHtml = btn.innerHTML;
        btn.innerHTML = `${BN ? 'যোগ হচ্ছে' : 'Adding'}`;
        btn.disabled = true;
    }

    fetch('/shop/cart/add/', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrftoken,
            'X-Requested-With': 'XMLHttpRequest',
        },
        body: JSON.stringify({
            product_id: productId,
            quantity: quantity,
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.status === 'success') {
            const badge = document.getElementById('cart-badge-count');
            if (badge) {
                badge.innerText = num(data.cart_count);
                badge.classList.toggle('hidden', !data.cart_count);
            }
            showToastNotification(data.message);
            
            // If inventory is exhausted in cart
            if (data.remaining_stock === 0 && btn) {
                btn.disabled = true;
                btn.textContent = BN ? 'সবগুলো কার্টে আছে' : 'All in your cart';
                allTaken = true;
            }
        } else {
            showToastNotification(data.message, 'error');
        }
    })
    .catch(err => {
        console.error(err);
        showToastNotification(BN ? 'ইন্টারনেট দেখুন, কার্টে যোগ হয়নি' : 'Not added. Please check your connection', 'error');
    })
    .finally(() => {
        if (btn && !allTaken) {
            btn.innerHTML = originalHtml;
            btn.disabled = false;
        }
    });
}

// Keep the stock on an open page true: something may sell while it is being read.
async function refreshStock() {
    const labels = [...document.querySelectorAll('[data-stock]')];
    if (!labels.length || document.hidden) return;
    let stock;
    try {
        stock = await (await fetch(`/shop/api/stock/?ids=${labels.map((el) => el.dataset.stock).join(',')}`)).json();
    } catch (error) { return; }
    labels.forEach((el) => {
        const left = stock[el.dataset.stock];
        if (left === undefined || String(left) === el.dataset.count) return;
        const button = document.getElementById(`add-btn-${el.dataset.stock}`);
        el.dataset.count = left;
        el.textContent = left === 0 ? (BN ? 'স্টক শেষ' : 'Out of stock')
            : left <= 5 ? (BN ? `মাত্র ${num(left)} টি বাকি` : `Only ${left} left`) : (BN ? `${num(left)} টি আছে` : `${left} in stock`);
        if (button && !left) { button.disabled = true; button.textContent = BN ? 'স্টক শেষ' : 'Out of stock'; }
        if (button && left && button.dataset.soldOut) location.reload();
    });
}
document.addEventListener('visibilitychange', refreshStock);
setInterval(refreshStock, 60000);
