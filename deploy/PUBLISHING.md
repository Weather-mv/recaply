# Publishing Kinoflow for free

Two pieces go online. Everything heavy (downloads, transcription, rendering) runs on each user's own PC.

| Piece | Where | Cost |
|---|---|---|
| Website, accounts, plans, developer mode (`cloud.py`) | PythonAnywhere, free "Beginner" account | free |
| Windows installer (`Recaply-Setup-<version>.exe`) | GitHub Releases on this repo | free |

Replace `USERNAME` below with your PythonAnywhere username. Your site will be
`https://USERNAME.pythonanywhere.com`.

---

## 1. The website on PythonAnywhere

1. **Sign up** at <https://www.pythonanywhere.com> → *Pricing & signup* → *Create a Beginner account* (free).
   The username becomes your address, so pick it carefully (e.g. `kinoflow`).

2. **Make the upload** on your PC (already done once; do it again after code changes):
   ```powershell
   python deploy/make_bundle.py
   ```
   This writes `dist\recaply-cloud.zip`. It contains code only: never `.env`, databases or cookies.

3. **Upload it**: *Files* tab → upload `dist\recaply-cloud.zip` into `/home/USERNAME/`.

4. **Unzip and install**: *Consoles* tab → *Bash*, then:
   ```bash
   mkdir -p ~/kinoflow && cd ~/kinoflow && unzip -o ~/recaply-cloud.zip
   pip3.12 install --user -r requirements-cloud.txt
   ```
   A red *dependency conflict* line about `dash` is harmless: it's a package PythonAnywhere preinstalls, not used here.

5. **Create the web app**: *Web* tab → *Add a new web app* → *Next* → **Manual configuration** (not Flask) → **Python 3.12**.

6. **WSGI file**: on the *Web* tab, click the *WSGI configuration file* link
   (`/var/www/USERNAME_pythonanywhere_com_wsgi.py`), delete everything in it, paste the whole of
   `deploy/pythonanywhere_wsgi.py` from this repo, and *Save*.

7. **Static files**: *Web* tab → *Static files* → URL `/static/`, directory `/home/USERNAME/kinoflow/static`.

8. **HTTPS**: *Web* tab → *Security* → turn on **Force HTTPS**.

9. **Reload**: the green *Reload* button at the top of the *Web* tab. Open `https://USERNAME.pythonanywhere.com/healthz`:
   it should say `{"ok": true}`.

10. **Create your own account straight away**: open the site → *Sign up*.
    **The first account on a new server becomes the developer (admin)**, so do this before you share the link.
    *Developer mode* is then in your account menu (`/dev`).

### Optional settings: `~/kinoflow/.env`

Create it on the *Files* tab (one `KEY=value` per line), then *Reload*:

```
# more developer accounts (comma separated)
RECAPLY_ADMIN_EMAILS=you@example.com
# where the website's Download button points (see part 2)
RECAPLY_DOWNLOAD_URL=https://github.com/Weather-mv/recaply/releases/latest/download/Recaply-Setup-2.1.0.exe
# payments, when you're ready (https://dashboard.stripe.com/apikeys)
# STRIPE_SECRET_KEY=sk_live_...
# STRIPE_WEBHOOK_SECRET=whsec_...
# STRIPE_PRICE_STARTER=price_...
# STRIPE_PRICE_PRO=price_...
```

The secret key for sign-in cookies is made automatically in `~/recaply_data/.secret_key` on the first start.
Without Stripe keys, nobody can change plans on the public site: give plans from Developer mode instead.

### Keep it running

- **Every 3 months**: *Web* tab → **Run until 3 months from today**. PythonAnywhere e-mails you a week before;
  if you miss it, the site is switched off (nothing is deleted, just click the button).
- **Back up the accounts**: *Files* tab → `recaply_data/recaply.db` → download it now and then.
  It holds every account and subscription.
- **Updating the code**: steps 2-4 again (unzip with `-o` overwrites the code; `~/recaply_data` is left alone),
  then *Reload*.

### Free plan limits worth knowing

- No custom domain (you get `USERNAME.pythonanywhere.com`).
- Outgoing connections only to PythonAnywhere's allowlist. Stripe's API is normally on it: check
  <https://www.pythonanywhere.com/whitelist/> before turning on payments.
- Limited CPU per day: fine here, the site only handles sign-ins and plans.

---

## 2. The installer on GitHub Releases

1. **Build it against your site** (needs Inno Setup 6 and the project's `.venv`, both on this PC):
   ```powershell
   powershell -ExecutionPolicy Bypass -File build\build.ps1 -CloudUrl https://USERNAME.pythonanywhere.com
   ```
   Output: `dist\Recaply-Setup-<version>.exe`.

2. **Publish it**:
   ```powershell
   gh release create v2.1.0 dist\Recaply-Setup-2.1.0.exe --title "Kinoflow 2.1.0" --notes "Kinoflow for Windows 10 and 11."
   ```
   The download link is then
   `https://github.com/Weather-mv/recaply/releases/latest/download/Recaply-Setup-2.1.0.exe`:
   put it in `RECAPLY_DOWNLOAD_URL` (above) and *Reload*.

3. **First-run warning**: without a code-signing certificate, Windows shows *"Windows protected your PC"*.
   Users click *More info* → *Run anyway*. Free signing for open-source projects: <https://signpath.org>.

The installed app signs in to your site, so every user, plan and block you set in Developer mode applies to it.
