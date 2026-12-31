# Publishing the documentation

The public site is configured for **https://loadoutai.dev/**. It follows Splashdown's Zensical and GitHub
Pages setup. The source repository is [nielsmadan/loadout](https://github.com/nielsmadan/loadout).

## Preview and build

From this checkout:

```sh
just serve-docs
```

Zensical prints the local address, normally http://127.0.0.1:8000. It rebuilds when pages change.

For a strict production build:

```sh
just build-docs
```

The generated output is `site/`. Only `docs/user/` is published. This guide, implementation
research, ADRs, design documents, and source assets in `docs/assets/` stay outside the site.

The site uses Zensical 0.0.59, matching the Splashdown checkout used as the reference. Its
dependency belongs to the `docs` group and is pinned in `uv.lock`.

## Select the Pages publishing source

Open [repository Settings → Pages](https://github.com/nielsmadan/loadout/settings/pages).
Under **Build and deployment**, open the **Source** dropdown (initially **Deploy from a branch**)
and select **GitHub Actions**.

Keep the `github-pages` environment restricted to `main`: release publishes also run there, although
they build the release's tag.

See [GitHub's custom workflow guide](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

## When the site is published

The site describes the latest release. The Docs workflow (`.github/workflows/docs.yml`) handles three cases:

- **Pull requests and `main`:** a strict build that publishes nothing. On `main` it runs only when public
  pages or assets, overrides, `mkdocs.yml`, dependencies, `Justfile` or the workflow itself change.
- **A release:** when the Release workflow succeeds for a tag, the site is built from that tag and
  published. The build fails if the tag no longer points at the released commit. Only the
  highest published version is deployed, so rerunning an older release does not roll the site back.
- **By hand:** a maintainer can start the
  [Docs workflow](https://github.com/nielsmadan/loadout/actions/workflows/docs.yml) from `main`, which
  publishes `main` as it is. A run from any other branch does nothing. If `main` moves before the
  deployment, nothing is published; start it again.

The workflow never publishes `v0.15.0`, because the site already had documentation newer than that tag.

### Correct the site between releases

Merge the correction, then release a patch version with `just release patch`. If nothing in the
site's sources on `main` describes unreleased behavior, a maintainer can start the workflow by hand
instead. Check with the following; unrelated dependency changes can appear too:

```sh
git fetch origin --tags
git diff "$(gh release view --json tagName --jq .tagName)" origin/main -- \
  docs/user docs/overrides mkdocs.yml pyproject.toml uv.lock
```

After a publish by hand, do not rerun the latest release's Release or Docs run: that publishes the tag
again, without the correction.

## Verify ownership of loadoutai.dev

Open your **GitHub account settings → Pages**, rather than repository settings. Add
`loadoutai.dev` as a verified domain. GitHub supplies a TXT record:

| Type | DNS name | Value |
| --- | --- | --- |
| TXT | `_github-pages-challenge-nielsmadan` | The exact verification value GitHub displays |

The fully qualified name is `_github-pages-challenge-nielsmadan.loadoutai.dev`. DNS providers
differ on whether their form expects the short name or the full name.

Check it, then complete verification in GitHub:

```sh
dig _github-pages-challenge-nielsmadan.loadoutai.dev TXT +noall +answer
```

Keep the TXT record after verification.
[GitHub's domain verification instructions](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages).

## Bind the domain and set DNS

Set **Custom domain** to `loadoutai.dev` in the repository's Pages settings before pointing
the serving DNS records at GitHub.

At the domain's DNS provider, use these apex records:

| Type | Name | Value |
| --- | --- | --- |
| A | `@` | `185.199.108.153` |
| A | `@` | `185.199.109.153` |
| A | `@` | `185.199.110.153` |
| A | `@` | `185.199.111.153` |
| CNAME | `www` | `nielsmadan.github.io` |

For IPv6, also add:

| Type | Name | Value |
| --- | --- | --- |
| AAAA | `@` | `2606:50c0:8000::153` |
| AAAA | `@` | `2606:50c0:8001::153` |
| AAAA | `@` | `2606:50c0:8002::153` |
| AAAA | `@` | `2606:50c0:8003::153` |

Remove conflicting parking/web-forwarding records for the same names. Preserve unrelated mail
and TXT records. The `www` target is the account hostname without a repository path. With the
apex domain selected, GitHub redirects `www.loadoutai.dev` to it.

These values were checked against
[GitHub's custom-domain documentation](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site)
on 2026-09-07.

## Enable HTTPS and verify

After DNS resolves and GitHub has provisioned the certificate, enable **Enforce HTTPS** in the
repository's Pages settings. Certificate readiness can take time after DNS changes. GitHub
documents its checks in
[Securing your GitHub Pages site with HTTPS](https://docs.github.com/en/pages/getting-started-with-github-pages/securing-your-github-pages-site-with-https).

Check the records and responses:

```sh
dig loadoutai.dev A +noall +answer
dig loadoutai.dev AAAA +noall +answer
dig www.loadoutai.dev CNAME +noall +answer
curl -I https://loadoutai.dev/
curl -I https://www.loadoutai.dev/
```

The A records should match the table, the apex should serve the site successfully, and the www
response should redirect to the apex. Open the site and check navigation, search, and both themes.

## Which setting owns what

| Setting | Responsibility |
| --- | --- |
| DNS records | Route the domain to GitHub Pages |
| Repository Pages custom domain | Bind `loadoutai.dev` to this repository |
| Account verification TXT record | Verify ownership of the domain |
| `mkdocs.yml` → `site_url` | Generate canonical, sitemap, and social-image URLs |

GitHub ignores `CNAME` files for custom Actions deployments. This site uses the repository
setting for its domain binding. Changing `site_url` alone does not bind a domain.

## Maintaining the site

Update the relevant public guide when behavior changes, then run `just build-docs` and
`just check`. The README links to the public site, while `docs/tech/` and the `docs/reference/`
research stay in the repository.

Keep `docs/assets/logo.svg` and `docs/user/assets/logo.svg` identical. The light and favicon variants
carry the same geometry with theme-appropriate colors. The social preview's editable source is
`docs/assets/social.svg`; regenerate it after changing the brand or headline:

```sh
magick -background none docs/assets/social.svg docs/user/assets/social.png
```

The PNG is committed, so building the documentation does not require ImageMagick.
The `.superpowers/` visual-comparison files are local scratch and are gitignored.

## Deployment troubleshooting

- **Build fails:** read the full strict-build output and fix its named page, link, or configuration.
- **A release did not publish:** the whole Release run must succeed, including the Homebrew job. Rerun its
  failed jobs; the site is published once they pass. If the Docs run says "Not publishing", a newer release
  or commit has replaced its build; GitHub still lists that run as a deployment.
- **Deployment failed:** rerun the failed job within a day. After that the built site has expired, so
  rerun all jobs of the Docs run.
- **Pages environment rejects deployment:** check that Pages uses GitHub Actions and that the
  environment permits deployment from `main`.
- **DNS check fails:** compare the apex and www records with the tables and remove conflicting
  records for those names.
- **HTTPS is not ready:** confirm the serving records and repository domain match, then wait for
  GitHub's certificate provisioning.
- **The site serves another project:** check the custom domain on this repository and the
  account-level domain verification.
