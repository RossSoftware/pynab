# Nabaztag in Python for Raspberry Pi

[![python-lint](https://github.com/RossSoftware/pynab/actions/workflows/python-lint.yml/badge.svg?branch=releng)](https://github.com/RossSoftware/pynab/actions/workflows/python-lint.yml)
[Image builds](https://github.com/RossSoftware/pynab/actions/workflows/ross-pynab-images.yml)
[![tests](https://github.com/RossSoftware/pynab/actions/workflows/tests-py311.yml/badge.svg?branch=trixie)](https://github.com/RossSoftware/pynab/actions/workflows/tests-py311.yml)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Twitter](https://img.shields.io/twitter/follow/nabaztagtagtag?label=Follow&style=social)](https://twitter.com/nabaztagtagtag)

## Purpose of this fork

This fork adds **multi-rabbit cohabitation** features so multiple Nabaztag rabbits can coordinate their activities.

## Boards

This system is designed for two boards for **Nabaztag** (v1) and **Nabaztag:Tag** (v2):
- A board made for [Maker Faire 2018](https://paris.makerfaire.com/maker/entry/1285/), which works only with Nabaztag (without microphone or RFID).
- A newer board offered through the [May 2019](https://fr.ulule.com/le-retour-du-nabaztag/) and [October 2021](https://fr.ulule.com/l-eternel-retour-du-nabaztag/) Ulule campaigns, which works with both Nabaztag and Nabaztag:Tag. The microphones are on the board, allowing Nabaztag v1 rabbits to use voice recognition too.

Schematics and manufacturing files for both boards are in the [hardware](https://github.com/nabaztag2018/hardware) repository: [`RPI_Nabaztag`](https://github.com/nabaztag2018/hardware/blob/master/RPI_Nabaztag.PDF) (2018) and [`tagtagtag_V2.0`](https://github.com/nabaztag2018/hardware/tree/master/tagtagtag_V2.0) (2019), respectively.

## Images

The [RossSoftware/pynab releases](https://github.com/RossSoftware/pynab/releases) provide [DietPi](https://dietpi.com/) images with Pynab preinstalled, tested on a Raspberry Pi Zero W in both a Nabaztag and a Nabaztag:tag:
- Since v1.0.2+rs0.0.1: Debian 13 (Trixie), Python 3.13, kernel 6.18.
- Historical Wulfaz releases: v1.0.2+wz2.0.0 (Trixie) and v1.0.2+wz1.0.0 (Debian 12/Bookworm).

Pushing a release tag builds the Raspberry Pi Zero 2 W image; manually running the image workflow also builds the Zero W image. Images are named `pynab-<version>-<board>.img.xz`. Latest release: [v1.0.2+rs0.0.2](https://github.com/RossSoftware/pynab/releases/tag/v1.0.2%2Brs0.0.2).
- [`pynab-v1.0.2+rs0.0.2-zero_dietpi.img.xz`](https://github.com/RossSoftware/pynab/releases/download/v1.0.2%2Brs0.0.2/pynab-v1.0.2%2Brs0.0.2-zero_dietpi.img.xz): Raspberry Pi Zero W (tested on hardware).
- [`pynab-v1.0.2+rs0.0.2-zero2_dietpi.img.xz`](https://github.com/RossSoftware/pynab/releases/download/v1.0.2%2Brs0.0.2/pynab-v1.0.2%2Brs0.0.2-zero2_dietpi.img.xz): Raspberry Pi Zero 2 W, 32-bit (armv7l).

The 64-bit Zero 2 W image from earlier releases is no longer supported or built. An SD card prepared for a Zero W is not suitable for a Zero 2 W, or vice versa, because the kernels, drivers and Python packages differ. Flash the image for your board. Please report your results, successful or not, in [RossSoftware/pynab issues](https://github.com/RossSoftware/pynab/issues).

Before flashing the card, read the release's "Before you start" section for default login credentials, the DietPi setup wizard on first SSH login, and hostnames for multiple rabbits on the same network.

On the **System Information** page, you can optionally give each rabbit a
friendly name and set its Raspberry Pi hostname separately. Use a unique
hostname for each rabbit on the network; changing it may require reconnecting
using the new name. A named rabbit advertises its friendly name to other
Pynab rabbits on the local network; clearing the name disables discovery.

Under **System → Status**, the microphone controls adjust capture gain and
provide a live level meter during a five-second test. The test plays the
recording through the rabbit and discards it afterwards; it is not sent to
the browser. Start with a moderate gain and lower it if the clipping warning
appears. The test temporarily occupies the rabbit, so try again when it is
idle. Anyone with access to the configuration site can start the test.

### Warren

To set up a Warren, first give each rabbit a friendly name on **System
Information**. On one rabbit, open the **Warren** page and select **Create
Warren**. Copy the Warren code shown there, then enter it on the **Warren**
page of each other rabbit and select **Join Warren**. The page lists
discovered rabbits, even those outside the Warren.

Each Warren elects a coordinator and queues background audio so that its
rabbits normally take turns. For hourly chimes, one eligible rabbit is chosen
at random. Rabbits outside a Warren continue to work independently.

Discovery uses IPv4 UDP broadcast and requires the rabbits to be on the same
local broadcast network; guest Wi-Fi or client isolation may prevent it.
Names, identifiers and Warren codes are visible on that network. The code is
not a password and the protocol does not authenticate peers: use a trusted
network. The daemon uses UDP port 10544 and a local-only TCP port 10545.
During network or daemon failures, rabbits fall back to independent playback,
so overlap or duplicate chimes can occur. Interactive book playback, voice
and RFID feedback, voice-requested time announcements, and radio bypass
coordination to remain responsive; these can overlap other audio.
Background audio may wait briefly after a coordinator change.
After a three-minute wait, audio without an earlier expiry falls back to local
playback even if the coordinator is still busy.

Only scheduled chimes for the same actual minute are grouped, so rabbits with
different local time zones announce independently if their hourly boundaries
do not coincide. Rabbit clocks should be synchronized.

Warren has been deployed on two physical rabbits and works well there.

A rabbit running Bookworm receives new Pynab versions through the usual update process (the code works on both Debian versions), but its operating system stays on Bookworm. To move to Trixie, flash the new image: an in-place OS upgrade from Bookworm to Trixie is not supported.

Older images (Raspberry Pi OS or DietPi on Bullseye) remain available from the [original repository](https://github.com/nabaztag2018/pynab/releases).

Current releases (>0.7.x) do not work with the 2018 boards (see [nabaztag2018/pynab#44](https://github.com/nabaztag2018/pynab/issues/44)).

## Installation on Raspberry Pi OS or DietPi (for developers!)

### 0. Make sure the system is up to date

The installation script requires a system based on Debian 13 (Trixie) with Python 3.13, or Debian 12 (Bookworm) with Python 3.11. These are the two versions tested by this fork's continuous integration; images are built on Trixie.

The script still accepts Debian 11 (Bullseye) with Python 3.9 and Debian 10 (Buster) with Python 3.7 ([Raspberry Pi OS Legacy](https://www.raspberrypi.com/software/operating-systems/#raspberry-pi-os-legacy)), but without guarantees.

The kernel headers installed via `apt-get` must match the installed kernel version.

```sh
sudo apt-get update
sudo apt-get upgrade
```

### 1. Configure the sound, ear and RFID reader drivers, then reboot

- Sound: the driver depends on your TagTagTag board:
   - Maker Faire 2018 board: [HiFiBerry driver](https://web.archive.org/web/20170914003528/support.hifiberry.com/hc/en-us/articles/205377651-Configuring-Linux-4-x-or-higher)
   - Ulule 2019 board: [WM8960 driver - kernel-6.18 branch](https://github.com/Wulfaz/wm8960/tree/kernel-6.18)

 - Ears: [tagtagtag-ears driver - kernel-6.18 branch](https://github.com/Wulfaz/tagtagtag-ears/tree/kernel-6.18)

 - RFID reader:
   - [CR14 driver - kernel-6.18 branch](https://github.com/Wulfaz/cr14/tree/kernel-6.18) (Nabaztag:tag only; not required on Nabaztag v1, but installed by updates). It fixes tag reading with 6.x kernels.
   - [st25r391x driver - kernel-6.18 branch](https://github.com/Wulfaz/st25r391x/tree/kernel-6.18) (2022 NFC board for Nabaztag and Nabaztag:tag).

These `kernel-6.18` branches are forks of the original drivers by [pguyot](https://github.com/pguyot) and build with the Trixie (6.18) and Bookworm (6.12) kernels. The installation script clones and builds them.

Kernel headers are required to build the drivers. On Trixie and Bookworm, the package must match the installed kernel (`linux-image-rpi-v6` → `linux-headers-rpi-v6`):
```sh
sudo apt-get install gcc make device-tree-compiler linux-headers-rpi-v6
```
On older versions, the package is called `raspberrypi-kernel-headers`.

### 2. Install PostgreSQL and the required packages

```sh
sudo apt-get install postgresql libpq-dev git python3 python3-venv python3-dev gettext nginx openssl libssl-dev libffi-dev libmpg123-dev libasound2-dev libatlas-base-dev libgfortran5 libopenblas-dev liblapack-dev zram-tools
```
On Trixie, `libatlas-base-dev` is no longer available: remove it from the list (the installation script does not need it).

On DietPi, the following packages are also required:
```sh
sudo apt-get install alsa-utils xz-utils avahi-daemon
```

### 3. Get the code

```sh
git clone -b trixie https://github.com/RossSoftware/pynab.git
cd pynab
```

### 4. Run the installation script
The script does the rest, including installing and starting services via `systemd`.

```sh
bash install.sh
```

Or, for Maker Faire 2018 boards:

```sh
bash install.sh --makerfaire2018
```

## Updating

Updates should work through the web interface. If necessary, you can update from the command line:
```sh
cd pynab
bash upgrade.sh
```
On DietPi images, Pynab is installed in `/opt/pynab` and owned by the `dietpi` user. Run the update as that user (`cd /opt/pynab && sudo -u dietpi bash upgrade.sh`), not as `root`.

## NabBlockly

[NabBlockly](https://github.com/pguyot/nabblockly), a block-based interface for programming rabbit choreographies, has been installed on release images since 0.6.3b and runs on port [8080](http://nabaztag.local:8080/). It can be installed on port 80 by changing the Nginx configuration.

## RFID and NFC tags

The web interface's **NFC** page ([nabaztag.local/nfc/](http://nabaztag.local/nfc/), also `/rfid/`) configures tags: select "Configure tag", place the tag on the rabbit, choose the application and picture, then write the tag. "Cancel" stops waiting for a tag.

- **My tags** lists tags written from this page; their names can be edited in the list. "Reset" erases the tag (place it on the rabbit) and removes it from the list; only Violet and Karotz tags can be reset. "Forget" removes it from the list without changing the tag, for example if it has been lost.
- **Karotz tags** (flatnanoz, nano:ztags, bookz): Pynab preserves the type and color that Karotz reads from block 7 and writes its own data starting at block 8 (28 bytes instead of 32). A picture is suggested based on the type and color. These tags remain recognizable by a Karotz. See the [nabd protocol](PROTOCOL.md).
- **Sounds**: a configured tag plays the usual chime; a tag without an application plays the cancel sound. On the NFC page, all tags play the chime.

## Architecture

See the [nabd protocol](PROTOCOL.md).

- `nabd`: daemon that manages the rabbit (I/O, choreographies)
- `nab8balld`: magic 8-ball service daemon
- `nabairqualityd`: air quality service daemon
- `nabbookd`: interactive books service daemon
- `nabclockd`: clock service daemon
- `nabwarrend`: local discovery and Warren coordination daemon
- `nabsurprised`: surprises service daemon
- `nabtaichid`: tai chi service daemon
- `nabmastodond`: Mastodon service daemon
- `nabweatherd`: weather service daemon
- `nabiftttd`: IFTTT service daemon
- `nabradio`: radio service daemon
- `nabwebhook`: webhook service daemon
- `nabweb`: web configuration interface

## Contribution

Contributions are always welcome! Please first read the [contribution guidelines](CONTRIBUTING.md).
