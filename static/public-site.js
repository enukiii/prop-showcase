(() => {
    const message = document.querySelector('[data-live-page-status]');
    const home = document.querySelector('[data-live-home]');
    const homeStatus = document.querySelector('[data-live-home-status]');
    const base = window.SITE_BASE_PATH || '';
    const apiOrigin = window.MANAGER_API_ORIGIN;
    const loadingMessage = message && message.querySelector('[data-live-page-message]');
    const retry = message && message.querySelector('[data-live-page-retry]');
    function showError(text) {
        if (home) {
            homeStatus.hidden = false;
            console.error('Could not refresh the homepage:', text);
            return;
        }
        message.dataset.state = 'error';
        message.setAttribute('aria-busy', 'false');
        loadingMessage.textContent = text;
        retry.href = window.location.href;
        retry.hidden = false;
    }
    if (!apiOrigin) {
        showError('The live property service is not configured. Please try again later.');
        return;
    }

    const url = new URL(window.location.href);
    let path = url.pathname;
    if (base && (path === base || path.startsWith(`${base}/`))) {
        path = path.slice(base.length) || '/';
    }
    if (path === '/property/' || path === '/property') {
        const id = url.searchParams.get('id');
        if (id && /^[a-z0-9][a-z0-9-]{0,119}$/.test(id)) {
            path = `/property/${encodeURIComponent(id)}`;
            url.searchParams.delete('id');
        }
    }
    const api = new URL('/api/public/page', apiOrigin);
    api.searchParams.set('path', path + url.search);
    const refreshController = home ? new AbortController() : null;
    const timeout = home ? window.setTimeout(() => refreshController.abort(), 15000) : null;
    fetch(api, {
        headers: {'Accept': 'text/html'},
        cache: 'no-store',
        ...(refreshController ? {signal: refreshController.signal} : {}),
    })
        .then(response => {
            if (!response.ok) throw new Error(`The page could not be loaded (HTTP ${response.status}).`);
            return response.text();
        })
        .then(html => {
            if (base) {
                const addBase = (match, prefix, path) => (
                    path === base || path.startsWith(`${base}/`) ? match : `${prefix}${base}${path}`
                );
                html = html
                    .replace(/(\b(?:href|src|action|poster)\s*=\s*["'])(\/(?!\/)[^"']*)/gi, addBase)
                    .replace(/(url\(\s*["'])(\/(?!\/)[^"']*)/gi, addBase);
            }
            if (home) {
                const freshHome = new DOMParser().parseFromString(html, 'text/html')
                    .querySelector('[data-live-home], .home-listings-only');
                if (!freshHome) throw new Error('The live homepage response is invalid.');
                const linkKey = href => {
                    if (!href) return '';
                    const link = new URL(href, window.location.href);
                    return `${link.origin}${link.pathname.replace(/\/+$/, '')}${link.search}${link.hash}`;
                };
                const currentLink = home.querySelector('[data-home-slide].is-active .home-image-view');
                const currentHref = currentLink && currentLink.getAttribute('href');
                const freshSlides = [...freshHome.querySelectorAll('[data-home-slide]')];
                const activeIndex = freshSlides.findIndex(slide =>
                    linkKey(slide.querySelector('.home-image-view')?.getAttribute('href')) === linkKey(currentHref));
                const focused = home.contains(document.activeElement) ? document.activeElement : null;
                let focusTarget = null;
                if (focused && focused.matches('a[href]')) {
                    focusTarget = [...freshHome.querySelectorAll('a[href]')].find(link =>
                        linkKey(link.getAttribute('href')) === linkKey(focused.getAttribute('href')) &&
                        link.getAttribute('aria-label') === focused.getAttribute('aria-label'));
                } else if (focused && focused.matches('button[aria-label]')) {
                    focusTarget = [...freshHome.querySelectorAll('button[aria-label]')].find(button =>
                        button.getAttribute('aria-label') === focused.getAttribute('aria-label'));
                }
                if (activeIndex >= 0) {
                    freshSlides.forEach((slide, index) => {
                        slide.classList.toggle('is-active', index === activeIndex);
                        slide.setAttribute('aria-hidden', String(index !== activeIndex));
                    });
                }
                home.replaceChildren(...freshHome.childNodes);
                document.dispatchEvent(new Event('home-listings-updated'));
                if (focused) {
                    if (!focusTarget) home.tabIndex = -1;
                    (focusTarget || home).focus({preventScroll: true});
                }
                homeStatus.hidden = true;
            } else {
                document.open();
                document.write(html);
                document.close();
            }
        })
        .catch(error => {
            showError(error.message || 'The page could not be loaded. Please try again.');
        })
        .finally(() => {
            if (timeout !== null) window.clearTimeout(timeout);
        });
})();
