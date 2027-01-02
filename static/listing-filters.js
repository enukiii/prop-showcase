(() => {
    const grid = document.querySelector('.listing-page-grid');
    const filterForm = document.querySelector('.listing-filters');
    if (!grid || !filterForm) return;

    const count = document.querySelector('[data-listing-count]');
    const params = new URLSearchParams(window.location.search);
    const selectedDistricts = params.getAll('district');
    const selectedTypes = params.getAll('type');
    const query = (params.get('q') || '').trim().toLowerCase();
    const school = (params.get('school') || '').trim().toLowerCase();
    const mrt = (params.get('mrt') || '').trim().toLowerCase();
    const category = (params.get('category') || '').trim().toLowerCase();
    const area = (params.get('area') || '').trim().toLowerCase();
    const status = (params.get('status') || '').trim().toLowerCase();
    const pageTitle = document.querySelector('[data-listing-page-title]');
    const pageType = pageTitle?.dataset.listingPageType;
    if (category === 'condo' && selectedTypes.length === 0) {
        selectedTypes.push('Condominium');
    }

    if (pageType === 'listings' && (area === 'sentosa' || status === 'resale' || status === 'brand-new' || category === 'condo')) {
        const titleText = area === 'sentosa'
            ? 'Sentosa Cove Properties '
            : status === 'resale'
            ? 'All Resale Properties '
            : category === 'landed'
                ? status === 'brand-new' ? 'All Brand-New Landed Properties ' : 'All Condominium Properties '
                : status === 'brand-new' ? 'All Brand-New Properties ' : 'All Condominium Properties ';
        if (pageTitle && pageTitle.firstChild?.nodeType === Node.TEXT_NODE) {
            pageTitle.firstChild.nodeValue = titleText;
        }
        document.title = `${titleText.trim()} - SS Property`;
    }

    for (const name of ['category', 'status', 'area']) {
        const value = params.get(name);
        if (!value || filterForm.querySelector(`input[type="hidden"][name="${name}"]`)) continue;
        const input = document.createElement('input');
        input.type = 'hidden';
        input.name = name;
        input.value = value;
        filterForm.appendChild(input);
    }

    for (const input of filterForm.querySelectorAll('input[name="district"]')) {
        input.checked = selectedDistricts.includes(input.value);
    }
    for (const input of filterForm.querySelectorAll('input[name="type"]')) {
        input.checked = selectedTypes.includes(input.value);
    }

    for (const picker of filterForm.querySelectorAll('[data-multiselect-picker]')) {
        const name = picker.dataset.multiselectPicker;
        const selected = name === 'district' ? selectedDistricts : selectedTypes;
        const summary = picker.querySelector('[data-filter-summary]');
        const selectedLabel = name === 'district' ? 'districts' : 'types';
        if (summary) {
            summary.textContent = selected.length === 0
                ? (name === 'district' ? 'All districts' : 'All property types')
                : selected.length === 1
                    ? selected[0]
                    : `${selected.length} ${selectedLabel} selected`;
        }
        const selectedCount = picker.querySelector('[data-filter-count]');
        if (selectedCount) selectedCount.textContent = `${selected.length} selected`;
    }

    const filterListings = () => {
        const cards = [...grid.querySelectorAll('[data-listing-card]')];
        cards.sort((a, b) => {
            const soldOrder = Number(!!a.querySelector('.sold-stamp')) - Number(!!b.querySelector('.sold-stamp'));
            if (soldOrder) return soldOrder;
            const aName = a.querySelector('h3').textContent.trim().toLowerCase();
            const bName = b.querySelector('h3').textContent.trim().toLowerCase();
            return aName < bName ? -1 : aName > bName ? 1 : 0;
        });
        const empty = grid.querySelector('[data-empty-results]');
        for (const card of cards) grid.insertBefore(card, empty);

        let visibleCount = 0;
        for (const card of cards) {
            const district = card.dataset.district || '';
            const type = card.dataset.type || '';
            const schools = (card.dataset.schools || '').split('|').map(value => value.toLowerCase());
            const text = card.dataset.search || '';
            const matches = (!selectedDistricts.length || selectedDistricts.includes(district))
                && (!selectedTypes.length || selectedTypes.includes(type))
                && (!category || card.dataset.category === category)
                && (area !== 'sentosa' || card.dataset.sentosa === 'true')
                && (status !== 'resale' || card.dataset.brandNew !== 'true')
                && (status !== 'brand-new' || card.dataset.brandNew === 'true')
                && !(category === 'landed' && status === 'brand-new'
                    && (type === 'Good Class Bungalow' || card.dataset.sentosa === 'true'))
                && (!query || text.includes(query))
                && (!school || schools.includes(school))
                && (!mrt || (card.dataset.mrt || '').toLowerCase().includes(mrt));
            card.hidden = !matches;
            if (matches) visibleCount += 1;
        }

        if (count) count.textContent = `${visibleCount} ${visibleCount === 1 ? 'property' : 'properties'} found`;
        if (empty) empty.hidden = visibleCount !== 0;
    };
    filterListings();
    document.addEventListener('live-listings-updated', filterListings);
})();
