(() => {
    const match = window.location.pathname.match(/^(.*)\/property\/([a-z0-9][a-z0-9-]{0,119})\/?$/);
    if (match) {
        window.location.replace(`${match[1]}/property/?id=${encodeURIComponent(match[2])}`);
    }
})();
