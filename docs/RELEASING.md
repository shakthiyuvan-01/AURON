# Releasing AURON

## What happens after a merge to `main`

1. **Build Windows app** creates the release `build-N` with `AURON-Setup.exe`, `AURON-portable.zip`, `SHA256SUMS.txt` and `version.json`. It is not the latest release yet.
2. **Build macOS app** adds `AURON.dmg` and its checksum, then marks the release as latest.
3. **Release keeper** checks twice an hour, and after every Mac build. If GitHub had no free Mac machine, it starts the Mac build again until it lands.

The install site and the auto-updater only use the latest release, so both downloads always exist and always match. The price is that a Windows update waits for its Mac app, usually about 10 minutes, or longer when GitHub is short of Macs.

**Publish an urgent Windows fix without waiting:** Actions → Release keeper → Run workflow → fill in the tag, such as `build-84`. The Mac download link is then broken until the Mac build lands.

**The Mac build itself is broken:** after 3 failures on a real machine the keeper stops and its run turns red. The previous release stays the latest one until a fix is merged.

## Same source, same packages

`packaging/requirements.lock` pins every package, with its SHA-256, for Windows and Mac. Tests and releases install exactly that list. After you edit a requirements file, run `python packaging/update_lock.py` (needs `pip install uv`) and commit the lock file; a test fails if you forget. Python, Windows image, and GitHub actions are pinned in the workflows.

What is not guaranteed: two builds of one commit are not byte-for-byte identical, because the installer, the disk image and signatures contain timestamps. A few old packages ship only as source, and the setuptools that unpacks those is not pinned. GitHub also updates its Mac and Windows images.

## Check a download

Compare the file's SHA-256 with `SHA256SUMS.txt` in the release, or ask GitHub to prove which commit and workflow built it:

```
gh attestation verify AURON-Setup.exe --repo shakthiyuvan01-create/AURON
```

## Turn on signing

Add secrets under [Settings → Secrets and variables → Actions](https://github.com/shakthiyuvan01-create/AURON/settings/secrets/actions). Signing starts with the next release. Pull requests are never signed. Neither path has run with a real certificate yet, so test first: Actions → the build workflow → Run workflow makes a signed build without publishing it.

### Mac: Apple Developer Program, $99 a year

This removes the "can't be opened" warning. No Mac is needed; Git Bash on Windows has `openssl`.

1. Join at https://developer.apple.com/programs/enroll/.
2. Make a key and a certificate request:
   ```
   openssl req -new -newkey rsa:2048 -nodes -keyout auron.key -out auron.csr -subj "//CN=AURON"
   ```
   (On a Mac or Linux write `/CN=AURON` with one slash.)
3. At https://developer.apple.com/account/resources/certificates/add choose **Developer ID Application**, upload `auron.csr`, and download the `.cer` file.
4. Pack both into one file. It asks for a password; choose one.
   ```
   openssl x509 -inform der -in developerID_application.cer -out auron.pem
   openssl pkcs12 -export -legacy -inkey auron.key -in auron.pem -out auron.p12
   base64 -w0 auron.p12 > auron.p12.txt
   ```
5. Create an app-specific password at https://account.apple.com (Sign-In and Security).

| Secret | Value |
|---|---|
| `MACOS_CERT_P12` | the contents of `auron.p12.txt` |
| `MACOS_CERT_PASSWORD` | the password from step 4 |
| `MACOS_NOTARY_APPLE_ID` | your Apple ID email |
| `MACOS_NOTARY_PASSWORD` | the app-specific password from step 5 |
| `MACOS_NOTARY_TEAM_ID` | the 10-character team ID on your Apple membership page |

Keep `auron.key` and `auron.p12` private and out of the repository.

### Windows

Since June 2023 certificate authorities must keep signing keys on a hardware token or in their cloud, so a `.pfx` file in a GitHub secret is no longer something you can buy. Checked in December 2026 ([Microsoft's comparison](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options)):

| Option | Cost | Fits AURON? |
|---|---|---|
| Microsoft Store (MSIX) | Free, Microsoft signs it | Yes, and the only one with no SmartScreen warning from day one. Needs a separate Store package. |
| SSL.com individual certificate + eSigner cloud signing | [$129 a year](https://ssl.com/products/software-integrity/code-signing/iv/) + [from $20 a month](https://ssl.com/guide/esigner-pricing-for-code-signing/) | Yes, already wired into the build. The $20 plan has 20 signatures a month and each release uses 2, so about 10 releases a month. |
| Azure Artifact Signing | about $10 a month | Individuals only in the USA and Canada. |
| SignPath Foundation | Free | Only for open source licences; AURON's CC BY-NC is not one. |

A certificate does not remove the SmartScreen warning at once. It replaces "Unknown publisher" with your name, and the warning fades as downloads build up reputation.

For SSL.com, enrol the certificate in eSigner with automated signing, then add:

| Secret | Value |
|---|---|
| `ESIGNER_USERNAME`, `ESIGNER_PASSWORD` | your SSL.com login |
| `ESIGNER_CREDENTIAL_ID` | the certificate's eSigner credential ID |
| `ESIGNER_TOTP_SECRET` | the secret shown when you set up automated signing |

Every merge to `main` makes a release, so on a small plan merge in batches: when the signatures run out, the Windows build fails and the previous release stays the latest one.
