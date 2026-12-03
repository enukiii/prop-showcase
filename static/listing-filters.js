(() => {
    const grid = document.querySelector('.listing-page-grid');
    const filterForm = document.querySelector('.listing-filters');
    if (!grid || !filterForm) return;

    const cards = [...grid.querySelectorAll('[data-listing-card]')];
    const count = document.querySelector('[data-listing-count]');
    const empty = grid.querySelector('[data-empty-results]');
    const params = new URLSearchParams(window.location.search);
    const selectedDistricts = params.getAll('district');
    const selectedTypes = params.getAll('type');
    const query = (params.get('q') || '').trim().toLowerCase();
    const school = (params.get('school') || '').trim().toLowerCase();
    const mrt = (params.get('mrt') || '').trim().toLowerCase();
    const category = (params.get('category') || '').trim().toLowerCase();
    const status = (params.get('status') || '').trim().toLowerCase();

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

    let visibleCount = 0;
    for (const card of cards) {
        const district = card.dataset.district || '';
        const type = card.dataset.type || '';
        const schools = (card.dataset.schools || '').split('|').map(value => value.toLowerCase());
        const text = card.dataset.search || '';
        const matches = (!selectedDistricts.length || selectedDistricts.includes(district))
            && (!selectedTypes.length || selectedTypes.includes(type))
            && (!category || card.dataset.category === category)
            && (status !== 'resale' || card.dataset.launch !== 'true')
            && (!query || text.includes(query))
            && (!school || schools.includes(school))
            && (!mrt || (card.dataset.mrt || '').toLowerCase().includes(mrt));
        card.hidden = !matches;
        if (matches) visibleCount += 1;
    }

    if (count) count.textContent = `${visibleCount} ${visibleCount === 1 ? 'property' : 'properties'} found`;
    if (empty) empty.hidden = visibleCount !== 0;
})();
