(() => {
    const $ = id => document.getElementById(id);
    const state = {page: 1, hasNext: false, editing: null};
    const SITE_URL = 'https://ssproperty.sg';
    const MAX_EDGE = 2400;

    // Shrinks large photos before upload so hosting storage and bandwidth stay small.
    async function prepareImage(file) {
        if (file.type === 'image/gif') return file;
        const bitmap = await createImageBitmap(file);
        const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
        if (scale === 1 && file.size <= 2 * 1024 * 1024) return file;
        const canvas = document.createElement('canvas');
        canvas.width = Math.round(bitmap.width * scale);
        canvas.height = Math.round(bitmap.height * scale);
        const context = canvas.getContext('2d');
        context.fillStyle = '#fff';
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
        return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg', {type: 'image/jpeg'}) : file;
    }

    function say(text, isError = false) {
        const message = $('message');
        message.textContent = text;
        message.className = isError ? 'error' : '';
    }

    async function api(method, path, body) {
        const response = await fetch(path, {
            method,
            credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'X-Requested-With': 'manager-ui'},
            body: body === undefined ? undefined : JSON.stringify(body),
        });
        let data = {};
        try { data = await response.json(); } catch (_) { /* non-JSON error */ }
        if (response.status === 401 && path !== '/api/login') showLogin();
        if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
        return data;
    }

    function show(view) {
        for (const id of ['login-view', 'app-view']) $(id).hidden = id !== view;
    }

    function showLogin() {
        show('login-view');
    }

    function showList() {
        for (const id of ['editor-view', 'preview-view', 'trash-view']) $(id).hidden = true;
        $('list-view').hidden = false;
        state.editing = null;
    }

    function openEditor(editing, title, help, text, canDelete) {
        state.editing = editing;
        $('editor-title').textContent = title;
        $('editor-help').textContent = help;
        $('editor-text').value = text;
        $('delete-button').hidden = !canDelete;
        $('upload-panel').hidden = editing.type !== 'listing';
        $('preview-button').hidden = editing.type !== 'listing';
        const live = $('live-link');
        live.hidden = !editing.id || editing.type !== 'listing';
        if (!live.hidden) live.href = `${SITE_URL}/property/${encodeURIComponent(editing.id)}/`;
        $('list-view').hidden = true;
        $('preview-view').hidden = true;
        $('editor-view').hidden = false;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function imageUrl(images, name) {
        if (typeof name !== 'string' || !name) return '';
        if (name.startsWith('https://')) return name;
        if (!images.folder) return '';
        return `${SITE_URL}/static/img/HousesIMG/${encodeURIComponent(images.folder)}/${name.split('/').map(encodeURIComponent).join('/')}`;
    }

    function renderPreview(doc) {
        const root = $('preview');
        root.replaceChildren();
        const editorial = doc.editorial || {};
        const images = doc.images && typeof doc.images === 'object' ? doc.images : {};
        const list = key => (Array.isArray(images[key]) ? images[key] : []).map(name => imageUrl(images, name)).filter(Boolean);
        const landing = imageUrl(images, images.landing);
        const gallery = [landing, ...list('gallery'), ...list('interiors')].filter((url, index, all) => url && all.indexOf(url) === index);
        const floorPlans = list('floorPlans');

        if (doc.isSold === true) root.append(el('div', 'banner', 'Marked as SOLD'));
        if (doc.listed === false) root.append(el('div', 'banner', 'Marked as not listed'));
        if (doc.listed !== true && !gallery.length && !floorPlans.length) {
            root.append(el('div', 'banner', 'Will not appear on the public site until it has photos or "listed": true'));
        }
        if (gallery[0]) {
            const hero = el('img', 'hero');
            hero.src = gallery[0];
            hero.alt = '';
            root.append(hero);
        }
        root.append(el('h2', '', `${doc.houseNumber || ''} ${doc.address || doc.id || ''}`.trim()));
        root.append(el('p', '', [doc.districtCode, editorial.propertyType || doc.propertyType, doc.condition].filter(Boolean).join(' · ')));
        const price = typeof doc.priceSgd === 'number' ? `S$${doc.priceSgd.toLocaleString('en-SG')}` : (doc.priceText || 'Price on request');
        root.append(el('p', 'price', price));
        const facts = el('ul', 'facts');
        const fact = (label, value) => { if (value !== undefined && value !== null && value !== '') facts.append(el('li', '', `${label}: ${value}`)); };
        fact('Tenure', doc.tenure);
        fact('Bedrooms', doc.bedrooms);
        fact('Bathrooms', doc.bathrooms);
        fact('Land size', doc.landSizeSqft ? `${Number(doc.landSizeSqft).toLocaleString('en-SG')} sq ft` : '');
        fact('Built-up', doc.builtUpSqft ? `${Number(doc.builtUpSqft).toLocaleString('en-SG')} sq ft` : '');
        fact('TOP', doc.top);
        fact('Facing', doc.facing);
        root.append(facts);
        const paragraphs = editorial.descriptionParagraphs || (editorial.description ? [editorial.description] : []);
        for (const paragraph of paragraphs) root.append(el('p', '', String(paragraph)));
        const section = (title, items) => {
            if (!items.length) return;
            root.append(el('h3', '', title));
            const ul = el('ul');
            for (const item of items) ul.append(el('li', '', item));
            root.append(ul);
        };
        section('Highlights', (editorial.highlights || []).map(String));
        section('Schools nearby', (editorial.schools || []).map(school => school && school.name).filter(Boolean));
        section('Transport', (editorial.transport || []).map(item => item && [item.destination, item.time].filter(Boolean).join(' - ')).filter(Boolean));
        const thumbs = (title, urls) => {
            if (!urls.length) return;
            root.append(el('h3', '', title));
            const grid = el('div', 'thumbs');
            for (const url of urls) {
                const img = el('img');
                img.src = url;
                img.alt = '';
                img.loading = 'lazy';
                grid.append(img);
            }
            root.append(grid);
        };
        thumbs('Gallery', gallery.slice(1));
        thumbs('Floor plans', floorPlans);
    }

    async function loadTrash() {
        const data = await api('GET', '/api/trash');
        $('trash-help').textContent = `Deleted listings can be restored for ${data.retentionDays} days. After that they are permanently removed, along with their photos.`;
        const list = $('trash-list');
        list.replaceChildren();
        for (const item of data.items) {
            const li = el('li', '', `${`${item.houseNumber} ${item.address}`.trim() || item.id} (${item.id}) - deleted ${item.deletedAt.slice(0, 10)} by ${item.deletedBy}, ${item.daysLeft} day(s) left `);
            const button = el('button', '', 'Restore');
            button.type = 'button';
            button.addEventListener('click', async () => {
                try {
                    await api('POST', `/api/trash/${encodeURIComponent(item.id)}/restore`, {});
                    say('Listing restored. Press Publish site to show it publicly again.');
                    await loadTrash();
                } catch (error) {
                    say(error.message, true);
                }
            });
            li.append(button);
            list.append(li);
        }
        if (!data.items.length) list.textContent = 'Nothing has been deleted in the last 30 days.';
    }

    async function loadList() {
        const data = await api('GET', `/api/listings?page=${state.page}`);
        const list = $('listing-list');
        list.replaceChildren();
        for (const listing of data.listings) {
            const item = document.createElement('li');
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'link';
            button.textContent = listing.address ? `${listing.houseNumber || ''} ${listing.address}`.trim() : listing.id;
            button.addEventListener('click', () => editListing(listing.id).catch(error => say(error.message, true)));
            item.append(button);
            list.append(item);
        }
        state.hasNext = data.hasNext;
        $('page-label').textContent = `Page ${state.page}`;
        $('prev-button').disabled = state.page <= 1;
        $('next-button').disabled = !data.hasNext;
        if (!data.listings.length) list.textContent = 'No listings on this page.';
    }

    async function enterApp(username) {
        $('user-name').textContent = username;
        show('app-view');
        showList();
        await loadList();
    }

    async function editListing(id) {
        const data = await api('GET', `/api/listings/${encodeURIComponent(id)}`);
        openEditor(
            {type: 'listing', id, revision: data.revision},
            'Edit listing',
            'Edit the listing JSON. The id cannot be changed.',
            JSON.stringify(data.document, null, 2),
            true,
        );
        say('');
    }

    async function editSiteData() {
        const name = $('site-data-name').value;
        const data = await api('GET', `/api/site-data/${encodeURIComponent(name)}`);
        openEditor(
            {type: 'site-data', id: name, revision: data.revision},
            `Edit ${name}`,
            'Edit the reference data JSON used when the public site is built.',
            JSON.stringify(data.payload, null, 2),
            false,
        );
        say('');
    }

    async function save() {
        let parsed;
        try { parsed = JSON.parse($('editor-text').value); } catch (error) { say(`Invalid JSON: ${error.message}`, true); return; }
        const editing = state.editing;
        if (editing.type === 'site-data') {
            await api('PUT', `/api/site-data/${encodeURIComponent(editing.id)}`, {payload: parsed, revision: editing.revision});
        } else if (editing.id) {
            await api('PUT', `/api/listings/${encodeURIComponent(editing.id)}`, {document: parsed, revision: editing.revision});
        } else {
            await api('POST', '/api/listings', {document: parsed});
        }
        say('Saved to MongoDB. Press Publish site to update the public website.');
        showList();
        await loadList();
    }

    async function uploadImages() {
        let parsed;
        try { parsed = JSON.parse($('editor-text').value); } catch (error) { say(`Invalid JSON: ${error.message}`, true); return; }
        const files = Array.from($('upload-files').files);
        if (!files.length) { say('Choose at least one image.', true); return; }
        const sign = await api('POST', '/api/images/sign', {listingId: parsed.id});
        const urls = [];
        for (const [index, original] of files.entries()) {
            say(`Uploading ${index + 1} of ${files.length}...`);
            const file = await prepareImage(original);
            if (file.size > 10 * 1024 * 1024) throw new Error(`${original.name} is larger than 10 MB.`);
            const form = new FormData();
            form.append('file', file);
            form.append('api_key', sign.apiKey);
            for (const key of ['timestamp', 'signature', 'folder', 'allowed_formats']) form.append(key, sign[key]);
            const response = await fetch(`https://api.cloudinary.com/v1_1/${encodeURIComponent(sign.cloudName)}/image/upload`, {method: 'POST', body: form});
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(`Upload of ${file.name} failed: ${(result.error && result.error.message) || response.status}`);
            urls.push(result.secure_url.replace('/upload/', '/upload/f_auto,q_auto/'));
        }
        const images = parsed.images && typeof parsed.images === 'object' ? parsed.images : {};
        const category = $('upload-category').value;
        if (category === 'landing') {
            images.landing = urls[0];
            urls.splice(1);
        } else {
            images[category] = [...(images[category] || []), ...urls];
        }
        images.gallery = Array.from(new Set([images.landing, ...(images.interiors || []), ...(images.gallery || [])].filter(Boolean)));
        parsed.images = images;
        $('editor-text').value = JSON.stringify(parsed, null, 2);
        $('upload-files').value = '';
        say(`Uploaded ${urls.length} image(s). Review the JSON, then press Save to MongoDB.`);
    }

    $('upload-button').addEventListener('click', () => uploadImages().catch(error => say(error.message, true)));
    $('login-form').addEventListener('submit', async event => {
        event.preventDefault();
        const form = event.target;
        try {
            const data = await api('POST', '/api/login', {username: form.username.value, password: form.password.value});
            form.reset();
            say('');
            await enterApp(data.username);
        } catch (error) {
            say(error.message, true);
        }
    });
    $('logout-button').addEventListener('click', async () => {
        try { await api('POST', '/api/logout'); } catch (_) { /* session already ended */ }
        showLogin();
    });
    $('new-button').addEventListener('click', () => {
        const template = {
            id: '', houseNumber: '', address: '', districtCode: '', propertyType: '', condition: '', tenure: '',
            bedrooms: null, bathrooms: null, landSizeSqft: null, builtUpSqft: null, priceSgd: null, priceText: '',
            top: '', lister: '', listed: false, isSold: false,
            editorial: {description: '', highlights: []},
            images: {landing: '', interiors: [], floorPlans: [], gallery: []},
        };
        openEditor({type: 'listing', id: null}, 'Add a listing', 'Fill in the fields, upload photos, check the Customer view, then Save. "id" is lowercase letters, digits and hyphens, e.g. d10-79-hillcrest-road, and cannot be changed later. Set "listed" to true to show it publicly.', JSON.stringify(template, null, 2), false);
        say('');
    });
    $('preview-button').addEventListener('click', () => {
        let parsed;
        try { parsed = JSON.parse($('editor-text').value); } catch (error) { say(`Invalid JSON: ${error.message}`, true); return; }
        renderPreview(parsed);
        $('editor-view').hidden = true;
        $('preview-view').hidden = false;
        say('');
    });
    $('preview-back-button').addEventListener('click', () => {
        $('preview-view').hidden = true;
        $('editor-view').hidden = false;
    });
    $('trash-button').addEventListener('click', () => {
        $('list-view').hidden = true;
        $('trash-view').hidden = false;
        loadTrash().catch(error => say(error.message, true));
        say('');
    });
    $('trash-back-button').addEventListener('click', async () => {
        showList();
        await loadList().catch(error => say(error.message, true));
    });
    $('site-data-button').addEventListener('click', () => editSiteData().catch(error => say(error.message, true)));
    $('save-button').addEventListener('click', () => save().catch(error => say(error.message, true)));
    $('cancel-button').addEventListener('click', () => { showList(); say(''); });
    $('delete-button').addEventListener('click', () => {
        const editing = state.editing;
        if (!editing || !editing.id) return;
        $('delete-id').textContent = editing.id;
        $('delete-form').reset();
        $('delete-dialog').showModal();
    });
    $('delete-cancel-button').addEventListener('click', () => $('delete-dialog').close());
    $('delete-form').addEventListener('submit', async event => {
        event.preventDefault();
        const editing = state.editing;
        if (!editing || !editing.id) return;
        try {
            await api('DELETE', `/api/listings/${encodeURIComponent(editing.id)}`, {
                revision: editing.revision,
                confirmId: $('delete-confirm-id').value.trim(),
                password: $('delete-password').value,
            });
            $('delete-dialog').close();
            $('delete-form').reset();
            say('Listing deleted. You can restore it from "Recently deleted" for 30 days.');
            showList();
            await loadList();
        } catch (error) {
            $('delete-password').value = '';
            say(error.message, true);
        }
    });
    $('prev-button').addEventListener('click', () => { state.page -= 1; loadList().catch(error => say(error.message, true)); });
    $('next-button').addEventListener('click', () => { state.page += 1; loadList().catch(error => say(error.message, true)); });
    $('publish-button').addEventListener('click', async () => {
        if (!window.confirm('Rebuild and publish the public website from the current MongoDB data?')) return;
        try {
            await api('POST', '/api/publish', {});
            say('Publishing started. The public site updates when the GitHub Actions run finishes.');
        } catch (error) {
            say(error.message, true);
        }
    });

    api('GET', '/api/session').then(data => enterApp(data.username)).catch(() => showLogin());
})();
