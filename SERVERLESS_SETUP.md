# Serverless listing manager

GitHub Pages serves the manager at `/manager/` and the public site's page shells,
CSS and JavaScript. The browser loads public page content from the Vercel API
on each visit. MongoDB holds users, listings and reference data; Cloudinary holds
listing images. The manager uses the original listing-manager design.

```
Browser -> GitHub Pages -> Vercel (/api/public/page) -> MongoDB Atlas
Browser -> GitHub Pages (/manager/) -> Vercel (/api/*) -> MongoDB Atlas
Browser -> Cloudinary (signed image uploads)
GitHub Actions build -> GET /api/export (build token) -> page shells and sitemap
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
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | The Cloudinary account and API key used for listing images; the key needs upload and deletion permissions |
| `CRON_SECRET` | A separate random string, 32+ chars, authorizing the daily cleanup cron |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | Mail server used for email verification and login codes (port 465 uses SSL, others STARTTLS) |
| `MONGODB_IMAGE_STATE_COLLECTION` | Optional; defaults to `manager_image_state`, a distinct collection for image-cleanup state |
| `GITHUB_DISPATCH_TOKEN`, `GITHUB_REPOSITORY` | Optional, for the Publish button: fine-grained token with Actions read/write on the public-site repository, and its `owner/repo` (for example `enukiii/prop-showcase`) |

### First login with the default password

An account that signs in with `Password1234` is forced to (1) choose a new password, then (2) verify an email
address with a 6-digit code (valid 10 minutes, 5 attempts). Until both steps finish, every listing and data
endpoint returns 403. The verified email is stored on the user as `email` / `email_verified`.
Without working SMTP settings step 2 cannot complete, so configure them before using the default password.

### Email two-factor login

Admins with a verified email receive a six-digit code after entering their password. They must enter it within
10 minutes; each code is single-use and allows five attempts. Existing sessions for these accounts must sign
in again. Accounts without a verified email continue to use their existing password-only login and are not
protected by 2FA. SMTP must be working or verified accounts cannot sign in. Email access is required; contact
an administrator if the verified mailbox is unavailable.

Generate secrets with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
All configured collections must be different. MongoDB must support transactions (an Atlas
replica set or sharded cluster) and the database user must be able to write to the image-state
collection. Atlas must allow connections from Vercel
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
2. Before deploying the live-data version, back up MongoDB and migrate **all** listing images
   using the image instructions below. Stop concurrent edits while migrating. The live renderer
   rejects local listing images, so deploying it before migration can make public pages fail.
3. Deploy the API code to Vercel and set the variables above, including the exact origin of the
   public site in `MANAGER_ALLOWED_ORIGIN`. Redeploy after changing variables. If Vercel uses a
   separate repository, update its `manager_core.py`, `public_site.py`, `site_data_source.py`,
   `_templates`, and `.vercelignore` as well. Check `/api/public/page?path=%2Fall-listings`
   on the Vercel production URL before deploying the Pages changes.
4. Configure GitHub Pages to build from MongoDB: in the **public-site repository's** GitHub Settings >
   Secrets and variables > Actions, add
   `SITE_DATA_API_URL` = `https://<your-project>.vercel.app/api/export` and `BUILD_API_TOKEN`
   = the same token as in Vercel. Seed the database first. The GitHub Actions build fails explicitly if
   either secret is missing. Local builds without these variables still use the checked-in JSON files
   to determine which property URLs to generate.
5. Push the manager and Pages build changes to the public-site repository and run the Pages workflow.
   The build derives the public Vercel API origin from `SITE_DATA_API_URL` and writes it into
   `/manager/config.js` (no secret is included). After publishing, open
   `https://ssproperty.sg/manager/`, or the equivalent `/manager/` under your GitHub Pages base path.
   The browser origin must match `MANAGER_ALLOWED_ORIGIN` exactly; alternate domains are not enabled.
   The workflow commits generated pages to `main`, so Actions needs repository write permission and
   Pages must publish from the root of `main`. Review branch history before merging or pushing.

## Day to day

Log in and edit listings or reference data. Public pages fetch the latest data through Vercel.
Set **Featured on homepage** to **Yes** to prioritize an available brand-new landed home with a
cover photo in the homepage carousel. GCB and Sentosa homes stay in their own sections. Remaining
carousel places are filled by eligible homes with the highest numerical asking prices. Non-featured
homes without a numerical asking price cannot be ranked for these places.
To refresh published snapshots, generated property URLs and the sitemap, run the `pages.yml` workflow manually from
the Actions tab. The manager does not offer a publish button; API-triggered publishing is optional
and requires `GITHUB_DISPATCH_TOKEN` and `GITHUB_REPOSITORY` on the server.

Public pages display their last published snapshot immediately while listing, property and search pages
refresh from the API. A snapshot can contain outdated or deleted listings until the refresh succeeds;
if it fails, a warning remains visible. Updates to a property or search page are offered rather than
replacing it while someone is interacting with it. JavaScript is required for live updates.
Existing property URLs load current data; a new property URL that
has not yet been generated initially returns GitHub Pages' 404 response and redirects browsers
to `/property/?id=...`. Search engines and link previews may not execute this redirect or render
live data. A Pages rebuild creates the normal URL and refreshes the snapshots and sitemap, including
removing generated pages for listings no longer public.

## Images (Cloudinary)

1. Create a free account at cloudinary.com. On the dashboard (Settings > API Keys) copy the
   **Cloud name**, **API key** and **API secret**.
2. Add them as `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` in your local
   `.env` and in the Vercel project, then redeploy.
3. Back up MongoDB and Cloudinary before migrating. Run `python manage_mongodb.py upload-images --dry-run`
   to preview, then `python manage_mongodb.py upload-images`. Listings already converted are skipped.
   The command refuses to overwrite a listing's images if they changed during its upload; review the
   reported conflict and retry. Failed uploads or conflicts make the command fail. Uploaded files may
   remain in Cloudinary after a failure, so review them before deleting anything. Each successfully
   migrated listing's `images` entries in MongoDB become Cloudinary links. The migration includes
   soft-deleted listings and legacy trash so recovered listings keep their images.
4. Verify the migration completed with no errors, then deploy the API and Pages changes and check
   the images. Keep `static/img/HousesIMG` while PDF documents still reference it. Historical
   JSON and image files remain in the repository; the live public listing renderer does not use them.
5. New photos: in the manager, open a listing, select photos, then **Save listing**.
   The first photo is the cover; additional photos appear in a separate gallery on the property page.
   The browser uploads straight to Cloudinary using a signature from the login-protected `/api/images/sign`;
   the API secret never leaves the server. Each image can be up to 10 MB (jpg, png, webp, gif).
   If the browser cannot decode an image for resizing, it sends the original within the same size limit;
   Cloudinary may still reject an invalid or unsupported file.
   Use the image's **Remove** control, then save, to move it to that listing's **Recently removed images**.
   To restore it within 30 days, open the listing, choose **Restore**, and save. Removed images are
   retained while another listing or an unexpired trash entry references the same Cloudinary asset.
   After 30 days, the daily `/api/purge` cron deletes unreferenced assets from Cloudinary and
   requests CDN invalidation. The next scheduled run may occur after the 30-day deadline; failures
   and larger backlogs are retried on later runs. Cloudinary backups, if enabled, are separate.
   Deleting a listing retains its images through the listing's 30-day recovery period.
   Keep `CRON_SECRET` configured and check Vercel logs for cleanup errors. Uploads abandoned before
   a listing is saved may remain in Cloudinary and require manual review.

## Creating, previewing, deleting and restoring listings

* **Create:** *Add a listing* opens the property form. Select **Brand new**, **Resale**, or **For rent** as the listing category. Rentals appear on the rental page rather than sale pages; use price text to specify the rental period when needed. Existing listings without a category retain their previous brand-new/resale classification. Select **TBC** when the listing agent is unassigned; these listings use the site's email enquiry form without routing WhatsApp enquiries to another agent. Select photos, check **Customer view**, then **Save listing**.
  Set its visibility to show it publicly. Rebuild Pages when you want its normal URL generated.
* **Customer view:** shows an approximate preview of the editor's current details and photos, including unsaved changes.
  The live page is the authoritative customer view.
* **Filter and search:** choose filters or enter a search term, then select **Filter** or **Search** to apply them together.
* **Status:** sold or rented takes priority; otherwise listed homes are available and unlisted homes are unlisted.
  A missing sold value is treated as not sold; saving unrelated changes preserves existing sold and visibility values.
* **Reference data:** edit schools, MRT lines, or district names and PSF benchmarks in the table. District names and
  benchmarks share rows; retain codes used by listings when editing them, as listing records are not updated.
* **Delete:** needs two checks enforced by the server: type the listing id, and re-enter your password.
  The listing is marked deleted atomically in the listings collection and disappears from live public pages.
  Previously deleted items in `MONGODB_TRASH_COLLECTION` remain recoverable.
  Public Cloudinary image URLs remain accessible during the recovery period. Historical listing files and
  images committed to GitHub, Git history, caches and backups are not removed by this operation.
* **Restore:** *Recently deleted* lists everything deleted in the last 30 days with a **Restore** button.
* **Cost control:** a listing is one small MongoDB document. Large non-GIF photos are compressed when practical
  before upload and served with Cloudinary's automatic format/quality. After 30 days the daily Vercel cron
  `/api/purge` removes expired listing records after scheduling their unreferenced Cloudinary images for deletion.
  Shared images remain until no listing or recoverable image trash references them.
  Set `CRON_SECRET` (32+ random characters) in Vercel so the cron is authorised. Re-run `python manage_mongodb.py init`
  once to create the trash index.

## Notes and limits

* The cross-origin manager keeps its signed login token in browser session storage to restore a session after refresh.
  Logout revokes it in MongoDB; disabling the account or changing its
  password invalidates it. The Vercel-hosted manager can still use an HttpOnly, Secure,
  SameSite=Strict cookie. Manager API writes require a custom request header.
  `/api/export` requires the build token and `/api/purge` requires the cron secret.
* Saves and deletes fail with a conflict if someone else changed the item first.
* Logins are rate-limited per IP and username using MongoDB; `init` creates the cleanup index.
* Photos are hosted on Cloudinary; listing documents store only their `https://res.cloudinary.com/...` links
  in `images` (see "Images" above). The live renderer rejects older plain filenames instead of falling back
  to repository images.
* `/api/export` returns all data in one response; Vercel limits responses to about 4.5 MB.
* `/listing-manager-preview/` is the same authenticated manager as `/manager/`, not a separate demo.
* Local trial: `vercel dev` with `MANAGER_ALLOW_INSECURE_HTTP=1` set (never in production).
