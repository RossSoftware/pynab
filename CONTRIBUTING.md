# Contribution guidelines

Thank you so much for contributing to the project. All contributions are
welcome. Please take a moment to review these guidelines. Following them will
ensure the contribution process is easy and effective for everyone involved.

This fork runs Pynab on Debian 13 (Trixie) with Python 3.13, and still on
Debian 12 (Bookworm) with Python 3.11. Its development branch is `trixie`;
`release` is the branch used for published images, and a manual build on
`releng` creates a draft prerelease. The `bookworm` branch is frozen at
v1.0.2+wz1.0.0.
Release tag builds make `zero2_dietpi` for the Raspberry Pi Zero 2 W (32 bits,
armv7l). Manually running the image workflow also builds `zero_dietpi` for
the Raspberry Pi Zero W. The 32-bit v1.0.2+wz2.1.0 image has been tested on
one rabbit.
The former 64-bit Zero 2 W image is no longer built or supported. Further
reports are welcome on
[#4](https://github.com/Wulfaz/pynab/issues/4).
Problems that also happen on the [original project](https://github.com/nabaztag2018/pynab)
are best reported there too.

## How to contribute to Pynab

### Reporting bugs

Please **Check [existing issues](https://github.com/Wulfaz/pynab/issues)** to make sure the
bug was not already reported. If you are running latest release, make sure the
bug was not fixed on `trixie` branch by checking closed issues as well.

If you're unable to find an open issue addressing the problem,
[open a new one](https://github.com/Wulfaz/pynab/issues/new). Be sure to include as much
relevant information as possible, ideally providing a reproduceable test case
demonstrating the expected behavior that is not occurring.

### New features or changes to existing features

If have new ideas but lack the skills to implement them, please discuss them
on the [community forum](https://tagtagtag.fr/forum/). Ideas that demonstrate
a strong community demand are more likely to find skilled developers willing
to implement them.

Please note that services can be added without being integrated to pynab base
project and could simply exploit the [Nabd protocol](PROTOCOL.md) and be installed separately.

If you intend to add a new feature or change an existing one, please engage
discussion first about what you are proposing by filing
[a new issue](https://github.com/Wulfaz/pynab/issues/new) or discussing it on the
[community forum](https://tagtagtag.fr/forum/).

### Submitting patches

Please open a new GitHub pull request with the patch, against the `trixie`
branch. Before submitting, please
read the guide below about developing. We are more likely to accept
patches for existing issues / enhancements.

### Your first code contribution

Unsure where to begin contributing to Pynab? You can start by looking at issues
tagged [`good first issue`](https://github.com/nabaztag2018/pynab/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
They have been especially selected as they seem not too difficult at first
sight.

## How to work with GitHub and Pull Requests

You can develop directly on your rabbit (Raspberry Pi) that you have of course
configured with ssh access (make sure you changed the default password). We
use editors with SFTP support.

On DietPi images, Pynab lives in `/opt/pynab` and belongs to the `dietpi` user:
run the git commands and `upgrade.sh` below as that user (for instance with
`sudo -u dietpi`), not as `root`, or the next upgrade will fail on files owned
by `root`.

If you haven't done so yet, fork the repository on GitHub, then add this fork
to your rabbit's repository.
```
cd /opt/pynab
git remote add fork https://github.com/YOUR_GITHUB_USERNAME/pynab.git
```

To develop your code, create a local branch with a name that makes sense.
```
git fetch origin
git checkout -b feature-name origin/trixie
```

At anytime, you can run tests locally (on the rabbit) by first stopping pynab
and services. Hardware tests require root access. Never skip `stop_all`: the
tests use the same network port as the running `nabd`, and one of them would
reboot your rabbit.
```
sudo ./venv/bin/python manage.py stop_all
sudo ./venv/bin/pytest
sudo ./venv/bin/python manage.py start_all
```

The redesigned Home, Services, NFC, Warren and System pages use the Bootstrap 5
base and local assets in `nabweb/static/nabweb/redesign/`. Legacy pages still
use Bootstrap 4; keep the two bases separate. Shared location, time zone and
language settings are available in System.
The redesigned pages do not link to the legacy Home, Services or Updates pages;
their routes remain available for direct access. System's Network section reads
the active Wi-Fi SSID from NetworkManager using `nmcli`, without rescanning.

NFC setup reuses each service's RFID data form. Radio, Webhook and IFTTT store
their settings by tag ID after the tag write succeeds; a failed settings save
can be retried without rewriting the tag. An unconfirmed write requires a new
scan before retrying.

Before committing your code, make sure the style is conforming by running pre-commit
```
./venv/bin/pre-commit
```

Once you are happy with the result, rebase and push it to a dedicated branch on
your own GitHub fork.
```
git fetch origin
git rebase origin/trixie
git push fork HEAD:feature-name
```

GitHub will display the URL to create a pull request, with a git message such
as:
```
remote:
remote: Create a pull request for 'branch-name' on GitHub by visiting:
remote:      https://github.com/user/pynab/pull/new/branch-name
remote:
```
Then create your pull request, adding relevant comments.
If your pull request is related to an open issue *XXX*, make sure your initial comment
starts with *Resolves #XXX*, so that the pull request is automatically linked to the issue.

GitHub Actions covers code style, code quality and unit tests (Python 3.11
and 3.13). On a release tag, the image workflow tests and builds Trixie on an
emulated Raspberry Pi Zero 2 W; manual runs also test and build for the Zero W.
Failures for either selected target fail the workflow.

If tests fail, fix them and push to the branch, either with new commits or
by amending. Once tests pass, your request will be reviewed.

At any time, if you did commit your changes, you can go back to `trixie` with:
```
git fetch origin
git checkout trixie
bash upgrade.sh
```

The last command is required to run a full upgrade for any changes in localized
messages, drivers and dependencies.

## Creating a release

These steps assume `origin` is `RossSoftware/pynab` and GitHub Actions is
enabled for the repository.

1. Complete all commits on `trixie` and push them:
   ```sh
   git push origin trixie
   ```
   Check that the tests pass before releasing.

2. After all commits are complete and tests pass, fast-forward the fork's
   `release` branch and create and push a new tag on the same commit. For
   example, for version `v1.0.2+rs0.3.0`:
   ```sh
   git push origin trixie:release
   git tag v1.0.2+rs0.3.0 trixie
   git push origin v1.0.2+rs0.3.0
   ```
   Replace the example version with the new release version. Pushing
   `release` immediately makes the new code available to rabbits tracking
   that branch. GitHub may suggest a pull request to the parent repository;
   that is optional and is not part of this release process.

   The tag starts the image build and creates a draft release. Keep `release`
   unchanged until the build finishes: the image setup clones that branch,
   not the tag. Branch pushes do not start image builds.

3. Check the [image workflow](https://github.com/RossSoftware/pynab/actions/workflows/ross-pynab-images.yml).
   To include a Zero W image, wait for the automatic build to finish, then
   manually run the workflow on the release tag before publishing the draft:
   ```sh
   gh workflow run ross-pynab-images.yml --ref v1.0.2+rsX.Y.Z
   ```
   Test the resulting images on a rabbit, add release notes to the
   [draft release](https://github.com/RossSoftware/pynab/releases), and
   publish it.

Do not re-push or rerun a published release tag: the build can replace its
images and overwrite its release notes. Manually running the workflow on
`releng` creates or updates a separate `latest` draft prerelease.

## How to test a contributor Pull Request

1. Note the number *XXX* of the PR to test from the [Pull requests page](https://github.com/Wulfaz/pynab/pulls).

2. Go to the pynab folder on your rabbit: `cd /opt/pynab` (or `cd $HOME/pynab` on older images)

3. Checkout *PR #XXX* to a new local branch *prxxx* (see [Checking out GitHub pull requests locally](https://docs.github.com/en/github/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/checking-out-pull-requests-locally))

4. Switch to this branch: `git checkout prxxx`

5. Prepare Pynab environment for testing:
    - if needed (when PR has changes in drivers, dependencies, data models or localisation messages) do a full upgrade: `bash install.sh --upgrade`
    - otherwise just restart the Pynab services: `sudo ./venv/bin/python manage.py stop_all && sudo ./venv/bin/python manage.py start_all`

6. Do your tests...

7. Switch back to the default branch: `git checkout trixie`

8. Rollback Pynab environment:
     - if needed (when PR had changes in drivers, dependencies, data models or localisation messages) do a full upgrade: `bash upgrade.sh`
     - otherwise just restart the Pynab services: `sudo ./venv/bin/python manage.py stop_all && sudo ./venv/bin/python manage.py start_all`

9. All done! You can delete your test branch: `git branch -D prxxx`

Then add comments on Pull Request as appropriate.
