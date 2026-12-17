(() => {
    const message = document.querySelector('[data-live-page-status]');
    const home = document.querySelector('[data-live-home]');
    const homeStatus = document.querySelector('[data-live-home-status]');
    const snapshot = document.querySelector('[data-live-snapshot]');
    const snapshotStatus = document.querySelector('[data-live-snapshot-status]');
    let snapshotInteracted = false;
    if (snapshot && !snapshot.querySelector('.listing-page-grid')) {
        for (const event of ['pointerdown', 'keydown', 'input']) {
            document.addEventListener(event, () => { snapshotInteracted = true; }, {capture: true});
        }
    }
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
        if (snapshot) {
            snapshotStatus.hidden = false;
            console.error('Could not refresh the page:', text);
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
    const refreshController = new AbortController();
    const timeout = window.setTimeout(() => refreshController.abort(), 15000);
    fetch(api, {
        headers: {'Accept': 'text/html'},
        cache: 'no-store',
        signal: refreshController.signal,
    })
        .then(response => {
            if (snapshot && path.startsWith('/property/') && response.status === 404) {
                snapshot.replaceChildren();
                const notice = document.createElement('p');
                notice.textContent = 'This property is no longer available.';
                snapshot.appendChild(notice);
                return null;
            }
            if (!response.ok) throw new Error(`The page could not be loaded (HTTP ${response.status}).`);
            return response.text();
        })
        .then(html => {
            if (html === null) return;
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
            } else if (snapshot) {
                const fresh = new DOMParser().parseFromString(html, 'text/html');
                const grid = snapshot.querySelector('.listing-page-grid');
                if (grid) {
                    const freshGrid = fresh.querySelector('.listing-page-grid');
                    if (!freshGrid) throw new Error('The live listings response is invalid.');
                    grid.replaceChildren(...freshGrid.childNodes);
                    document.dispatchEvent(new Event('live-listings-updated'));
                    snapshotStatus.hidden = true;
                } else {
                    if (!fresh.querySelector('main')) throw new Error('The live page response is invalid.');
                    const apply = () => {
                        document.open();
                        document.write(html);
                        document.close();
                    };
                    if (snapshotInteracted) {
                        snapshotStatus.querySelector('span').textContent = 'Updated information is available.';
                        const link = snapshotStatus.querySelector('a');
                        link.textContent = 'Show updates';
                        link.addEventListener('click', event => { event.preventDefault(); apply(); }, {once: true});
                        snapshotStatus.hidden = false;
                    } else {
                        apply();
                    }
                }
            } else {
                document.open();
                document.write(html);
                document.close();
            }
        })
        .catch(error => {
            showError(error.name === 'AbortError'
                ? 'The live property service took too long to respond. Please try again.'
                : error.message || 'The page could not be loaded. Please try again.');
        })
        .finally(() => {
            window.clearTimeout(timeout);
        });
})();
