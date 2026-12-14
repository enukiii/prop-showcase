(() => {
    const $ = id => document.getElementById(id);
    const state = {page: 1, hasNext: false, editing: null};
    const SITE_URL = 'https://ssproperty.sg';
    const MAX_EDGE = 2400;
    const apiOrigin = window.MANAGER_API_ORIGIN || window.location.origin;
    let sessionToken = null;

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
        const headers = {'Content-Type': 'application/json', 'X-Requested-With': 'manager-ui'};
        if (sessionToken) headers.Authorization = `Bearer ${sessionToken}`;
        let response;
        try {
            response = await fetch(`${apiOrigin}${path}`, {
                method,
                credentials: 'same-origin',
                headers,
                body: body === undefined ? undefined : JSON.stringify(body),
            });
        } catch (error) {
            throw new Error('Cannot reach the manager API. Check the API URL and Vercel allowed origin.');
        }
        let data = {};
        try { data = await response.json(); } catch (_) { /* non-JSON error */ }
        if (response.status === 401 && path !== '/api/login') {
            sessionToken = null;
            showLogin();
        }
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
        if (editing.type === 'listing') renderImageList();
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

    function renderImageList() {
        const container = $('image-list');
        container.replaceChildren();
        let doc;
        try {
            doc = JSON.parse($('editor-text').value);
        } catch (error) {
            container.textContent = `Fix the JSON to manage images: ${error.message}`;
            return;
        }
        const images = doc && doc.images;
        if (!images || typeof images !== 'object' || Array.isArray(images)) {
            container.textContent = 'No images in this listing.';
            return;
        }
        const categories = [['landing', 'Landing'], ['interiors', 'Interior'], ['floorPlans', 'Floor plan'], ['gallery', 'Gallery']];
        const entries = new Map();
        for (const [key, label] of categories) {
            const values = key === 'landing' ? [images[key]] : images[key] || [];
            if (!Array.isArray(values)) {
                container.textContent = `images.${key} must be a list.`;
                return;
            }
            for (const value of values) {
                if (typeof value !== 'string' || !value) continue;
                if (!entries.has(value)) entries.set(value, []);
                entries.get(value).push(label);
            }
        }
        for (const [value, labels] of entries) {
            const figure = el('figure');
            const img = el('img');
            img.src = imageUrl(images, value);
            img.alt = labels.join(', ');
            img.loading = 'lazy';
            const remove = el('button', '', 'Remove from listing');
            remove.type = 'button';
            remove.addEventListener('click', () => {
                let current;
                try { current = JSON.parse($('editor-text').value); } catch (error) {
                    say(`Invalid JSON: ${error.message}`, true);
                    return;
                }
                if (!current.images || typeof current.images !== 'object') {
                    say('The listing images changed. Refresh the image list.', true);
                    return;
                }
                if (current.images.landing === value) current.images.landing = '';
                for (const key of ['interiors', 'floorPlans', 'gallery']) {
                    if (Array.isArray(current.images[key])) current.images[key] = current.images[key].filter(item => item !== value);
                }
                $('editor-text').value = JSON.stringify(current, null, 2);
                renderImageList();
                say('Image removed from the listing. Save to MongoDB, then publish the site.');
            });
            figure.append(img, el('figcaption', '', labels.join(', ')), remove);
            container.append(figure);
        }
        if (!entries.size) container.textContent = 'No images in this listing.';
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
        $('trash-help').textContent = `Deleted listings can be restored for ${data.retentionDays} days. After that they are permanently removed; Cloudinary photos remain.`;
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
        const category = $('upload-category').value;
        if (category === 'landing' && files.length !== 1) throw new Error('Choose exactly one landing image.');
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('The listing must be a JSON object.');
        if (parsed.images !== undefined && (!parsed.images || typeof parsed.images !== 'object' || Array.isArray(parsed.images))) {
            throw new Error('The images field must be an object.');
        }
        const images = parsed.images || {};
        for (const key of ['interiors', 'floorPlans', 'gallery']) {
            if (images[key] !== undefined && !Array.isArray(images[key])) throw new Error(`images.${key} must be a list.`);
        }
        parsed.images = images;
        $('upload-panel').disabled = true;
        for (const id of ['save-button', 'cancel-button', 'delete-button', 'preview-button']) $(id).disabled = true;
        $('editor-text').readOnly = true;
        let uploaded = 0;
        try {
            const sign = await api('POST', '/api/images/sign', {listingId: parsed.id});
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
                if (typeof result.secure_url !== 'string' || !result.secure_url.startsWith('https://res.cloudinary.com/')) {
                    throw new Error(`Cloudinary returned an invalid URL for ${file.name}.`);
                }
                const url = result.secure_url.replace('/upload/', '/upload/f_auto,q_auto/');
                if (category === 'landing') {
                    if (Array.isArray(images.gallery)) images.gallery = images.gallery.filter(item => item !== images.landing);
                    images.landing = url;
                } else {
                    images[category] = [...(images[category] || []), url];
                }
                uploaded += 1;
                $('editor-text').value = JSON.stringify(parsed, null, 2);
                renderImageList();
            }
            $('upload-files').value = '';
            say(`Uploaded ${uploaded} image(s). Save to MongoDB, then publish the site.`);
        } catch (error) {
            throw new Error(`${error.message}${uploaded ? ` ${uploaded} image(s) were uploaded and added to the editor; save them before retrying the remaining files.` : ''}`);
        } finally {
            $('upload-panel').disabled = false;
            for (const id of ['save-button', 'cancel-button', 'delete-button', 'preview-button']) $(id).disabled = false;
            $('editor-text').readOnly = false;
        }
    }

    $('upload-button').addEventListener('click', () => uploadImages().catch(error => say(error.message, true)));
    $('refresh-images-button').addEventListener('click', renderImageList);
    $('login-form').addEventListener('submit', async event => {
        event.preventDefault();
        const form = event.target;
        try {
            const data = await api('POST', '/api/login', {username: form.username.value, password: form.password.value});
            if (apiOrigin !== window.location.origin && typeof data.token !== 'string') {
                throw new Error('The manager API did not return a session. Check MANAGER_ALLOWED_ORIGIN in Vercel.');
            }
            sessionToken = data.token || null;
            form.reset();
            say('');
            await enterApp(data.username);
        } catch (error) {
            say(error.message, true);
        }
    });
    $('logout-button').addEventListener('click', async () => {
        try {
            await api('POST', '/api/logout');
            sessionToken = null;
            showLogin();
            say('');
        } catch (error) {
            say(`Could not log out: ${error.message}`, true);
        }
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
        $('delete-error').textContent = '';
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
            $('delete-error').textContent = error.message;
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

    if (apiOrigin !== window.location.origin) {
        showLogin();
    } else {
        api('GET', '/api/session').then(data => enterApp(data.username)).catch(error => {
            showLogin();
            if (!error.message.includes('Authentication required')) say(error.message, true);
        });
    }
})();
