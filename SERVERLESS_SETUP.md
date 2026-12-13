# Serverless listing manager

GitHub Pages keeps serving the public site. MongoDB holds the users, listings and
reference JSON; a Vercel serverless API (`api/index.py`, logic in `manager_core.py`)
is the only thing that talks to MongoDB. The manager UI is `public/manager/`,
served by the same Vercel project (same origin, no CORS).

```
Browser -> Vercel (/manager + /api/*) -> MongoDB Atlas
GitHub Actions build -> GET /api/export (build token) -> static pages on GitHub Pages
```

## Values you must replace with your own

Set these as Vercel environment variables (see `.env.example`):

| Variable | What to put |
| --- | --- |
| `MONGODB_URI` | Atlas driver connection string with a database user and password (URL-encode special characters) |
| `MONGODB_DATABASE` | Your database name |
| `MONGODB_USERS_COLLECTION` | Collection for manager accounts |
| `MONGODB_LISTINGS_COLLECTION` | Collection for listings (one document per listing) |
| `MONGODB_SITE_DATA_COLLECTION` | Collection for schools / mrt_lines / psf_benchmarks |
| `MANAGER_SECRET_KEY` | Random string, 32+ chars (signs login cookies) |
| `BUILD_API_TOKEN` | A different random string, 32+ chars (lets GitHub Actions read data) |
| `GITHUB_DISPATCH_TOKEN`, `GITHUB_REPOSITORY` | Optional, for the Publish button: fine-grained token with Actions read/write on this repo, and `owner/repo` |

Generate secrets with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
The four collections must be different. Atlas must allow connections from Vercel
(Network Access; Vercel's IPs are not fixed, so use `0.0.0.0/0` with a strong password and a
database user limited to this database).

## Data format

* **Users** (`MONGODB_USERS_COLLECTION`): `username` (unique string), `password_hash`
  (Werkzeug `generate_password_hash`, scrypt by default), `enabled: true`. Other hash formats are
  not supported. Create users with the command below rather than by hand. Setting `enabled` to
  `false`, or changing `password_hash`, ends that user's sessions immediately.
* **Listings**: the existing records of `data/listings.json`, with `_id` equal to the record's `id`
  and an `_order` number that controls public ordering (both added by the seed command).
* **Site data**: `{_id: "schools" | "mrt_lines" | "psf_benchmarks", payload: <the JSON>}`.

## One-time setup

1. Set the variables above in your shell, then run once:
   ```
   python manage_mongodb.py init
   python manage_mongodb.py create-user YOUR_USERNAME
   python manage_mongodb.py seed
   ```
   `seed` copies `data/listings.json` and the three `static/*.json` files into MongoDB and refuses to
   run if those collections already contain data.
2. Import the repo into Vercel and set the variables. `.vercelignore` limits the upload to the API,
   `public/` and config files. Deploy and open `https://<your-project>.vercel.app/manager/`.
   Optionally attach a custom domain such as `manage.ssproperty.sg`.
3. Make GitHub Pages build from MongoDB: in GitHub, Settings > Secrets and variables > Actions, add
   `SITE_DATA_API_URL` = `https://<your-project>.vercel.app/api/export` and `BUILD_API_TOKEN`
   = the same token as in Vercel. Only do this after `seed`: once set, the build refuses empty data
   but otherwise publishes exactly what is in MongoDB. Leave both unset to keep building from the JSON files.

## Day to day

Log in, edit listings (JSON documents) or reference data, then press **Publish site**. That triggers
the `pages.yml` workflow, which downloads the data from `/api/export` and republishes GitHub Pages.
Without the optional GitHub token, run the workflow manually from the Actions tab.

## Images (Cloudinary)

1. Create a free account at cloudinary.com. On the dashboard (Settings > API Keys) copy the
   **Cloud name**, **API key** and **API secret**.
2. Add them as `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` in your local
   `.env` and in the Vercel project, then redeploy.
3. Move the existing photos (about 2,300 files, 234 MB): `python manage_mongodb.py upload-images --dry-run`
   to preview, then `python manage_mongodb.py upload-images`. It is safe to re-run; listings already
   converted are skipped. Each listing's `images` entries in MongoDB become Cloudinary links.
4. Publish the site, check the images, then optionally delete `static/img/HousesIMG` from the repo.
5. New photos: in the manager, open a listing, use **Upload images**, then **Save to MongoDB**.
   The browser uploads straight to Cloudinary using a signature from the login-protected `/api/images/sign`;
   the API secret never leaves the server. Each image can be up to 10 MB (jpg, png, webp, gif).

## Creating, previewing, deleting and restoring listings

* **Create:** *Add a listing* opens a template. Upload photos, check **Customer view**, then **Save to MongoDB**.
  Set `"listed": true` to show it publicly, then press **Publish site**.
* **Customer view:** renders the JSON in the editor (even unsaved changes) the way customers will see it.
  **Open live page** links to the published page (only exists after publishing).
* **Delete:** needs two checks enforced by the server: type the listing id, and re-enter your password.
  The listing moves to `MONGODB_TRASH_COLLECTION` (default `listings_trash`) and disappears from the next publish.
* **Restore:** *Recently deleted* lists everything deleted in the last 30 days with a **Restore** button.
* **Cost control:** a listing is one small MongoDB document. Photos are shrunk to 2400 px (JPEG) before upload and
  served with Cloudinary's automatic format/quality. After 30 days the daily Vercel cron `/api/purge` (and opening
  *Recently deleted*) permanently removes the trash entry and that listing's Cloudinary photos.
  Set `CRON_SECRET` (32+ random characters) in Vercel so the cron is authorised. Re-run `python manage_mongodb.py init`
  once to create the trash index.

## Notes and limits

* All `/api` endpoints except `/api/login` and `/api/export` require the login cookie
  (HttpOnly, Secure, SameSite=Strict) and a custom request header; unauthenticated users cannot read or edit data.
* Saves and deletes fail with a conflict if someone else changed the item first.
* Logins are rate-limited per IP and username using MongoDB; `init` creates the cleanup index.
* Photos are hosted on Cloudinary; listing documents store only their `https://res.cloudinary.com/...` links
  in `images` (see "Images" below). Older entries that are plain filenames still read from `static/img/HousesIMG`.
* `/api/export` returns all data in one response; Vercel limits responses to about 4.5 MB.
* The old `/listing-manager-preview` page is unchanged and still not connected to anything.
* Local trial: `vercel dev` with `MANAGER_ALLOW_INSECURE_HTTP=1` set (never in production).
