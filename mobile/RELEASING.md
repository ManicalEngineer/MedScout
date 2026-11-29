# Releasing MedScout to the App Store and Google Play

Releases run from GitHub Actions (`.github/workflows/mobile-release.yml`):

1. **EAS Build** builds iOS and Android in the cloud. Build numbers and version codes go up automatically (`appVersionSource: remote` with `autoIncrement` in `eas.json`).
2. **Approval:** the run pauses until you approve it in the `store-release` environment.
3. **EAS Submit** sends Android to the Play **production** track with status `completed`, and uploads iOS to App Store Connect / TestFlight.
4. **Fastlane** (`fastlane ios submit_review`) waits for Apple to finish processing that exact build, attaches it to the new App Store version, sets "What's New", and **submits it for App Review**.

> **Auto-submit means submitted for review, not live.** Apple and Google still review every release. With the current settings, each store releases it automatically once approved:
> - iOS uses `automatic_release`.
> - Android uses release status `completed`. If Managed Publishing is on in Play Console, Android releases wait for you instead.

## How to release

1. Set the new marketing version in `mobile/app.json` (for example `"version": "1.0.4"`). Merge that change to `master`.
2. Create an **annotated** tag on that `master` commit. The tag message becomes the App Store "What's New" text:
   ```bash
   git checkout master && git pull
   git tag -a v1.0.4 -m "Badges, streaks and nicknames.
   Clearer messages when a pharmacy address can't be confirmed."
   git push origin v1.0.4
   ```
3. Open **Actions → Mobile release** and wait for the run to pause at **Approve store submission**. Click **Review deployments → Approve**.

**Build without submitting:** put `[skip-submit]` anywhere in the tag message. The builds run, and the approval and submit jobs are skipped.

The run stops early, with a clear error, if any of these is true:
- the tag doesn't match `app.json`
- the tag is lightweight (has no message)
- the tagged commit isn't on `master`
- the message is empty or over 4000 characters
- a build fails
- the iOS version is already live or already waiting for review

**If something fails after the builds:** fix the cause, then use **Re-run failed jobs**. This reuses the finished builds and doesn't run a second upload, which Apple and Google would reject.

## Secrets and settings

Everything goes in GitHub. Open **repo → Settings → Secrets and variables → Actions → New repository secret**.

| Name | What it is | Where to get it |
|---|---|---|
| `EXPO_TOKEN` | Lets CI run `eas build` and `eas submit` as you. | expo.dev → account **maniacalengineer** → Settings → **Access tokens** → Create token. A robot user's token also works. |
| `ASC_KEY_ID` | App Store Connect API key ID, e.g. `2X9R4HXF34`. | App Store Connect → **Users and Access → Integrations → App Store Connect API → Team Keys**. Generate a key with the **App Manager** role. The ID is shown in the table. |
| `ASC_ISSUER_ID` | Issuer ID, a UUID. | The same page, shown above the keys table. |
| `ASC_KEY_P8` | The full contents of `AuthKey_<KEYID>.p8`, including the `-----BEGIN PRIVATE KEY-----` and `-----END PRIVATE KEY-----` lines. | The **Download** link next to the new key. Apple lets you download it **only once**, so keep a copy in your password manager. Paste the whole file as the secret value. |

**No secret is needed for the Google Play key.** `eas submit` uses the service-account key already stored on EAS. You can see it at expo.dev → project **mobile** → Credentials → Android → `com.medscout.app` → *Google Service Account Key for Play Store Submissions* (`eas-499@bjjscrape…`). This keeps it out of both the repo and GitHub.

To use a key file instead, set `"serviceAccountKeyPath": "$GOOGLE_SERVICE_ACCOUNT_KEY_PATH"` in the `android` submit profile. Then add a workflow step that writes a `GOOGLE_SERVICE_ACCOUNT_JSON` secret to that path. Don't do this while the EAS-stored key works.

**The iOS upload in `eas submit`** uses the App Store Connect credentials EAS already has for this app. You set those up during the first manual submission. Fastlane uses its own key from the secrets above, so Apple ID passwords and 2FA are never involved.

**Environment `store-release`** (repo → Settings → **Environments** → New environment):
- **Required reviewers:** add yourself.
- **Deployment branches and tags:** choose *Selected branches and tags*, then add the tag rule `v*` and the branch rule `master`. The `master` rule is needed for dry runs.

## One-time setup checklist

- [ ] Create the App Store Connect API key with the **App Manager** role, and save the `.p8` in your password manager.
- [ ] Add the GitHub secrets `EXPO_TOKEN`, `ASC_KEY_ID`, `ASC_ISSUER_ID` and `ASC_KEY_P8`.
- [ ] Create the `store-release` environment with yourself as required reviewer and the `v*` / `master` rules.
- [ ] Optional but recommended: add a **tag ruleset** (repo → Settings → Rules → Rulesets → New tag ruleset). Target `v*` and restrict creation to you, so nobody else with write access can start a release.
- [ ] Play Console → MedScout → **Publishing overview**: decide on **Managed publishing**. Off means approved updates go live automatically; on means they wait for you to click Publish.
- [ ] App Store Connect → MedScout → **App Information**: confirm the *Content Rights* answer. The lane sends "contains third-party content" = yes. Also check that **App Privacy** is complete, because submissions fail if it isn't.
- [ ] Google Cloud Console: restrict the Google Maps API key in `mobile/app.json` to Android apps with package `com.medscout.app` and your signing SHA-1. This repo is public, and the key also ships inside the app.
- [ ] Do the dry run below before the first real tag.

## Submission answers the lane sends to Apple

These are set in `mobile/fastlane/Fastfile` as `SUBMISSION_INFORMATION` and `AUTOMATIC_RELEASE`:
- **Export compliance:** no non-exempt encryption. This is also declared in the app binary through `ITSAppUsesNonExemptEncryption: false` in `app.json`.
- **Content rights:** contains third-party content, and you have the rights to it.
- **Advertising identifier (IDFA):** no longer asked at submission. MedScout has no ads or tracking SDKs.
- **Release:** automatic after approval. Set `AUTOMATIC_RELEASE = false` to release manually.

Store metadata and screenshots are **not** changed. `deliver` only uploads "What's New" (to every language the current version has) and the release type.

## Dry run (do this first)

1. Merge this workflow to `master`. Manual runs only work for workflows on the default branch.
2. **Actions → Mobile release → Run workflow** on `master`. Optionally change the release notes text.
3. The run does the following:
   - Builds both platforms with the production profile. This uses real build numbers.
   - Pauses for approval. Approving it also tests the approval gate.
   - Submits Android to the **internal** track, not production.
   - Uploads iOS to **TestFlight**.
   - Runs the Fastlane lane with `dry_run:true`. The lane authenticates with your API key, waits for the build to finish processing, and prints the exact plan: the version, build, languages and answers it would send. **Nothing is submitted for review, and nothing in App Store Connect changes.**
4. If `app.json` is still on a version that's already live (for example 1.0.3), the lane prints "a real release would stop here". That's expected and shows the safety check works.

You can also test the lane locally, read-only, from `mobile/`. Use a build number that already exists in App Store Connect:

```bash
bundle install
export ASC_KEY_ID=... ASC_ISSUER_ID=... ASC_KEY_P8="$(cat ~/path/AuthKey_XXXX.p8)"
bundle exec fastlane ios submit_review version:1.0.3 build_number:17 notes_file:/dev/null dry_run:true
```
