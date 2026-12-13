(() => {
    const listings = JSON.parse(document.querySelector('#preview-listings').textContent);
    const scriptPath = new URL(document.querySelector('#listing-manager-script').src).pathname;
    const basePath = scriptPath.slice(0, -'/static/listing-manager-preview.js'.length);
    const assetUrl = url => url.startsWith('/static/') ? basePath + url : url;
    for (const listing of listings) {
        listing.photos = listing.photos.map(assetUrl);
        listing.floorPlans = listing.floorPlans.map(plan => ({...plan, url: assetUrl(plan.url)}));
    }
    const grid = document.querySelector('[data-listings]');
    const search = document.querySelector('[data-search]');
    const dialog = document.querySelector('[data-editor]');
    const form = document.querySelector('[data-form]');
    const title = document.querySelector('[data-form-title]');
    let editingIndex = null;
    let photos = [];
    let floorPlans = [];

    const text = (tag, className, value) => {
        const element = document.createElement(tag);
        if (className) element.className = className;
        element.textContent = value;
        return element;
    };

    function renderListings() {
        grid.replaceChildren();
        const query = search.value.trim().toLowerCase();
        const matches = listings.map((listing, index) => ({listing, index})).filter(({listing}) =>
            [listing.address, listing.district, listing.type, listing.lister].some(value =>
                String(value || '').toLowerCase().includes(query)
            )
        ).sort((a, b) => Number(a.listing.status === 'sold') - Number(b.listing.status === 'sold'));
        document.querySelector('[data-total]').textContent = listings.length;
        document.querySelector('[data-sold]').textContent = listings.filter(listing => listing.status === 'sold').length;
        document.querySelector('[data-available]').textContent = listings.filter(listing => listing.status === 'available').length;
        document.querySelector('[data-unknown]').textContent = listings.filter(listing => listing.status === 'unknown').length;
        document.querySelector('[data-count]').textContent = `${matches.length} ${matches.length === 1 ? 'listing' : 'listings'} shown`;
        document.querySelector('[data-empty]').hidden = matches.length > 0;
        for (const {listing, index} of matches) {
            const card = document.createElement('article');
            card.className = 'manager-card';
            const image = document.createElement('div');
            image.className = 'card-image';
            if (listing.photos.length) {
                const img = document.createElement('img');
                img.src = listing.photos[0];
                img.alt = '';
                img.loading = 'lazy';
                image.append(img);
            } else {
                image.append(text('span', 'no-photo', 'No photo'));
            }
            const status = listing.status === 'sold' ? 'SOLD' : listing.status === 'available' ? 'AVAILABLE' : 'STATUS NOT SET';
            image.append(text('span', listing.status === 'sold' ? 'status sold' : 'status', status));
            const body = document.createElement('div');
            body.className = 'card-body';
            body.append(text('p', 'card-district', listing.district || 'DISTRICT NOT SET'));
            const name = text('h3', '', listing.address || 'Untitled listing');
            name.title = name.textContent;
            body.append(name);
            const description = text('p', 'card-description', [listing.type, listing.tenure].filter(Boolean).join(' · ') || 'Property details not set');
            description.title = description.textContent;
            body.append(description);
            const price = listing.price != null && listing.price !== ''
                ? `S$${Number(listing.price).toLocaleString('en-SG')}`
                : listing.priceText || 'Price on request';
            body.append(text('strong', 'card-price', price));
            const footer = document.createElement('div');
            footer.className = 'card-footer';
            const agent = text('span', '', `Listed by ${listing.lister || 'Unassigned'}`);
            agent.title = agent.textContent;
            footer.append(agent);
            const actions = document.createElement('div');
            const edit = text('button', 'text-button', 'Edit');
            edit.type = 'button';
            edit.addEventListener('click', () => openEditor(index));
            const remove = text('button', 'text-button delete-button', 'Delete');
            remove.type = 'button';
            remove.addEventListener('click', () => {
                if (!window.confirm(`Remove "${listing.address}" from this preview? The actual listing will not be deleted.`)) return;
                listings.splice(index, 1);
                renderListings();
            });
            actions.append(edit, remove);
            footer.append(actions);
            body.append(footer);
            card.append(image, body);
            grid.append(card);
        }
    }

    function renderMedia(items, container, mainPhoto) {
        container.replaceChildren();
        items.forEach((media, index) => {
            const item = document.createElement('div');
            item.className = 'media-item';
            if (!mainPhoto && media.isPdf) {
                const link = text('a', 'media-document', 'Open PDF');
                link.href = media.url;
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                item.append(link);
            } else {
                const img = document.createElement('img');
                img.src = mainPhoto ? media : media.url;
                img.alt = mainPhoto ? `Property photo ${index + 1}` : `Floor plan ${index + 1}`;
                item.append(img);
            }
            if (mainPhoto && index === 0) item.append(text('span', 'media-main', 'MAIN'));
            const controls = document.createElement('div');
            controls.className = 'media-controls';
            for (const [label, delta] of [['Move left', -1], ['Move right', 1]]) {
                const button = text('button', '', delta < 0 ? '←' : '→');
                button.type = 'button';
                button.setAttribute('aria-label', `${label} ${mainPhoto ? 'photo' : 'floor plan'} ${index + 1}`);
                button.disabled = index + delta < 0 || index + delta >= items.length;
                button.addEventListener('click', () => {
                    [items[index], items[index + delta]] = [items[index + delta], items[index]];
                    renderMedia(items, container, mainPhoto);
                });
                controls.append(button);
            }
            const remove = text('button', '', '×');
            remove.type = 'button';
            remove.setAttribute('aria-label', `Remove ${mainPhoto ? 'photo' : 'floor plan'} ${index + 1}`);
            remove.addEventListener('click', () => {
                items.splice(index, 1);
                renderMedia(items, container, mainPhoto);
            });
            controls.append(remove);
            item.append(controls);
            container.append(item);
        });
    }

    function openEditor(index = null) {
        editingIndex = index;
        form.reset();
        const listing = index === null ? {lister: 'Gary', status: 'available', photos: [], floorPlans: []} : listings[index];
        title.textContent = index === null ? 'Add a listing' : 'Edit listing';
        for (const field of ['address', 'district', 'type', 'lister', 'price', 'priceText', 'tenure', 'bedrooms', 'bathrooms', 'landSize', 'builtUp', 'condition', 'top', 'facing', 'developer', 'floors', 'description', 'highlights', 'schools', 'transport', 'floorPlanDescription', 'videoUrl']) {
            const input = form.elements[field];
            const value = listing[field] == null ? '' : String(listing[field]);
            if (input.tagName === 'SELECT' && value && !Array.from(input.options).some(option => option.value === value)) {
                input.add(new Option(value, value));
            }
            input.value = value;
        }
        form.elements.status.value = listing.status;
        photos = [...listing.photos];
        floorPlans = [...listing.floorPlans];
        renderMedia(photos, document.querySelector('[data-photos]'), true);
        renderMedia(floorPlans, document.querySelector('[data-floor-plans]'), false);
        dialog.showModal();
    }

    for (const [name, container, isPhoto] of [
        ['photos', document.querySelector('[data-photos]'), true],
        ['floorPlans', document.querySelector('[data-floor-plans]'), false],
    ]) {
        form.elements[name].addEventListener('change', event => {
            const items = isPhoto ? photos : floorPlans;
            for (const file of event.target.files) {
                const url = URL.createObjectURL(file);
                items.push(isPhoto ? url : {url, isPdf: file.type === 'application/pdf'});
            }
            event.target.value = '';
            renderMedia(items, container, isPhoto);
        });
    }

    document.querySelector('[data-new-listing]').addEventListener('click', () => openEditor());
    document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => dialog.close()));
    search.addEventListener('input', renderListings);
    form.addEventListener('submit', event => {
        event.preventDefault();
        const previous = editingIndex === null ? {} : listings[editingIndex];
        const listing = {...previous};
        for (const field of ['address', 'district', 'type', 'lister', 'priceText', 'tenure', 'condition', 'top', 'facing', 'developer', 'floors', 'description', 'highlights', 'schools', 'transport', 'floorPlanDescription', 'videoUrl']) {
            listing[field] = form.elements[field].value.trim();
        }
        for (const field of ['price', 'bedrooms', 'bathrooms', 'landSize', 'builtUp']) {
            const value = form.elements[field].value;
            listing[field] = value === '' ? null : Number(value);
        }
        listing.status = form.elements.status.value;
        listing.photos = [...photos];
        listing.floorPlans = [...floorPlans];
        if (editingIndex === null) listings.unshift(listing);
        else listings[editingIndex] = listing;
        dialog.close();
        search.value = '';
        renderListings();
    });
    renderListings();
})();
