(() => {
    const list = document.getElementById('lines');
    list.scrollTop = list.scrollHeight;
    let known = list.textContent.trim();
    setInterval(async () => {
        if (document.hidden) return;
        try {
            const page = new DOMParser().parseFromString(await (await fetch(location.href)).text(), 'text/html');
            const fresh = page.getElementById('lines');
            if (!fresh || fresh.textContent.trim() === known) return;
            known = fresh.textContent.trim();
            list.replaceChildren(...fresh.childNodes);
            list.scrollTop = list.scrollHeight;
        } catch (error) { /* offline: try again next time */ }
    }, 15000);
})();
