(() => {
    const $ = selector => document.querySelector(selector);
    const scriptPath = new URL($('#listing-manager-script').src).pathname;
    const basePath = scriptPath.slice(0, -'/static/listing-manager-preview.js'.length);
    const apiOrigin = window.MANAGER_API_ORIGIN || window.location.origin;
    const login = $('[data-login]');
    const setupPanel = $('[data-setup]');
    const workspace = $('[data-workspace]');
    const loading = $('[data-manager-loading]');
    const grid = $('[data-listings]');
    const search = $('[data-search]');
    const districtFilter = $('[data-district-filter]');
    const visibilityFilter = $('[data-visibility-filter]');
    const marketFilter = $('[data-market-filter]');
    const availabilityFilter = $('[data-availability-filter]');
    const dialog = $('[data-editor]');
    const form = $('[data-form]');
    const tokenStorageKey = `manager-session:${apiOrigin}`;
    let token = apiOrigin === window.location.origin ? null : sessionStorage.getItem(tokenStorageKey);
    let listings = [];
    let editing = null;
    let photos = [];
    let floorPlans = [];
    let baseline = {};
    let deleting = null;
    let referenceRevision = '';
    let referenceName = null;
    let referenceRows = [];
    let referenceDirty = false;
    let saving = false;
    let loginChallenge = null;
    let appliedFilters = {query: '', district: '', visibility: '', market: '', availability: ''};

    function say(message) {
        $('[data-message]').textContent = message;
    }

    function showLoading(message) {
        $('[data-manager-loading-message]').textContent = message;
        loading.hidden = false;
        loading.setAttribute('aria-busy', 'true');
    }

    function hideLoading() {
        loading.hidden = true;
        loading.setAttribute('aria-busy', 'false');
    }

    function text(tag, className, value) {
        const element = document.createElement(tag);
        if (className) element.className = className;
        element.textContent = value;
        return element;
    }

    async function api(method, path, body) {
        const headers = {'Content-Type': 'application/json', 'X-Requested-With': 'manager-ui'};
        if (token) headers.Authorization = `Bearer ${token}`;
        let response;
        try {
            response = await fetch(`${apiOrigin}${path}`, {
                method, headers, credentials: 'same-origin',
                body: body === undefined ? undefined : JSON.stringify(body),
            });
        } catch (error) {
            throw new Error('Cannot reach the manager API. Check the Vercel URL and allowed origin.');
        }
        const data = await response.json().catch(() => ({}));
        if (response.status === 401 && path !== '/api/login') {
            token = null;
            sessionStorage.removeItem(tokenStorageKey);
            login.hidden = false;
            workspace.hidden = true;
            setupPanel.hidden = true;
        }
        if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
        return data;
    }

    function assetUrl(images, value) {
        if (!value) return '';
        if (value.startsWith('https://')) return value;
        if (!images.folder) return '';
        const parts = value.split('/').map(encodeURIComponent).join('/');
        return `${basePath}/static/img/HousesIMG/${encodeURIComponent(images.folder)}/${parts}`;
    }

    function listingImageUrl(record) {
        const images = record.images || {};
        const first = images.landing || (images.gallery || [])[0] || (images.interiors || [])[0];
        return assetUrl(images, first);
    }

    function status(record) {
        if (record.isSold === true) return 'sold';
        return record.listed === false ? 'unlisted' : 'available';
    }

    function saleType(record) {
        if (['brand-new', 'resale', 'rent'].includes(record.listingType)) return record.listingType;
        return String(record.tag || '').trim().toLowerCase() === 'brand new' ? 'brand-new' : 'resale';
    }

    function visibility(record) {
        return record.listed === false ? 'unlisted' : 'listed';
    }

    function updateDistrictOptions(payload) {
        if (!payload || Array.isArray(payload) || typeof payload !== 'object' || !Object.keys(payload).length)
            throw new Error('District reference data is empty or invalid.');
        for (const select of [districtFilter, form.elements.district]) {
            const selected = select.value;
            while (select.options.length > 1) select.remove(1);
            for (const name of Object.keys(payload)) select.add(new Option(name, name.slice(0, 3).toUpperCase()));
            if (selected && !Array.from(select.options).some(option => option.value === selected)) select.add(new Option(selected, selected));
            select.value = selected;
        }
    }

    async function loadDistrictOptions() {
        try {
            updateDistrictOptions((await api('GET', '/api/site-data/psf_benchmarks')).payload);
            return '';
        } catch (error) {
            return `Could not load district reference data: ${error.message} Existing district options are shown; check Reference data.`;
        }
    }

    async function loadListings() {
        const result = [];
        let page = 1;
        let next;
        do {
            const data = await api('GET', `/api/listings?page=${page}`);
            result.push(...data.listings);
            next = data.hasNext;
            page += 1;
        } while (next);
        listings = result;
        renderListings();
    }

    function renderListings() {
        grid.replaceChildren();
        const {query, district, visibility: selectedVisibility, market: selectedMarket, availability: selectedAvailability} = appliedFilters;
        const matches = listings.filter(record =>
            (!district || String(record.districtCode || '').toUpperCase() === district) &&
            (!selectedVisibility || visibility(record) === selectedVisibility) &&
            (!selectedMarket || saleType(record) === selectedMarket) &&
            (!selectedAvailability || status(record) === selectedAvailability) &&
            [record.address, record.districtCode, record.propertyType, record.lister]
                .some(value => String(value || '').toLowerCase().includes(query))
        ).sort((a, b) => Number(status(a) === 'sold') - Number(status(b) === 'sold'));
        $('[data-total]').textContent = listings.length;
        $('[data-sold]').textContent = listings.filter(record => status(record) === 'sold').length;
        $('[data-available]').textContent = listings.filter(record => status(record) === 'available').length;
        $('[data-unlisted]').textContent = listings.filter(record => status(record) === 'unlisted').length;
        $('[data-count]').textContent = `${matches.length} ${matches.length === 1 ? 'listing' : 'listings'} shown`;
        $('[data-empty]').hidden = matches.length > 0;
        for (const record of matches) {
            const card = document.createElement('article');
            card.className = 'manager-card';
            const image = document.createElement('div');
            image.className = 'card-image';
            const source = listingImageUrl(record);
            if (source) {
                const img = document.createElement('img');
                img.src = source;
                img.alt = '';
                img.loading = 'lazy';
                image.append(img);
            } else image.append(text('span', 'no-photo', 'No photo'));
            const label = status(record) === 'sold' && saleType(record) === 'rent' ? 'RENTED' : status(record).toUpperCase();
            image.append(text('span', status(record) === 'sold' ? 'status sold' : 'status', label));
            const body = document.createElement('div');
            body.className = 'card-body';
            body.append(text('p', 'card-district', record.districtCode || 'DISTRICT NOT SET'));
            body.append(text('h3', '', record.address || 'Untitled listing'));
            body.append(text('p', 'card-description', [record.propertyType, record.tenure].filter(Boolean).join(' · ') || 'Property details not set'));
            body.append(text('strong', 'card-price', record.priceSgd != null ? `S$${Number(record.priceSgd).toLocaleString('en-SG')}` : record.priceText || 'Price on request'));
            const footer = document.createElement('div');
            footer.className = 'card-footer';
            footer.append(text('span', '', `Listed by ${record.lister || 'TBC'}`));
            const actions = document.createElement('div');
            const edit = text('button', 'text-button', 'Edit');
            edit.type = 'button';
            edit.addEventListener('click', () => openEditor(record.id).catch(error => say(error.message)));
            const remove = text('button', 'text-button delete-button', 'Delete');
            remove.type = 'button';
            remove.addEventListener('click', () => openDelete(record.id).catch(error => say(error.message)));
            const view = text('a', 'text-button', 'Live page');
            view.href = `${basePath}/property/${encodeURIComponent(record.id)}/`;
            view.target = '_blank';
            view.rel = 'noopener noreferrer';
            actions.append(edit, remove, view);
            footer.append(actions);
            body.append(footer);
            card.append(image, body);
            grid.append(card);
        }
    }

    const basicFields = {
        address: 'address', district: 'districtCode', type: 'propertyType', lister: 'lister',
        priceText: 'priceText', tenure: 'tenure',
        facing: 'facing', developer: 'developer',
    };
    const numericFields = {price: 'priceSgd', bedrooms: 'bedrooms', bathrooms: 'bathrooms', landSize: 'landSizeSqft', builtUp: 'builtUpSqft'};
    const storyFields = {floors: 'floors', description: 'description', highlights: 'highlights',
        schools: 'schools', transport: 'transport', videoUrl: 'videoUrl'};

    function formValues(record) {
        const editorial = record.editorial || {};
        const values = {};
        for (const [field, key] of Object.entries(basicFields)) values[field] = record[key] ?? '';
        for (const [field, key] of Object.entries(numericFields)) values[field] = record[key] ?? '';
        values.floors = editorial.floors ?? '';
        values.description = (editorial.descriptionParagraphs || []).join('\n\n') || editorial.description || '';
        values.highlights = (editorial.highlights || []).join('\n');
        values.schools = (editorial.schools || []).map(item => item.name + (item.distance ? ` (${item.distance})` : '')).join('\n');
        values.transport = (editorial.transport || []).map(item => item.destination || '').join('\n');
        values.videoUrl = editorial.videoUrl || '';
        values.status = record.isSold === true ? 'sold' : 'available';
        values.listed = String(record.listed !== false);
        values.featured = String(record.isFeatured === true);
        values.listingType = saleType(record);
        return values;
    }

    function updateStatusLabel() {
        form.elements.status.querySelector('option[value="sold"]').textContent = form.elements.listingType.value === 'rent' ? 'Rented' : 'Sold';
    }

    function makeMedia(record) {
        const images = record.images || {};
        const photoValues = [images.landing, ...(images.gallery || []), ...(images.interiors || [])].filter(Boolean);
        photos = [...new Set(photoValues)].map(value => ({value, url: assetUrl(images, value), isPdf: false}));
        floorPlans = [
            ...(images.floorPlans || []).map(value => ({value, url: assetUrl(images, value), isPdf: false})),
            ...(images.documents || []).map(value => ({value, url: assetUrl(images, value), isPdf: true})),
        ];
    }

    async function openEditor(id = null) {
        if (saving) return;
        form.reset();
        const data = id ? await api('GET', `/api/listings/${encodeURIComponent(id)}`) : {
            document: {id: '', address: '', lister: '', listed: true, isSold: false, images: {}}, revision: '',
        };
        editing = {id, document: data.document, revision: data.revision, imageTrash: data.imageTrash || [], restoredImages: []};
        baseline = formValues(data.document);
        if (!id) baseline.listingType = '';
        $('[data-form-title]').textContent = id ? 'Edit listing' : 'Add a listing';
        for (const [field, value] of Object.entries(baseline)) {
            const input = form.elements[field];
            const string = String(value);
            if (field === 'lister') input.querySelectorAll('option[data-legacy]').forEach(option => option.remove());
            if (input.tagName === 'SELECT' && string && !Array.from(input.options).some(option => option.value === string)) {
                const option = new Option(field === 'lister' ? `${string} (previous value)` : string, string);
                if (field === 'lister') {
                    option.dataset.legacy = '';
                    option.disabled = true;
                }
                input.add(option);
            }
            input.value = string;
        }
        updateStatusLabel();
        makeMedia(data.document);
        editing.photoBaseline = photos.map(item => item.value);
        editing.floorBaseline = floorPlans.map(item => item.value);
        renderMedia();
        renderImageTrash();
        $('[data-editor-message]').textContent = '';
        dialog.showModal();
    }

    function renderImageTrash() {
        const container = $('[data-image-trash]');
        container.replaceChildren();
        if (!editing.imageTrash.length) {
            container.textContent = 'No recoverable images for this listing.';
            return;
        }
        for (const media of editing.imageTrash) {
            const item = document.createElement('div');
            item.className = 'media-trash-item';
            const image = document.createElement('img');
            image.src = media.url;
            image.alt = 'Removed listing image';
            item.append(image);
            const restore = text('button', 'manager-button manager-button-secondary', 'Restore');
            restore.type = 'button';
            restore.addEventListener('click', () => {
                const photo = media.positions.find(position => position.field !== 'floorPlans');
                const floor = media.positions.find(position => position.field === 'floorPlans');
                if (photo) {
                    const index = photo.field === 'landing' ? 0 : Math.min(photo.index, photos.length);
                    photos.splice(index, 0, {value: media.url, url: media.url, isPdf: false});
                }
                if (floor) floorPlans.splice(Math.min(floor.index, floorPlans.length), 0, {value: media.url, url: media.url, isPdf: false});
                editing.restoredImages.push(media);
                editing.imageTrash = editing.imageTrash.filter(entry => entry.id !== media.id);
                renderMedia();
                renderImageTrash();
            });
            item.append(restore, text('small', '', `Recoverable until ${new Date(media.expiresAt).toLocaleDateString()}`));
            container.append(item);
        }
    }

    function renderMedia() {
        for (const [items, container, isPhoto] of [
            [photos, $('[data-photos]'), true], [floorPlans, $('[data-floor-plans]'), false],
        ]) {
            container.replaceChildren();
            items.forEach((media, index) => {
                const item = document.createElement('div');
                item.className = 'media-item';
                const preview = document.createElement('div');
                preview.className = 'media-preview';
                if (media.isPdf) {
                    const link = text('a', 'media-document', 'Open PDF');
                    link.href = media.url;
                    link.target = '_blank';
                    link.rel = 'noopener noreferrer';
                    preview.append(link);
                } else {
                    const img = document.createElement('img');
                    img.src = media.url;
                    img.alt = `${isPhoto ? 'Property photo' : 'Floor plan'} ${index + 1}`;
                    preview.append(img);
                }
                if (isPhoto && index === 0) preview.append(text('span', 'media-main', 'COVER PHOTO'));
                item.append(preview);
                const controls = document.createElement('div');
                controls.className = 'media-controls';
                controls.append(text('span', 'media-number', `${isPhoto ? 'Photo' : 'Plan'} ${String(index + 1).padStart(2, '0')}`));
                for (const delta of [-1, 1]) {
                    const button = text('button', '', delta < 0 ? '←' : '→');
                    button.type = 'button';
                    button.setAttribute('aria-label', `Move ${delta < 0 ? 'left' : 'right'} ${isPhoto ? 'photo' : 'floor plan'} ${index + 1}`);
                    button.title = delta < 0 ? 'Move earlier' : 'Move later';
                    button.disabled = index + delta < 0 || index + delta >= items.length;
                    button.addEventListener('click', () => {
                        [items[index], items[index + delta]] = [items[index + delta], items[index]];
                        renderMedia();
                    });
                    controls.append(button);
                }
                const remove = text('button', '', '×');
                remove.type = 'button';
                remove.setAttribute('aria-label', `Remove ${isPhoto ? 'photo' : 'floor plan'} ${index + 1}`);
                remove.title = 'Remove';
                remove.addEventListener('click', () => {
                    if (media.file) URL.revokeObjectURL(media.url);
                    items.splice(index, 1);
                    renderMedia();
                });
                controls.append(remove);
                item.append(controls);
                container.append(item);
            });
        }
    }

    function currentValues() {
        const values = {};
        for (const field of [...Object.keys(basicFields), ...Object.keys(numericFields), ...Object.keys(storyFields), 'status', 'listed', 'featured', 'listingType']) {
            values[field] = form.elements[field].value.trim();
        }
        return values;
    }

    function buildDocument() {
        const record = structuredClone(editing.document);
        const values = currentValues();
        if (!editing.id) {
            const slug = `${values.district}-${values.address}`.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 120).replace(/-$/, '');
            if (!slug) throw new Error('Enter an address and district to create an ID.');
            record.id = slug;
        }
        for (const [field, key] of Object.entries(basicFields)) {
            if (!editing.id || values[field] !== String(baseline[field])) record[key] = values[field];
        }
        for (const [field, key] of Object.entries(numericFields)) {
            if (!editing.id || values[field] !== String(baseline[field])) record[key] = values[field] === '' ? null : Number(values[field]);
        }
        if (!editing.id || values.listed !== String(baseline.listed)) record.listed = values.listed === 'true';
        if (!editing.id || values.featured !== String(baseline.featured)) record.isFeatured = values.featured === 'true';
        if (!editing.id || values.listingType !== String(baseline.listingType)) record.listingType = values.listingType;
        if (!editing.id || values.status !== String(baseline.status)) record.isSold = values.status === 'sold';
        const editorial = record.editorial || {};
        for (const [field, key] of Object.entries(storyFields)) {
            if (editing.id && values[field] === String(baseline[field])) continue;
            const value = values[field];
            if (field === 'description') {
                editorial.description = value;
                editorial.descriptionParagraphs = value ? value.split(/\n\s*\n/) : [];
            } else if (field === 'highlights') {
                editorial.highlights = value.split('\n').map(line => line.trim()).filter(Boolean);
            } else if (field === 'schools' || field === 'transport') {
                const nameKey = field === 'schools' ? 'name' : 'destination';
                const existing = editorial[field] || [];
                editorial[field] = value.split('\n').map(line => line.trim()).filter(Boolean).map(line => {
                    if (field === 'schools') {
                        const match = line.match(/^(.*?)\s+\(([^()]*)\)$/);
                        const name = match ? match[1] : line;
                        const old = existing.find(item => item.name === name);
                        const school = {...old, name};
                        if (match) school.distance = match[2];
                        else delete school.distance;
                        return school;
                    }
                    return existing.find(item => item[nameKey] === line) || {[nameKey]: line};
                });
            } else editorial[key] = value;
        }
        if (values.type !== String(baseline.type) && editorial.propertyType) editorial.propertyType = values.type;
        record.editorial = editorial;
        const images = record.images || {};
        const valuesOf = items => items.map(item => item.value);
        const photoValues = valuesOf(photos);
        if (!editing.id || JSON.stringify(photoValues) !== JSON.stringify(editing.photoBaseline)) {
            images.landing = photoValues[0] || '';
            images.gallery = photoValues;
            images.interiors = (images.interiors || []).filter(value => photoValues.includes(value) && value !== images.landing);
            for (const media of editing.restoredImages) {
                const position = media.positions.find(item => item.field === 'interiors');
                if (position && photoValues.includes(media.url) && !images.interiors.includes(media.url)) {
                    images.interiors.splice(Math.min(position.index, images.interiors.length), 0, media.url);
                }
            }
        }
        if (!editing.id || JSON.stringify(valuesOf(floorPlans)) !== JSON.stringify(editing.floorBaseline)) {
            images.floorPlans = valuesOf(floorPlans.filter(item => !item.isPdf));
            images.documents = valuesOf(floorPlans.filter(item => item.isPdf));
        }
        record.images = images;
        return record;
    }

    async function uploadPending(id) {
        const pending = [...photos, ...floorPlans].filter(item => item.file);
        if (!pending.length) return;
        const sign = await api('POST', '/api/images/sign', {listingId: id});
        for (const [index, item] of pending.entries()) {
            $('[data-editor-message]').textContent = `Uploading image ${index + 1} of ${pending.length}...`;
            const file = await prepareImage(item.file);
            if (file.size > 10 * 1024 * 1024) throw new Error(`${item.file.name} exceeds 10 MB.`);
            const data = new FormData();
            data.append('file', file);
            data.append('api_key', sign.apiKey);
            for (const key of ['timestamp', 'signature', 'folder', 'allowed_formats']) data.append(key, sign[key]);
            const response = await fetch(`https://api.cloudinary.com/v1_1/${encodeURIComponent(sign.cloudName)}/image/upload`, {method: 'POST', body: data});
            const result = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(`Upload failed for ${item.file.name}: ${(result.error && result.error.message) || response.status}`);
            if (typeof result.secure_url !== 'string' || !result.secure_url.startsWith('https://res.cloudinary.com/')) throw new Error('Cloudinary returned an invalid image URL.');
            URL.revokeObjectURL(item.url);
            item.value = result.secure_url.replace('/upload/', '/upload/f_auto,q_auto/');
            item.url = item.value;
            delete item.file;
        }
    }

    async function prepareImage(file) {
        if (file.type === 'image/gif') return file;
        let bitmap;
        if (typeof createImageBitmap === 'function') {
            try {
                bitmap = await createImageBitmap(file);
            } catch (error) {
                console.warn(`Could not decode ${file.name} with createImageBitmap; trying the browser image decoder.`);
            }
        }
        if (!bitmap) {
            const url = URL.createObjectURL(file);
            try {
                bitmap = await new Promise((resolve, reject) => {
                    const image = new Image();
                    image.onload = () => resolve(image);
                    image.onerror = () => reject(new Error('Image decoder failed.'));
                    image.src = url;
                });
            } catch (error) {
                const supported = /^(image\/(jpeg|png|webp|gif))$/i.test(file.type)
                    || (!file.type && /\.(jpe?g|png|webp|gif)$/i.test(file.name));
                if (!supported || file.size > 10 * 1024 * 1024) {
                    throw new Error(`Could not read ${file.name}. Use a valid JPG, PNG, WebP or GIF under 10 MB.`);
                }
                $('[data-editor-message]').textContent = `Could not optimize ${file.name}; uploading the original for validation.`;
                return file;
            } finally {
                URL.revokeObjectURL(url);
            }
        }
        try {
            const scale = Math.min(1, 2400 / Math.max(bitmap.width, bitmap.height));
            if (scale === 1 && file.size <= 2 * 1024 * 1024) return file;
            const canvas = document.createElement('canvas');
            canvas.width = Math.round(bitmap.width * scale);
            canvas.height = Math.round(bitmap.height * scale);
            const context = canvas.getContext('2d');
            if (!context) throw new Error('Cannot resize this image.');
            context.fillStyle = '#fff';
            context.fillRect(0, 0, canvas.width, canvas.height);
            context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
            const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
            return blob && blob.size < file.size
                ? new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg', {type: 'image/jpeg'})
                : file;
        } finally {
            if (typeof bitmap.close === 'function') bitmap.close();
        }
    }

    async function saveListing() {
        const draft = buildDocument();
        saving = true;
        form.querySelectorAll('button, input, select, textarea').forEach(element => { element.disabled = true; });
        try {
            await uploadPending(draft.id);
            const savedDocument = buildDocument();
            if (editing.id) {
                await api('PUT', `/api/listings/${encodeURIComponent(editing.id)}`, {
                    document: savedDocument, revision: editing.revision,
                });
            } else await api('POST', '/api/listings', {document: savedDocument});
            const index = listings.findIndex(record => record.id === savedDocument.id);
            if (index < 0) listings.push(savedDocument);
            else listings[index] = savedDocument;
            dialog.close();
            say('Saved to MongoDB. Public pages use the latest data.');
            renderListings();
        } finally {
            saving = false;
            form.querySelectorAll('button, input, select, textarea').forEach(element => { element.disabled = false; });
            renderMedia();
        }
    }

    async function openDelete(id) {
        const data = await api('GET', `/api/listings/${encodeURIComponent(id)}`);
        deleting = {id, revision: data.revision};
        $('[data-delete-form]').reset();
        $('[data-delete-id]').textContent = id;
        $('[data-delete-error]').textContent = '';
        $('[data-delete-dialog]').showModal();
    }

    async function loadTrash() {
        const data = await api('GET', '/api/trash');
        const container = $('[data-trash-list]');
        container.replaceChildren();
        if (!data.items.length) container.append(text('p', 'trash-empty', 'No recoverable listings.'));
        for (const item of data.items) {
            const row = document.createElement('article');
            row.className = 'trash-item';
            const image = document.createElement('div');
            image.className = 'trash-image';
            const source = listingImageUrl(item);
            const showNoPhoto = () => image.replaceChildren(text('span', 'no-photo', 'No photo'));
            if (source) {
                const img = document.createElement('img');
                img.src = source;
                img.alt = '';
                img.loading = 'lazy';
                img.addEventListener('error', showNoPhoto, {once: true});
                image.append(img);
            } else showNoPhoto();
            const details = document.createElement('div');
            details.className = 'trash-details';
            details.append(text('h3', '', item.address || item.id));
            details.append(text('p', 'trash-id', `ID: ${item.id}`));
            details.append(text('p', 'trash-expiry', `${item.daysLeft} ${item.daysLeft === 1 ? 'day' : 'days'} left to restore`));
            const restore = text('button', 'manager-button manager-button-secondary', 'Restore');
            restore.type = 'button';
            restore.setAttribute('aria-label', `Restore ${item.address || item.id}`);
            restore.addEventListener('click', async () => {
                restore.disabled = true;
                $('[data-trash-error]').textContent = '';
                try {
                    await api('POST', `/api/trash/${encodeURIComponent(item.id)}/restore`, {});
                    await loadTrash();
                    await loadListings();
                    say('Listing restored. Public pages use the latest data.');
                } catch (error) {
                    $('[data-trash-error]').textContent = error.message;
                    restore.disabled = false;
                }
            });
            row.append(image, details, restore);
            container.append(row);
        }
    }

    async function loadReference() {
        const ref = $('[data-reference-form]');
        const name = ref.elements.dataset.value;
        referenceName = null;
        ref.querySelector('button[type="submit"]').disabled = true;
        $('[data-reference-add]').disabled = true;
        $('[data-reference-head]').replaceChildren();
        $('[data-reference-rows]').replaceChildren();
        const data = await api('GET', `/api/site-data/${encodeURIComponent(name)}`);
        if (ref.elements.dataset.value !== name) return;
        if (name === 'schools' && Array.isArray(data.payload) && data.payload.every(item => typeof item === 'string')) {
            referenceRows = data.payload.map(name => ({name}));
        } else if (name === 'mrt_lines' && Array.isArray(data.payload) && data.payload.every(item =>
            item && typeof item === 'object' && typeof item.code === 'string' && typeof item.name === 'string' &&
            typeof item.color === 'string' && Array.isArray(item.stations) && item.stations.every(station => typeof station === 'string'))) {
            referenceRows = data.payload.map(item => ({...item, stations: item.stations.join('\n')}));
        } else if (name === 'psf_benchmarks' && data.payload && !Array.isArray(data.payload) && typeof data.payload === 'object' &&
            Object.values(data.payload).every(item => item && !Array.isArray(item) && typeof item === 'object' &&
                ['landed', 'condo', 'hdb'].every(key => typeof item[key] === 'number'))) {
            referenceRows = Object.entries(data.payload).map(([district, values]) => ({...values, district}));
        } else throw new Error('This data set has an unsupported format. No data was changed.');
        referenceName = name;
        referenceRevision = data.revision;
        referenceDirty = false;
        renderReference();
        ref.querySelector('button[type="submit"]').disabled = false;
        $('[data-reference-add]').disabled = false;
        $('[data-reference-error]').textContent = '';
    }

    function renderReference() {
        const fields = referenceName === 'schools' ? [['name', 'School name']] :
            referenceName === 'mrt_lines' ? [['code', 'Code'], ['name', 'Line name'], ['color', 'Colour'], ['stations', 'Stations (one per line)']] :
                [['district', 'District code and name'], ['landed', 'Landed PSF'], ['condo', 'Condo PSF'], ['hdb', 'HDB PSF']];
        const head = document.createElement('tr');
        for (const [, label] of fields) head.append(text('th', '', label));
        head.append(text('th', '', 'Action'));
        $('[data-reference-head]').replaceChildren(head);
        const body = $('[data-reference-rows]');
        body.replaceChildren();
        referenceRows.forEach((row, index) => {
            const tr = document.createElement('tr');
            for (const [field, label] of fields) {
                const td = document.createElement('td');
                const input = document.createElement(field === 'stations' ? 'textarea' : 'input');
                if (field === 'stations') input.rows = 3;
                if (['landed', 'condo', 'hdb'].includes(field)) { input.type = 'number'; input.min = '0'; input.step = 'any'; }
                input.value = row[field] ?? '';
                input.setAttribute('aria-label', `${label}, row ${index + 1}`);
                input.addEventListener('input', () => { row[field] = input.value; referenceDirty = true; });
                td.append(input);
                tr.append(td);
            }
            const td = document.createElement('td');
            const remove = text('button', 'manager-button manager-button-secondary', 'Delete');
            remove.type = 'button';
            remove.setAttribute('aria-label', `Delete row ${index + 1}`);
            remove.addEventListener('click', () => { referenceRows.splice(index, 1); referenceDirty = true; renderReference(); });
            td.append(remove);
            tr.append(td);
            body.append(tr);
        });
    }

    function referencePayload() {
        if (referenceName === 'schools') {
            const names = referenceRows.map(row => row.name.trim());
            if (names.some(name => !name)) throw new Error('Enter a name for every school.');
            return names;
        }
        if (referenceName === 'mrt_lines') return referenceRows.map(row => {
            const stations = row.stations.split('\n').map(value => value.trim()).filter(Boolean);
            if (!row.code.trim() || !row.name.trim() || !/^#[0-9a-f]{6}$/i.test(row.color.trim()) || !stations.length)
                throw new Error('Each MRT line needs a code, name, hex colour and at least one station.');
            return {...row, code: row.code.trim(), name: row.name.trim(), color: row.color.trim(), stations};
        });
        const result = {};
        const codes = new Set();
        for (const row of referenceRows) {
            const input = String(row.district || '').trim();
            const district = input.slice(0, 3).toUpperCase() + input.slice(3);
            if (!/^D\d{2}\s+\S/.test(district) || codes.has(district.slice(0, 3)))
                throw new Error('Each district needs a unique code and name, e.g. D01 Raffles Place.');
            const values = {...row};
            delete values.district;
            for (const field of ['landed', 'condo', 'hdb']) {
                if (String(values[field] ?? '').trim() === '' || !Number.isFinite(Number(values[field])) || Number(values[field]) < 0)
                    throw new Error('Enter non-negative PSF values for each district.');
                values[field] = Number(values[field]);
            }
            codes.add(district.slice(0, 3));
            result[district] = values;
        }
        if (!Object.keys(result).length) throw new Error('At least one district is required.');
        return result;
    }

    function showSetup(stage) {
        login.hidden = true;
        workspace.hidden = true;
        setupPanel.hidden = false;
        $('[data-setup-password]').hidden = stage !== 'password';
        $('[data-setup-email]').hidden = stage !== 'email';
        $('[data-setup-code]').hidden = true;
        $('[data-setup-intro]').textContent = stage === 'password'
            ? 'For your security, replace the default password before continuing.'
            : 'Verify an email address to finish setting up your account.';
    }

    async function finishSetup() {
        setupPanel.hidden = true;
        showLoading('Loading your listings...');
        try {
            const districtWarning = await loadDistrictOptions();
            await loadListings();
            workspace.hidden = false;
            say(districtWarning);
        } catch (error) {
            login.hidden = false;
            throw error;
        } finally { hideLoading(); }
    }

    function setupHandler(handler) {
        return async event => {
            event.preventDefault();
            say('');
            const submit = event.target.querySelector('[type=submit]');
            submit.disabled = true;
            try { await handler(event.target); } catch (error) { say(error.message); } finally { submit.disabled = false; }
        };
    }

    $('[data-setup-password]').addEventListener('submit', setupHandler(async formElement => {
        const {current, password, confirm} = formElement.elements;
        if (password.value !== confirm.value) throw new Error('The new passwords do not match.');
        const data = await api('POST', '/api/account/password', {current_password: current.value, new_password: password.value});
        if (apiOrigin !== window.location.origin && typeof data.token !== 'string') throw new Error('Check MANAGER_ALLOWED_ORIGIN in Vercel.');
        token = data.token || null;
        if (token) sessionStorage.setItem(tokenStorageKey, token);
        formElement.reset();
        if (data.setup) showSetup(data.setup);
        else await finishSetup();
    }));
    $('[data-setup-email]').addEventListener('submit', setupHandler(async formElement => {
        const data = await api('POST', '/api/account/email', {email: formElement.elements.email.value});
        formElement.hidden = true;
        $('[data-setup-code-note]').textContent = `We sent a 6-digit code to ${data.email}. It expires in 10 minutes.`;
        $('[data-setup-code]').hidden = false;
    }));
    $('[data-setup-code]').addEventListener('submit', setupHandler(async formElement => {
        const data = await api('POST', '/api/account/email/verify', {code: formElement.elements.code.value});
        if (apiOrigin !== window.location.origin && typeof data.token !== 'string') throw new Error('Check MANAGER_ALLOWED_ORIGIN in Vercel.');
        token = data.token || null;
        if (token) sessionStorage.setItem(tokenStorageKey, token);
        formElement.reset();
        formElement.hidden = true;
        await finishSetup();
    }));
    $('[data-setup-resend]').addEventListener('click', () => {
        $('[data-setup-code]').hidden = true;
        $('[data-setup-email]').hidden = false;
    });
    $('[data-setup-logout]').addEventListener('click', async () => {
        try {
            await api('POST', '/api/logout');
            token = null;
            sessionStorage.removeItem(tokenStorageKey);
            setupPanel.hidden = true;
            login.hidden = false;
            say('');
        } catch (error) { say(error.message); }
    });

    $('[data-login-form]').addEventListener('submit', async event => {
        event.preventDefault();
        say('');
        login.hidden = true;
        workspace.hidden = true;
        showLoading('Signing in and loading your listings...');
        try {
            const data = await api('POST', '/api/login', {username: event.target.username.value, password: event.target.password.value});
            if (data.two_factor_required) {
                loginChallenge = data.challenge;
                event.target.reset();
                event.target.hidden = true;
                $('[data-login-code]').hidden = false;
                login.hidden = false;
                $('[data-login-code]').elements.code.focus();
                return;
            }
            if (apiOrigin !== window.location.origin && typeof data.token !== 'string') throw new Error('Check MANAGER_ALLOWED_ORIGIN in Vercel.');
            token = data.token || null;
            if (token) sessionStorage.setItem(tokenStorageKey, token);
            else sessionStorage.removeItem(tokenStorageKey);
            event.target.reset();
            if (data.setup) { showSetup(data.setup); return; }
            const districtWarning = await loadDistrictOptions();
            await loadListings();
            workspace.hidden = false;
            say(districtWarning);
        } catch (error) {
            login.hidden = false;
            workspace.hidden = true;
            say(error.message);
        } finally { hideLoading(); }
    });
    $('[data-login-code]').addEventListener('submit', setupHandler(async formElement => {
        const data = await api('POST', '/api/login/verify', {challenge: loginChallenge, code: formElement.elements.code.value});
        if (apiOrigin !== window.location.origin && typeof data.token !== 'string') throw new Error('Check MANAGER_ALLOWED_ORIGIN in Vercel.');
        token = data.token || null;
        if (token) sessionStorage.setItem(tokenStorageKey, token);
        else sessionStorage.removeItem(tokenStorageKey);
        loginChallenge = null;
        formElement.reset();
        formElement.hidden = true;
        $('[data-login-form]').hidden = false;
        login.hidden = true;
        if (data.setup) showSetup(data.setup);
        else await finishSetup();
    }));
    $('[data-login-code-cancel]').addEventListener('click', () => {
        loginChallenge = null;
        $('[data-login-code]').reset();
        $('[data-login-code]').hidden = true;
        $('[data-login-form]').hidden = false;
        say('');
    });
    $('[data-logout]').addEventListener('click', async () => {
        try {
            await api('POST', '/api/logout');
            token = null;
            sessionStorage.removeItem(tokenStorageKey);
            listings = [];
            workspace.hidden = true;
            login.hidden = false;
            say('');
        } catch (error) { say(error.message); }
    });
    $('[data-new-listing]').addEventListener('click', () => openEditor().catch(error => say(error.message)));
    $('[data-filter-form]').addEventListener('submit', event => {
        event.preventDefault();
        appliedFilters = {query: search.value.trim().toLowerCase(), district: districtFilter.value,
            visibility: visibilityFilter.value, market: marketFilter.value, availability: availabilityFilter.value};
        renderListings();
    });
    form.elements.listingType.addEventListener('change', updateStatusLabel);
    document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => { if (!saving) dialog.close(); }));
    for (const [name, items] of [['photos', () => photos], ['floorPlans', () => floorPlans]]) {
        form.elements[name].addEventListener('change', event => {
            for (const file of event.target.files) items().push({file, url: URL.createObjectURL(file), isPdf: false});
            event.target.value = '';
            renderMedia();
        });
    }
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (!saving) saveListing().catch(error => { $('[data-editor-message]').textContent = `${error.message} Successfully uploaded images remain in the editor for retry.`; });
    });
    $('[data-customer-view]').addEventListener('click', () => {
        const values = currentValues();
        const content = $('[data-customer-content]');
        content.replaceChildren();
        if (photos.length) {
            const img = document.createElement('img');
            img.src = photos[0].url;
            img.alt = 'Main property photo';
            img.className = 'customer-preview-cover';
            content.append(img);
        }
        content.append(text('p', 'customer-preview-district', values.district || 'District not set'));
        content.append(text('h3', '', values.address || 'Property name'));
        content.append(text('p', '', [values.type, values.tenure].filter(Boolean).join(' · ')));
        content.append(text('strong', 'customer-preview-price', values.price ? `S$${Number(values.price).toLocaleString('en-SG')}` : values.priceText || 'Price on request'));
        const facts = document.createElement('dl');
        facts.className = 'customer-preview-facts';
        for (const [label, value] of [['Bedrooms', values.bedrooms], ['Bathrooms', values.bathrooms],
            ['Land size', values.landSize && `${values.landSize} sq ft`], ['Built-up', values.builtUp && `${values.builtUp} sq ft`],
            ['Facing', values.facing], ['Storeys', values.floors]]) {
            if (!value) continue;
            const item = document.createElement('div');
            item.append(text('dt', '', label), text('dd', '', value));
            facts.append(item);
        }
        if (facts.childElementCount) content.append(facts);
        for (const [heading, value] of [['About this property', values.description], ['Highlights', values.highlights],
            ['Nearby schools', values.schools], ['Nearby transport', values.transport]]) {
            if (value) content.append(text('h4', '', heading), text('p', 'customer-preview-copy', value));
        }
        if (photos.length > 1) {
            content.append(text('h4', '', 'Property photos'));
            const gallery = document.createElement('div');
            gallery.className = 'customer-preview-gallery';
            for (const [index, item] of photos.slice(1).entries()) {
                const img = document.createElement('img');
                img.src = item.url;
                img.alt = `Property photo ${index + 2}`;
                gallery.append(img);
            }
            content.append(gallery);
        }
        if (floorPlans.length) content.append(text('h4', '', 'Floor plans'));
        for (const [index, item] of floorPlans.entries()) {
            if (item.isPdf) {
                const link = text('a', 'text-button', `Open floor plan ${index + 1}`);
                link.href = item.url;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                content.append(link);
            } else {
                const img = document.createElement('img');
                img.src = item.url;
                img.alt = `Floor plan ${index + 1}`;
                img.className = 'customer-preview-plan';
                content.append(img);
            }
        }
        $('[data-customer-dialog]').showModal();
    });
    $('[data-customer-close]').addEventListener('click', () => $('[data-customer-dialog]').close());
    $('[data-delete-cancel]').addEventListener('click', () => $('[data-delete-dialog]').close());
    $('[data-delete-form]').addEventListener('submit', async event => {
        event.preventDefault();
        try {
            await api('DELETE', `/api/listings/${encodeURIComponent(deleting.id)}`, {
                revision: deleting.revision, confirmId: event.target.confirmId.value, password: event.target.password.value,
            });
            listings = listings.filter(record => record.id !== deleting.id);
            renderListings();
            event.target.reset();
            $('[data-delete-dialog]').close();
            say('Listing deleted. Restore it within 30 days.');
        } catch (error) { event.target.password.value = ''; $('[data-delete-error]').textContent = error.message; }
    });
    $('[data-trash-open]').addEventListener('click', () => {
        $('[data-trash-error]').textContent = '';
        $('[data-trash-list]').replaceChildren(text('p', 'trash-empty', 'Loading deleted listings...'));
        $('[data-trash-dialog]').showModal();
        loadTrash().catch(error => {
            $('[data-trash-list]').replaceChildren();
            $('[data-trash-error]').textContent = error.message;
        });
    });
    document.querySelectorAll('[data-trash-close]').forEach(button => button.addEventListener('click', () => $('[data-trash-dialog]').close()));
    $('[data-reference-open]').addEventListener('click', () => {
        $('[data-reference-dialog]').showModal();
        loadReference().catch(error => { $('[data-reference-error]').textContent = error.message; });
    });
    $('[data-reference-form]').elements.dataset.addEventListener('change', event => {
        if (referenceDirty && !window.confirm('Discard unsaved reference data changes?')) { event.target.value = referenceName; return; }
        loadReference().catch(error => { $('[data-reference-error]').textContent = error.message; });
    });
    $('[data-reference-add]').addEventListener('click', () => {
        referenceRows.push(referenceName === 'schools' ? {name: ''} : referenceName === 'mrt_lines' ?
            {code: '', name: '', color: '#000000', stations: ''} : {district: '', landed: '', condo: '', hdb: ''});
        referenceDirty = true;
        renderReference();
    });
    $('[data-reference-close]').addEventListener('click', () => {
        if (!referenceDirty || window.confirm('Discard unsaved reference data changes?')) $('[data-reference-dialog]').close();
    });
    $('[data-reference-dialog]').addEventListener('cancel', event => {
        if (referenceDirty && !window.confirm('Discard unsaved reference data changes?')) event.preventDefault();
    });
    $('[data-reference-form]').addEventListener('submit', async event => {
        event.preventDefault();
        try {
            if (referenceName !== event.target.elements.dataset.value) throw new Error('Load the selected data set before saving.');
            const payload = referencePayload();
            await api('PUT', `/api/site-data/${encodeURIComponent(event.target.elements.dataset.value)}`, {payload, revision: referenceRevision});
            if (referenceName === 'psf_benchmarks') updateDistrictOptions(payload);
            referenceDirty = false;
            $('[data-reference-dialog]').close();
            say('Reference data saved. Public pages use the latest data.');
        } catch (error) { $('[data-reference-error]').textContent = error.message; }
    });
    async function restoreWorkspace() {
        if (apiOrigin !== window.location.origin && !token) {
            hideLoading();
            login.hidden = false;
            return;
        }
        showLoading('Checking your secure session and loading listings...');
        try {
            const session = await api('GET', '/api/session');
            if (session.setup) { showSetup(session.setup); return; }
            const districtWarning = await loadDistrictOptions();
            await loadListings();
            login.hidden = true;
            workspace.hidden = false;
            say(districtWarning);
        } catch (error) {
            login.hidden = false;
            workspace.hidden = true;
            if (!error.message.includes('Authentication required')) say(error.message);
        } finally { hideLoading(); }
    }
    restoreWorkspace();
})();
