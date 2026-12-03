# SS Property Showcase

[View the live site](https://enukiii.github.io/prop-showcase/)

A small Flask/Jinja property showcase with seven navigation tabs:

- Home
- All Listings
- New Launches
- Services
- Resources
- About Us
- Contact

## Run the website

Double-click `run.bat`. It creates a local virtual environment if needed, installs the dependencies, opens the website, and starts the local server.
Website address: `http://127.0.0.1:5000`

Keep the black terminal window open while using the website. Press `Ctrl+C` in that window to stop it.

## GitHub Pages

The GitHub Pages workflow builds the Flask templates into a static site and deploys it to the repository's Pages URL after pushes to `main`. Listing filters, school/MRT search, calculators, galleries and property pages work client-side on the static site. Enquiry forms open the visitor's email application.

To build the same deployable site locally, run:

```powershell
python -m pip install -r requirements.txt
python build_pages.py
```

The generated site is written to `site/`. In repository settings, set **Pages → Build and deployment → Source** to **GitHub Actions**.

## Property listing data

The app reads property listings from `data/listings.json`. The original district CSV files are retained, but are no longer loaded by the app.

Each JSON listing has a stable `id` for its detail-page URL. Edit its facts in the JSON record. Add optional marketing copy, highlights, nearby schools, and transport under `editorial`; keep `verified` set to `false` until those details have been checked. The app only displays editorial fields after `verified` is set to `true`.

Listing media remains under `static/img/HousesIMG`. Name each folder `d<district>-<house-number>-<street-slug>` (for example, `d15-1-siglap-avenue`); use `unknown` when the house number is not supplied and `plot-<number>` for a named plot. Reference folders explicitly from the listing's `images` object in `data/listings.json`; images are never matched to listings by address. Use only `landing.<extension>`, `interior <number>.<extension>`, and `floor plan <number>.<extension>` filenames. Put the cover image in `landing`, property photos in `interiors`, and plans in `floorPlans`; the landing is not repeated in interiors, and interior images are not repeated in the main gallery. Supported formats are JPEG, PNG, WebP, GIF, and SVG.
