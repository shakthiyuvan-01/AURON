# Releasing AURON

## What happens after a merge to `main`

**Build Windows app** tests the packaged app and publishes the release `build-N` with `AURON-Setup.exe`, `AURON-portable.zip`, `SHA256SUMS.txt` and `version.json`. The install site and the auto-updater use the latest release. Only the 5 newest builds are kept, plus those published to winget, which have `(winget)` in their title. Don't delete those: `winget install` downloads from them.

AURON is released for Windows only.

## winget

After each release, the **winget** workflow installs, starts and uninstalls it with winget, then opens a pull request at [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs/pulls?q=is%3Apr+Yuvan.AURON). Microsoft checks and publishes it. While one of these pull requests is open, newer releases wait, so winget can be a few builds behind; AURON's own updater closes the gap.

It submits only once the `WINGET_TOKEN` secret exists:

1. Create a [classic token with only `public_repo`](https://github.com/settings/tokens/new?scopes=public_repo&description=AURON%20winget). Microsoft's tool doesn't accept fine-grained tokens. This token can write to all your public repositories, so give it an expiry date and renew it then.
2. Save it as `WINGET_TOKEN` under [Settings → Secrets and variables → Actions](https://github.com/shakthiyuvan01-create/AURON/settings/secrets/actions/new).
3. Actions → [winget](https://github.com/shakthiyuvan01-create/AURON/actions/workflows/winget.yml) → Run workflow, tick **Submit**. Or wait for the next release.
4. On the first pull request, Microsoft's bot asks you to accept its contributor agreement. Reply to it from your account.

The package is described in `packaging/winget/templates`. Never change its ID, `Yuvan.AURON`: installed copies are matched by it.

## Same source, same packages

`packaging/requirements.lock` pins every package, with its SHA-256. Tests and releases install exactly that list. After you edit a requirements file, run `python packaging/update_lock.py` (needs `pip install uv`) and commit the lock file; a test fails if you forget. Python, Windows image, and GitHub actions are pinned in the workflows.

What is not guaranteed: two builds of one commit are not byte-for-byte identical, because the installer and signatures contain timestamps. A few old packages ship only as source, and the setuptools that unpacks those is not pinned. GitHub also updates its Windows image.

## Check a download

Compare the file's SHA-256 with `SHA256SUMS.txt` in the release, or ask GitHub to prove which commit and workflow built it:

```
gh attestation verify AURON-Setup.exe --repo shakthiyuvan01-create/AURON
```

## Turn on signing

Add secrets under [Settings → Secrets and variables → Actions](https://github.com/shakthiyuvan01-create/AURON/settings/secrets/actions). Signing starts with the next release. Pull requests are never signed. This has not run with a real certificate yet, so test first: Actions → Build Windows app → Run workflow makes a signed build without publishing it.

Since June 2023 certificate authorities must keep signing keys on a hardware token or in their cloud, so a `.pfx` file in a GitHub secret is no longer something you can buy. Checked in December 2026 ([Microsoft's comparison](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options)):

| Option | Cost | Fits AURON? |
|---|---|---|
| SSL.com individual certificate + eSigner cloud signing | [$129 a year](https://ssl.com/products/software-integrity/code-signing/iv/) + [from $20 a month](https://ssl.com/guide/esigner-pricing-for-code-signing/) | Yes, already wired into the build. The $20 plan has 20 signatures a month and each release uses 2, so about 10 releases a month. |
| Azure Artifact Signing | about $10 a month | Individuals only in the USA and Canada. |
| SignPath Foundation | Free | For open source projects that it accepts. AURON's Apache 2.0 licence is one it can consider, so this is worth applying for. |

A certificate does not remove the SmartScreen warning at once. It replaces "Unknown publisher" with your name, and the warning fades as downloads build up reputation.

For SSL.com, enrol the certificate in eSigner with automated signing, then add:

| Secret | Value |
|---|---|
| `ESIGNER_USERNAME`, `ESIGNER_PASSWORD` | your SSL.com login |
| `ESIGNER_CREDENTIAL_ID` | the certificate's eSigner credential ID |
| `ESIGNER_TOTP_SECRET` | the secret shown when you set up automated signing |

Every merge to `main` makes a release, so on a small plan merge in batches: when the signatures run out, the Windows build fails and the previous release stays the latest one.
