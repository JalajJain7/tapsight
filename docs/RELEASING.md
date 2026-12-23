# Releasing tapsight

## Every release

1. Set the version in `library.properties`, `library.json`, `idf_component.yml`,
   `host/pyproject.toml`, `host/src/tapsight/__init__.py` and
   `TAPSIGHT_VERSION` in `src/tapsight.h` and `src/tapsight_idf.h` (CI's
   "Registry packages" job fails if they disagree), and move the changelog's
   Unreleased items under the new version.
2. On GitHub: Releases > Draft a new release, tag `vX.Y.Z` on `main`, paste
   the notes, Publish. This works from a phone.

Publishing the release then sends it everywhere it is listed:

| Where | How | Needs |
|---|---|---|
| PyPI (`pip install tapsight`) | `publish.yml` | trusted publishing, set up |
| PlatformIO registry | `publish-registries.yml` | secret `PLATFORMIO_AUTH_TOKEN` |
| ESP Component Registry | `publish-registries.yml` | secret `IDF_COMPONENT_API_TOKEN` |
| Arduino Library Manager | the registry reads new tags by itself, about once an hour | listed once (below) |

A registry whose secret isn't saved is skipped with a notice, so the release
still goes out everywhere else. Both registry jobs can be run again by hand
from the Actions tab.

## One-time setup

**PlatformIO** (on a computer with PlatformIO installed):

1. `pio account register` (or `pio account login` if you have an account).
2. `pio account token`, then save what it prints as the repository secret
   `PLATFORMIO_AUTH_TOKEN` (Settings > Secrets and variables > Actions).

**ESP Component Registry** (works from a phone):

1. Sign in at https://components.espressif.com with GitHub.
2. Under your profile, create an API token that can upload, and save it as
   the repository secret `IDF_COMPONENT_API_TOKEN`.
3. The workflow uploads to the namespace `jalajjain7`, and the ESP-IDF
   example depends on `jalajjain7/tapsight`. If the registry gives you another
   namespace, set the repository variable `ESP_REGISTRY_NAMESPACE` to it and
   change the dependency name in `examples/esp-idf/row_reader/main/idf_component.yml`.

**Arduino Library Manager** (works from a phone, once there is a release):

1. Open https://github.com/arduino/library-registry, open
   `repositories.txt` and choose Edit (the pencil). GitHub makes a copy in
   your account.
2. Add this line at the end: `https://github.com/JalajJain7/tapsight`
3. Propose the change and open the pull request. The registry's bot checks
   the library (CI's "Arduino Library Manager rules" step runs the same
   checks) and merges it. Later releases need nothing.
