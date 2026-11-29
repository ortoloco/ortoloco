# Login with my.ortoloco

my.ortoloco is the **OpenID Connect provider** (OpenID provider, OP) for other services of the coop: Nextcloud and
WordPress log in with the accounts of my.ortoloco. It is built with
[django-oauth-toolkit](https://django-oauth-toolkit.readthedocs.io/) under `/o/`, nothing else is needed in juntagrico.
The flows are tested as the services run them in `ortoloco/tests/test_login_clients.py`.

## Provider

Once in my.ortoloco: code, key and the fields every application shares. The services are configured below.

### Settings

`ortoloco/settings.py`: `oauth2_provider` in `INSTALLED_APPS`, the urls of django-oauth-toolkit under `o/` in
`ortoloco/urls.py` without the pages to register and manage applications (members could register their own
applications, only admins add them in the Django admin), and:

| Setting | Value | Why |
|---|---|---|
| `OIDC_ENABLED`, `OIDC_RSA_PRIVATE_KEY` | from the environment variable `ORTOLOCO_OIDC_RSA_PRIVATE_KEY` | signs the ID tokens (RS256) |
| `OAUTH2_VALIDATOR_CLASS` | `ortoloco.oauth_validator.OrtolocoOAuth2Validator` | adds name, email, groups and member id to the claims (default: only `sub`) |
| `SCOPES` | `openid`, `profile`, `email`, `groups`, `member_id` | |
| `DEFAULT_SCOPES` | `['openid']` | for clients that request no scope (default: all) |
| `PKCE_REQUIRED` | `False` | Nextcloud Social Login sends no PKCE |
| `OIDC_RP_INITIATED_LOGOUT_ENABLED` | `True` | logout endpoint `/o/logout/` for WordPress |
| `OIDC_RP_INITIATED_LOGOUT_ALWAYS_PROMPT` | `False` | log out without a confirmation page |

`OAuth2TokenMiddleware` and `OAuth2Backend` are not used: with them, an access token of any client would log in on
every page of my.ortoloco.

| Scope | Claims |
|---|---|
| `openid` | `sub` (user id) |
| `profile` | `name`, `given_name`, `family_name` |
| `email` | `email`, `email_verified` (the member confirmed the email with the link in the confirmation mail) |
| `groups` | `groups`, the Django groups of the user |
| `member_id` | `id` (member id) |

### RSA key

Once per installation. Create the key locally, it is printed as a single line with `\n` instead of line breaks and
written to no file:

```bash
openssl genrsa 4096 | awk 'NF {printf "%s\\n", $0} END {print ""}'
```

Copy the line `-----BEGIN PRIVATE KEY-----\nMIIJ…\n-----END PRIVATE KEY-----\n` into the configuration of the
instance (admin.juntagrico.org) as environment variable `ORTOLOCO_OIDC_RSA_PRIVATE_KEY`, without quotes, and
redeploy. The key is never committed or sent by mail or chat. Without it, OpenID Connect is disabled and nobody can log
in to Nextcloud or WordPress. A new key only invalidates the ID tokens issued before, logged-in users stay logged in.

nginx must pass `/o/.well-known/` to Django, before a rule that denies paths with `/.`:

    location ^~ /o/.well-known/ {
        proxy_pass …;   # as in location /
    }

### Test

Open both addresses in the browser:

- [https://my.ortoloco.ch/o/.well-known/openid-configuration](https://my.ortoloco.ch/o/.well-known/openid-configuration):
  `issuer` must be `https://my.ortoloco.ch/o` (with `http://` the reverse proxy does not forward `https`)
- [https://my.ortoloco.ch/o/.well-known/jwks.json](https://my.ortoloco.ch/o/.well-known/jwks.json): must contain one
  key with `"kty": "RSA"`

403: nginx blocks `/o/.well-known/` (see above). 404 or `{"keys": []}`: the key is missing.

### Applications

One application per service in the Django admin (*Django OAuth Toolkit → Applications*,
`/admin/oauth2_provider/application/`). These fields are the same for all, the redirect uris are listed per service:

| Field | Value |
|---|---|
| Client type | Confidential |
| Authorization grant type | Authorization code |
| Client secret | **copy it before saving**: it is hashed on save |
| Hash client secret | yes |
| Skip authorization | yes (no consent page) |
| Algorithm | RSA with SHA-2 256, needed for the scope `openid` (without: error 500 on `/o/token/`) |
| Redirect uris, post logout redirect uris | separated by spaces, compared **exactly** including the query string |
| User | empty (not used) |
| Name | the service, e.g. `wpxyz.ortoloco.ch` |

## Nextcloud

Nextcloud (cloud.ortoloco.ch) is the shared workspace of the working groups, e.g. for files and calendars. Members log in
with my.ortoloco, and the groups of my.ortoloco decide who may log in and which group folders and shares they see.

Two places are configured: an application in my.ortoloco and the app *Social Login* in Nextcloud.

### 1. In my.ortoloco: application

Django admin, *Django OAuth Toolkit → Applications*, application `nextcloud` with the common fields
([Applications](#applications)) and:

| Field | Value |
|---|---|
| Redirect uris | `https://cloud.ortoloco.ch/apps/sociallogin/custom_oauth2/my.ortoloco` |
| Post logout redirect uris | empty |

<img src="images/oauth-toolkit-application-nextcloud.png" alt="Application of Nextcloud in the Django admin" width="500">

### 2. In Nextcloud: Social Login provider

*Administration → Social Login → Custom OAuth2*, provider with internal name `my.ortoloco`:

| Setting | Value |
|---|---|
| Authorize url | `https://my.ortoloco.ch/o/authorize/` |
| Token url | `https://my.ortoloco.ch/o/token/` |
| Profile url | `https://my.ortoloco.ch/o/userinfo/` |
| Logout url | empty (logs out of Nextcloud only) |
| Client ID, Client Secret | from the application in my.ortoloco |
| Scope | `openid profile email groups member_id` |
| Display name claim | `name` |
| Groups claim | `groups` |
| Group mapping | see [Groups and access](#groups-and-access) |

<img src="images/nextcloud-social-login-provider.png" alt="Social Login, provider my.ortoloco (German UI)" width="300">

**Usernames:** Social Login names the accounts `<internal name>-<id>`, e.g. `my.ortoloco-123` for member id 123, and
takes the claim `id` before `sub`. Our accounts were created with the member id, therefore the scope `member_id` must
never be missing: without `id`, Social Login takes `sub` (user id), which is the member id of somebody else, and people
log in to strangers' accounts. For the same reason the provider type *Custom OpenID Connect*, which only uses `sub`,
cannot be used. A new installation can use either, but must never switch later.

### 3. In Nextcloud: Social Login options

*Administration → Social Login*, top of the page:

| Option | Value |
|---|---|
| Update user profile every login | on: name, email and groups at every login, not only the first |
| Do not prune not available user groups on login | off: groups removed in my.ortoloco are removed in Nextcloud |
| Automatically create groups if they do not exist | off: otherwise every group becomes a group `my.ortoloco-<group>` |
| Restrict login for users without mapped groups | on |
| Prevent creating an account if the email address exists in another account | on |
| Hide default login | on: the local admin account uses *Log in with username or email* |

<img src="images/nextcloud-social-login-options.png" alt="Social Login options (German UI)" width="500">

### Groups and access

The group mapping of the provider (step 2) is the list of groups with access: only members with a mapped group can log
in, and only mapped groups exist in Nextcloud, with readable names. Groups only for Nextcloud are named `cloud …` in
my.ortoloco (*Groups* in the Django admin):

| Group in my.ortoloco | Nextcloud group |
|---|---|
| `cloud` | cloud |
| `Betriebsgruppe` | Betriebsgruppe |
| `Buchhaltung` | Buchhaltung |
| `cloud Kommunikation` | Kommunikation |
| `cloud ISG Wohnhaus` | ISG Wohnhaus |

Groups are synchronized at login only.

### Removing access

The groups are only checked when somebody logs in with my.ortoloco. Removing a member from the groups, or a member
leaving the coop, does not end their access to Nextcloud:

- **App passwords** of the desktop and mobile clients (sync, WebDAV) and app passwords created under *Security* keep
  working, Nextcloud only checks that the account is enabled.
- **Browser sessions** stay logged in (*remember me*, set by Social Login).
- **Password reset:** the accounts have a random password, but *Forgot password?* on the login form would send a reset
  link to the email of the account, and the person could log in with a password, without my.ortoloco. Disable it in
  the `config.php` of Nextcloud (the local admin account uses `occ user:resetpassword`):

  ```php
  'lost_password_link' => 'disabled',
  ```

Therefore **disable the Nextcloud account** when somebody leaves or loses the cloud groups: *Accounts* → account →
*Disable*, or `occ user:disable my.ortoloco-<member id>`. It blocks the web, app passwords and sync at once, files and
shares are kept. If the person gets access again, enable the account by hand: Social Login does not enable it.

## WordPress

A WordPress instance can be used in two ways:

- **public website** where members log in with my.ortoloco, e.g. to write posts
- **closed forum** for members only: with the forum plugin [bbPress](https://wordpress.org/plugins/bbpress/) and
  the plugin [Force Login](https://wordpress.org/plugins/wp-force-login/), every visitor must log in with my.ortoloco
  first

For a closed forum, do not rely on *Enforce Privacy* (German: *Datenschutz erzwingen*) of the OpenID Connect plugin
alone: it only redirects page views and empties the feeds, the REST API (`/wp-json/wp/v2/posts`, `…/users`) stays
readable without login, and if the plugin loses its settings, the forum is open. Force Login has no settings and closes
pages and the REST API. Check in a private window that `/wp-json/wp/v2/posts` answers 401. Uploaded files
(`/wp-content/uploads/…`) stay reachable by their address in both cases.

Two places are configured per WordPress instance, e.g. `wpxyz.ortoloco.ch`: an application in my.ortoloco and the
plugin **OpenID Connect Generic Client** (daggerhart, version 3.11 or newer) in WordPress.

### 1. In my.ortoloco: application

Django admin, *Django OAuth Toolkit → Applications*, one application per instance with the common fields
([Applications](#applications)) and:

| Field | Value |
|---|---|
| Redirect uris | `https://wpxyz.ortoloco.ch/wp-admin/admin-ajax.php?action=openid-connect-authorize` (shown under *Notes* in the plugin) |
| Post logout redirect uris | `https://wpxyz.ortoloco.ch/wp-login.php?loggedout=true&wp_lang=de_DE https://wpxyz.ortoloco.ch/wp-login.php?loggedout=true`, or `https://wpxyz.ortoloco.ch/` with the must-use plugin below |

<img src="images/oauth-toolkit-application-wordpress.png" alt="Application of a WordPress instance in the Django admin" width="500">

### 2. In WordPress: plugin settings

*Settings → OpenID Connect Client*. *⚡ Quick Setup: Import from Discovery Document* with
`https://my.ortoloco.ch/o/.well-known/openid-configuration` fills in all endpoints and the issuer. Then set:

| Setting | Value |
|---|---|
| Client ID, Client Secret Key | from the application in my.ortoloco |
| OpenID Scope | `openid email profile` |
| Identity Key | `sub` |
| Nickname Key | `given_name` (must be a delivered claim, otherwise the login fails) |
| Email Formatting | `{email}` |
| Display Name Formatting | `{given_name} {family_name}` |
| Use PKCE | on |
| Link Existing Users | on |
| Link Users Without Verified Email | off |
| Create user if does not exist | on |
| Enforce Privacy | on for a closed forum (in addition to Force Login), off for a public website |

and click *Save Changes*.

<img src="images/wordpress-openid-connect-client.png" alt="OpenID Connect Generic Client, client settings (German UI)" width="500">
<img src="images/wordpress-openid-connect-claims.png" alt="OpenID Connect Generic Client, claims (German UI)" width="500">
<img src="images/wordpress-openid-connect-users.png" alt="OpenID Connect Generic Client, user settings (German UI)" width="500">

### 3. In WordPress, optional: logout to the home page

The address after logout changes with the language (`wp_lang`). A must-use plugin
`wp-content/mu-plugins/logout-redirect.php` makes it always the home page, then `https://wpxyz.ortoloco.ch/` is the
only post logout redirect uri:

```php
<?php
add_filter('logout_redirect', fn() => home_url('/'), 99);
```

### Users

**Usernames:** users are identified by the user id of my.ortoloco (`sub`), which is also their WordPress username,
e.g. `456` for user id 456. It is not the member id that Nextcloud uses. Existing accounts linked by email (see below)
keep their username.

**Groups are not supported** by the plugin: it ignores the `groups` claim and sets no roles. New users get the
*New User Default Role* (*Settings → General*, keep *Subscriber*), other roles are given by hand after the first login.

*Link Existing Users* links the first login to an existing local WordPress account with the same email, if
`email_verified` is true. juntagrico sets it only after the member opened the link in the confirmation mail, and resets
it when the email changes, so nobody can take over an account by entering somebody else's email. *Link Users Without
Verified Email* would link unconfirmed emails too: leave it off.
