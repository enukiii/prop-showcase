(() => {
    const message = document.querySelector('[data-live-page-status]');
    const base = window.SITE_BASE_PATH || '';
    const apiOrigin = window.MANAGER_API_ORIGIN;
    const loadingMessage = message.querySelector('[data-live-page-message]');
    const retry = message.querySelector('[data-live-page-retry]');
    function showError(text) {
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
    fetch(api, {headers: {'Accept': 'text/html'}, cache: 'no-store'})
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
            document.open();
            document.write(html);
            document.close();
        })
        .catch(error => {
            showError(error.message || 'The page could not be loaded. Please try again.');
        });
})();
