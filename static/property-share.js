(() => {
    const button = document.querySelector('[data-share-property]');
    const status = document.querySelector('[data-share-status]');
    if (!button || !status) return;

    const copyLink = async url => {
        if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(url);
            return;
        }

        const field = document.createElement('textarea');
        field.value = url;
        field.setAttribute('readonly', '');
        field.style.position = 'fixed';
        field.style.opacity = '0';
        document.body.appendChild(field);
        field.select();
        const copied = document.execCommand('copy');
        field.remove();
        if (!copied) throw new Error('Clipboard copy was not available');
    };

    button.addEventListener('click', async () => {
        const title = button.dataset.shareTitle || 'Property listing';
        const isChinese = document.documentElement.lang === 'zh-CN';
        const url = window.location.href;
        const shareData = {
            title,
            text: isChinese ? `在 SS Property 查看${title}` : `View ${title} on SS Property`,
            url,
        };
        button.disabled = true;
        status.textContent = '';

        try {
            if (navigator.share) {
                try {
                    await navigator.share(shareData);
                    status.textContent = isChinese ? '已分享房产。' : 'Property shared.';
                    return;
                } catch (error) {
                    if (error && error.name === 'AbortError') return;
                }
            }
            await copyLink(url);
            status.textContent = isChinese ? '房产链接已复制。' : 'Property link copied to clipboard.';
        } catch {
            status.textContent = isChinese
                ? `无法分享或复制链接。请手动复制：${url}`
                : `Could not share or copy the link. Copy it here: ${url}`;
        } finally {
            button.disabled = false;
        }
    });
})();
