(() => {
    const message = document.querySelector('[data-live-page-status]');
    const base = window.SITE_BASE_PATH || '';
    const apiOrigin = window.MANAGER_API_ORIGIN;
    if (!apiOrigin) {
        message.textContent = 'The live site API is not configured.';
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
            message.textContent = error.message || 'The page could not be loaded.';
        });
})();
