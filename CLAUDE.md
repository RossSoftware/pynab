# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Pynab drives Nabaztag (v1) and Nabaztag:tag (v2) rabbits fitted with a TagTagTag card on a Raspberry Pi Zero W (ARMv6, one core, 512 MB) or Zero 2 W. This fork (Wulfaz/pynab) runs it on DietPi / Debian 13 Trixie (system Python 3.13, kernel 6.18, PostgreSQL 17) and still supports Debian 12 Bookworm (Python 3.11, kernel 6.12), with Django 5.2 on both. README.md (French) and CONTRIBUTING.md (English) are the user and contributor docs; `index.md` is a symlink to README.md for GitHub Pages.

## Branches and releases

- `trixie`: development branch and GitHub default since v1.0.2+wz2.0.0. A push runs the Python 3.11 and 3.13 tests and builds the Trixie images (no release).
- `bookworm`: frozen at v1.0.2+wz1.0.0 (Bookworm image), kept for reference.
- `releng`: release branch, fast-forwarded from `trixie`. A push builds the images and creates a **draft prerelease** tagged `latest`.
- `release`: what published images and community rabbits follow (the web upgrade page warns when a rabbit does not track `origin/release`). Fast-forward it from `trixie`, then push a tag: `git push fork trixie:release`, then `git tag vX.Y.Z+wzA.B.C && git push fork <tag>`. A tag builds the image and a full release (NabBlockly from `master` on Erlang/OTP 24+).
- Images: every build makes `pynab-<name>-zero_dietpi.img.xz` (Pi Zero W, DietPi RPi1-ARMv6, the tested one) and two experimental Pi Zero 2 W images (#4), `zero2_dietpi` (DietPi RPi2-ARMv7, armv7l, Debian armhf) and `zero2_64_dietpi` (DietPi RPi234-ARMv8, aarch64). Nobody here owns a Zero 2 W: these are only checked in QEMU. Their jobs have `continue-on-error`, so their failure does not block the Zero W image or the release.
- Versions: `v<upstream base>+wz<fork version>`. The upstream base stays `1.0.2` until upstream releases again. `wz1.x.y` = Bookworm fixes and features, `wz2.0.0` = Trixie, `wz3.0.0` = Forky.
- `fl`: f-laurens' branch (Bullseye, Python 3.9), the base of this fork. `nabaztag2018/pynab` is the original upstream.
- Releases (`softprops/action-gh-release`, pinned by SHA in `arm-runner.yml`; it replaced `marvinpinto/action-automatic-releases` in Dec. 2026):
  - A `releng` build moves the `latest` tag to its commit and creates or updates the single `latest` draft prerelease: it reuses the existing draft, replaces its images and rewrites its notes. Notes = the commits since the last `v*` tag (`git log`) + GitHub's generated notes (merged PRs, "Full Changelog" link). Do not edit these notes by hand: the next `releng` build overwrites them.
  - A tag build creates a **draft** release for the tag with the same kind of notes (commits since the previous `v*` tag). Add the hand-written notes on top, then publish it after a test on a rabbit (`gh api -X PATCH .../releases/<id> -f tag_name=<tag> -F draft=false -f make_latest=true`).
  - Always pass `tag_name` when PATCHing a draft: a PATCH without it detached the draft from its tag.
  - Pushing `releng` and a tag on the same commit builds two images; for a release, cancel the `releng` Build run (its notes would be empty, its images duplicate the tag's).
  - Never re-push or re-run a release tag: the tag build would find the published release, replace its images and overwrite its hand-written notes.
  - Draft release URLs are `/releases/tag/untagged-*`; find drafts with `gh api repos/Wulfaz/pynab/releases`.

## Commands

Lint (CI runs it on `releng`). Use the pinned black from requirements.txt: newer black versions rewrite unrelated lines (e.g. lowercase hex escapes).

The CI lint (`python-lint.yml`, on `releng` and tags) does not use these pins: `ricardochaves/python-lint@v1.4.0` runs its own black 21.12b0. Code must pass both black versions. When they disagree (long conditions, an annotated assignment with a trailing comment), rewrite the line rather than reformat it. Check with `pip install black==21.12b0 'click<8.1'` in a separate venv.

```sh
black -l 79 nab*            # black==24.10.0
isort -l 79 --profile black nab*
flake8 nab*                 # .flake8: max 79, ignores E203/E501
mypy nab*                   # django-stubs plugin, see pyproject.toml
```

Full test suite: it needs PostgreSQL (role `pynab` with CREATEDB), the Kaldi libraries and models, and trained snips NLU engines. `.github/workflows/tests-py311.yml` is the reference setup; running it in CI is usually simpler than locally.

```sh
PGPASSWORD=pynab PGHOST=localhost PGPORT=5432 pytest
PGPASSWORD=pynab PGHOST=localhost pytest nabweatherd/tests/nabweatherd_test.py::TestNabWeatherd::test_aliases
```

Tests that do not touch Django or nabd's port (e.g. `nabd/tests/rfid_test.py`) also run with plain `python3 -m unittest nabd.tests.rfid_test`.

**Never run pytest on a rabbit whose services are running.** The test suite's mock nabd listens on nabd's real port (10543). With the real nabd up, `nabd_test.test_shutdown_api_method` sends it a real reboot and most tests fail. On a rabbit, stop everything first (`sudo ./venv/bin/python manage.py stop_all`, then `start_all` afterwards), or test in CI.

On a rabbit, `/opt/pynab` belongs to `dietpi`: run git and upgrades as that user (`cd /opt/pynab && sudo -u dietpi bash upgrade.sh`). Running them as root leaves root-owned files that break the next pull or upgrade.

## Architecture

- **`nabd`** is the only process that touches the hardware: ears, LEDs, sound, button, RFID, microphone. `nabio_hw.py` is used on a Pi Zero and `nabio_virtual.py` everywhere else, so nabd runs on a laptop. It serves a JSON-lines protocol over TCP port 10543, documented (in French) in `PROTOCOL.md`: services send `info`, `message`, `command`, `mode` packets and receive events (`button_event`, `ear_event`, `rfid_event`, `asr_event`, ...).
- **Services** (`nab8balld`, `nabclockd`, `nabweatherd`, `nabradio`, ...) are both a Django app and a daemon:
  - `<name>.py` subclasses `NabService`, `NabRecurrentService` or `NabRandomService` from `nabcommon/nabservice.py`, connects to nabd and implements `process_nabd_packet`.
  - `models.py` holds the configuration as a singleton model, edited from `nabweb`. On save, the web view signals the daemon (SIGUSR1) and the daemon re-reads it (`reload_config`).
  - `<name>.service` is the systemd unit. `install.sh` starts every `*/*.service`.
  - `nlu/intent_{fr,en}.yaml` are the voice intents. At install they are merged into one snips NLU engine per language (`nabd/nlu/`).
  - Other folders: `sounds/`, `locale/` (gettext), `templates/`, and `rfid_data.py` for the data stored on a tag.
  - A new service must also be added to `INSTALLED_APPS` in `nabweb/settings.py`, and to `TAG_APPLICATIONS` in `nabd/rfid.py` if it handles tags.
- **`nabweb`** is the Django configuration site (gunicorn behind nginx). Its views talk to nabd over the same protocol, e.g. RFID tag reading and writing in `nabweb/views.py`.
- **Tags:** nabd keeps the Karotz type and color of ST25TB tags (block 7, `nabd/rfid_st25tb.py`) and then writes pynab's header from block 8. `nabweb/tag_pictures.py` is the picture catalog of the NFC page and the Karotz color → picture matches; picture numbers are written on tags, so never renumber one. The page's "My tags" list (model `nabweb.Tag`) only holds tags written from it.
- **Speech:** Kaldi ASR with grammar-adapted FR/EN models (`asr/`, `nabd/asr.py`), then snips NLU (`nabd/nlu.py`). Both depend on wheels rebuilt for Python 3.11/3.13 and armv6l (py-kaldi-asr, snips-nlu-parsers/utils forks on GitHub releases). `requirements.txt` selects them with platform and Python-version markers.
- **Kernel drivers** are built on the rabbit against the running kernel: `wm8960` (sound), `tagtagtag-ears`, `cr14` (v2 RFID reader) and `st25r391x` (2022 NFC card), all from the Wulfaz forks, branch `kernel-6.18` (builds on 6.12 and 6.18). Upgrades switch existing clones to these branches. `install.sh` clones, builds and installs them. `upgrade.sh` reboots the rabbit when a driver was rebuilt. `install.sh` also installs `nabboot/pynab-drivers` as kernel image and headers hooks (`/etc/kernel/postinst.d`, `/etc/kernel/header_postinst.d`): apt rebuilds the drivers for a new kernel (~15 min on a Pi Zero), once per kernel upgrade, log of the last build in `/var/lib/pynab-drivers/build.log` (DietPi keeps `/var/log` in RAM). The hook must always exit 0 (apt runs hooks with `--exit-on-error`).
- **Pynab CLI** (`/opt/pynab_cli`, linked into `~/bin`) comes from the `Wulfaz/pynab_cli` fork, branch `release`: its `rebuild_pynab_drivers` clones the Wulfaz driver forks. Upgrades move clones of `f-laurens/pynab_cli` to the fork.

## Install and image scripts

- `install.sh` installs or upgrades pynab on a rabbit: venv, pip, migrations, gettext, NLU training, nginx, drivers, systemd. Its modes are `--upgrade`, `--makerfaire2018`, `ci-chroot` and `ci-chroot-test`.
- `upgrade.sh` runs `git pull`, then `install.sh --upgrade`; the web interface's update button uses it. pip re-downloads the GitHub-hosted wheels on every run, so a bad Wi-Fi link makes it fail half-way with all services stopped. Re-run it, or start the services the way the end of `install.sh` does.
- `setup` builds the release images inside `pguyot/arm-runner-action` (QEMU arm1176, cortex-a7 or cortex-a53, DietPi Trixie bases); see `.github/workflows/arm-runner.yml`.
- The Pi Zero W has a single core: anything timing-sensitive (RFID polling, sound start, ASR) can be delayed by other work in nabd's event loop.

## Porting to a new Debian release

What the Trixie port (wz2.0.0, `git diff v1.0.2+wz1.0.0..v1.0.2+wz2.0.0`) had to touch, as a checklist for the next one (Forky, wz3.0.0):

- CI: the DietPi base image URLs in `arm-runner.yml` (`DietPi_RPi1-ARMv6-<Release>.img.xz`, `DietPi_RPi2-ARMv7-<Release>.img.xz` and `DietPi_RPi234-ARMv8-<Release>.img.xz`, test suite and image jobs), the branch lists in `arm-runner.yml` and `tests-py311.yml`, the Python version matrix in `tests-py311.yml`, and a quick driver build job (`drivers-trixie.yml`, same three base images, kernels rpi-v6, rpi-v7 and rpi-v8).
- `install.sh`: the `VERSION_CODENAME` branches that pick the system Python, Kaldi's tarball (Trixie reuses the raspbian12 armv6l one, raspbian12 armv7l for DietPi's Debian armhf ARMv7 image, debian12 aarch64) and its OpenBLAS fix-up, packages that disappeared (apt candidate checks), systemd directories that disappeared.
- `setup`: kernel headers package, packages, rebar3 version for the Erlang/OTP release, driver branches.
- `requirements.txt`: `python_version` markers for the new Python (Django, NLU stack, pyalsaaudio, mypy/django-stubs), and py-kaldi-asr wheels for it (cp3XX armv6l/armv7l/aarch64, Wulfaz/py-kaldi-asr releases). The snips-nlu-parsers/utils fork wheels are `py3-none` and need no rebuild, unless their Rust/Python build breaks.
- Kernel drivers (wm8960, tagtagtag-ears, cr14, st25r391x): a Wulfaz fork branch that builds on the new kernel and the previous one.
- Native libraries loaded through ctypes or old C modules (libmpg123's 64-bit `off_t`, glibc execstack): test sound, voice and RFID on a rabbit, not only CI.
- Docs: README (fr), CONTRIBUTING, this file, release notes. Then the branch switch: new development branch as GitHub default, previous one frozen.

## Trixie specifics

- libmpg123 on armhf is built with a 64-bit `off_t` (time64 transition) and only exports `mpg123_open_64`, `mpg123_decode_frame_64`, ...: nabd uses `nabd/mpg123_compat.py` instead of the `mpg123` module directly. Without it the rabbit is silent (`undefined symbol: mpg123_open`).
- glibc 2.41 refuses to load libraries that ask for an executable stack: `install.sh` runs `asr/clear_execstack.py` on Kaldi's bundled OpenBLAS. Kaldi itself reuses the raspbian12 armv6l tarball.
- `libatlas-base-dev` no longer exists (`install.sh` checks the apt candidate); pyalsaaudio is 0.11.0 on Python 3.13 (0.9.0 does not build).
- There is no supported in-place Bookworm → Trixie OS upgrade: Bookworm rabbits get the new code through `upgrade.sh`, users reflash to get Trixie.
- Voice: opening the capture device takes ~1.4 s after the listen sound, so speech starting right after it is cut (known limitation, also on Bookworm, not treated as a bug).
