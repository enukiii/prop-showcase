# Serverless listing manager

GitHub Pages serves the public site and the manager at `/manager/`. MongoDB holds
the users, listings and reference JSON; a Vercel serverless API (`api/index.py`,
logic in `manager_core.py`) is the only thing that talks to MongoDB. The manager
uses the original listing-manager design in `_templates/listing_manager_preview.html`
and `static/listing-manager-preview.js`; the Pages build exports it into the site.

```
Browser -> GitHub Pages (/manager/) -> Vercel (/api/*) -> MongoDB Atlas
Browser -> Cloudinary (signed image uploads)
GitHub Actions build -> GET /api/export (build token) -> static pages on GitHub Pages
```

The Vercel repository and the public-site repository can be separate. Configure
the Vercel deployment from this repository, and configure GitHub Actions secrets
and the Pages workflow in the public-site repository. For the other local copy
`C:\Own Randoms\prop-showcase`, that repository's remote is
`enukiii/prop-showcase`.

## Values you must replace with your own

Set these as Vercel environment variables (see `.env.example`):

| Variable | What to put |
| --- | --- |
| `MONGODB_URI` | Atlas driver connection string with a database user and password (URL-encode special characters) |
| `MONGODB_DATABASE` | Your database name |
| `MONGODB_USERS_COLLECTION` | Collection for manager accounts |
| `MONGODB_LISTINGS_COLLECTION` | Collection for listings (one document per listing) |
| `MONGODB_SITE_DATA_COLLECTION` | Collection for schools / mrt_lines / psf_benchmarks |
| `MANAGER_SECRET_KEY` | Random string, 32+ chars (signs manager sessions) |
| `BUILD_API_TOKEN` | A different random string, 32+ chars (lets GitHub Actions read data) |
| `MANAGER_ALLOWED_ORIGIN` | Exact HTTPS origin of GitHub Pages, e.g. `https://ssproperty.sg`, with no path or trailing slash |
| `GITHUB_DISPATCH_TOKEN`, `GITHUB_REPOSITORY` | Optional, for the Publish button: fine-grained token with Actions read/write on the public-site repository, and its `owner/repo` (for example `enukiii/prop-showcase`) |

Generate secrets with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
The four collections must be different. Atlas must allow connections from Vercel
(Network Access; Vercel's IPs are not fixed, so use `0.0.0.0/0` with a strong password and a
database user limited to this database).

Add the required values in Vercel under Project Settings > Environment Variables
for the environment being deployed (Production or Preview). Local `.env` values
are not automatically available to Vercel. Use actual values, not the
`REPLACE_WITH_` placeholders, and redeploy after changing them.

## Data format

* **Users** (`MONGODB_USERS_COLLECTION`): `username` (unique string), `password_hash`
  (Werkzeug `generate_password_hash`, scrypt by default), `enabled: true`. Other hash formats are
  not supported. Create users with the command below rather than by hand. Setting `enabled` to
  `false`, or changing `password_hash`, ends that user's sessions immediately.
* **Listings**: the existing records of `data/listings.json`, with `_id` equal to the record's `id`
  and an `_order` number that controls public ordering (both added by the seed command).
* **Site data**: `{_id: "schools" | "mrt_lines" | "psf_benchmarks", payload: <the JSON>}`.
  These and the listings are the four application data JSON files. `vercel.json` is deployment
  configuration, not application data, and remains in the repository.

## One-time setup

1. Set the variables above in your shell, then run once:
   ```
   python manage_mongodb.py init
   python manage_mongodb.py create-user YOUR_USERNAME
   python manage_mongodb.py seed
   ```
   `seed` copies `data/listings.json` and the three `static/*.json` files into MongoDB and refuses to
   run if those collections already contain data.
2. Deploy the API code to Vercel and set the variables above, including the exact origin of the
   public site in `MANAGER_ALLOWED_ORIGIN`. Redeploy after changing variables. If Vercel uses a
   separate repository, update its `manager_core.py` and API files as well.
3. Configure GitHub Pages to build from MongoDB: in the **public-site repository's** GitHub Settings >
   Secrets and variables > Actions, add
   `SITE_DATA_API_URL` = `https://<your-project>.vercel.app/api/export` and `BUILD_API_TOKEN`
   = the same token as in Vercel. Seed the database first. The GitHub Actions build fails explicitly if
   either secret is missing, rather than publishing stale local JSON. Local builds without these
   variables still use the checked-in JSON files.
4. Push the manager and Pages build changes to the public-site repository and run the Pages workflow.
   The build derives the public Vercel API origin from `SITE_DATA_API_URL` and writes it into
   `/manager/config.js` (no secret is included). After publishing, open
   `https://ssproperty.sg/manager/`, or the equivalent `/manager/` under your GitHub Pages base path.
   The browser origin must match `MANAGER_ALLOWED_ORIGIN` exactly; alternate domains are not enabled.

## Day to day

Log in, edit listings (JSON documents) or reference data, then press **Publish site**. That triggers
the `pages.yml` workflow on `main` in `GITHUB_REPOSITORY`, which downloads the data from `/api/export`
and republishes GitHub Pages.
Without the optional GitHub token, run the workflow manually from the Actions tab.

## Images (Cloudinary)

1. Create a free account at cloudinary.com. On the dashboard (Settings > API Keys) copy the
   **Cloud name**, **API key** and **API secret**.
2. Add them as `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` in your local
   `.env` and in the Vercel project, then redeploy.
3. Move the existing photos (about 2,300 files, 234 MB): `python manage_mongodb.py upload-images --dry-run`
   to preview, then `python manage_mongodb.py upload-images`. It is safe to re-run; listings already
   converted are skipped. Each listing's `images` entries in MongoDB become Cloudinary links.
4. Publish the site and check the images. Keep `static/img/HousesIMG` while any listings or PDF
   documents still reference it.
5. New photos: in the manager, open a listing, select photos, then **Save listing**.
   The browser uploads straight to Cloudinary using a signature from the login-protected `/api/images/sign`;
   the API secret never leaves the server. Each image can be up to 10 MB (jpg, png, webp, gif).
   Use the image's **Remove** control to remove it from the listing, then save and
   publish. The file remains in Cloudinary; deleting or replacing an image does not delete the file.

## Creating, previewing, deleting and restoring listings

* **Create:** *Add a listing* opens the original property form. Select photos, check **Customer view**, then **Save listing**.
  Set `"listed": true` to show it publicly, then press **Publish site**.
* **Customer view:** renders the JSON in the editor (even unsaved changes) the way customers will see it.
  **Open live page** links to the published page (only exists after publishing).
* **Delete:** needs two checks enforced by the server: type the listing id, and re-enter your password.
  The listing is marked deleted atomically in the listings collection and disappears from the next publish.
  Previously deleted items in `MONGODB_TRASH_COLLECTION` remain recoverable.
* **Restore:** *Recently deleted* lists everything deleted in the last 30 days with a **Restore** button.
* **Cost control:** a listing is one small MongoDB document. Large non-GIF photos are compressed when practical
  before upload and served with Cloudinary's automatic format/quality. After 30 days the daily Vercel cron
  `/api/purge` permanently removes expired listing records. Cloudinary files remain and may incur storage costs;
  review references before deleting files manually.
  Set `CRON_SECRET` (32+ random characters) in Vercel so the cron is authorised. Re-run `python manage_mongodb.py init`
  once to create the trash index.

## Notes and limits

* The cross-origin manager keeps its signed login token in memory only, so refreshing the page
  requires another login. Logout revokes it in MongoDB; disabling the account or changing its
  password invalidates it. The Vercel-hosted manager can still use an HttpOnly, Secure,
  SameSite=Strict cookie. Manager API writes require a custom request header.
  `/api/export` requires the build token and `/api/purge` requires the cron secret.
* Saves and deletes fail with a conflict if someone else changed the item first.
* Logins are rate-limited per IP and username using MongoDB; `init` creates the cleanup index.
* Photos are hosted on Cloudinary; listing documents store only their `https://res.cloudinary.com/...` links
  in `images` (see "Images" below). Older entries that are plain filenames still read from `static/img/HousesIMG`.
* `/api/export` returns all data in one response; Vercel limits responses to about 4.5 MB.
* `/listing-manager-preview/` is the same authenticated manager as `/manager/`, not a separate demo.
* Local trial: `vercel dev` with `MANAGER_ALLOW_INSECURE_HTTP=1` set (never in production).
