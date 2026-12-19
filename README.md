# Nabaztag en Python pour Raspberry Pi

[![python-lint](https://github.com/Wulfaz/pynab/actions/workflows/python-lint.yml/badge.svg?branch=releng)](https://github.com/Wulfaz/pynab/actions/workflows/python-lint.yml)
[![build (qemu)](https://github.com/Wulfaz/pynab/actions/workflows/arm-runner.yml/badge.svg?branch=trixie)](https://github.com/Wulfaz/pynab/actions/workflows/arm-runner.yml)
[![tests](https://github.com/Wulfaz/pynab/actions/workflows/tests-py311.yml/badge.svg?branch=trixie)](https://github.com/Wulfaz/pynab/actions/workflows/tests-py311.yml)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Twitter](https://img.shields.io/twitter/follow/nabaztagtagtag?label=Follow&style=social)](https://twitter.com/nabaztagtagtag)

## Cartes

Ce système est conçu pour deux cartes pour **Nabaztag** (v1) et **Nabaztag:Tag** (v2) :
- Une carte réalisée pour [Maker Faire 2018](https://paris.makerfaire.com/maker/entry/1285/), qui ne fonctionne qu'avec les Nabaztag (sans micro ni RFID).
- Une nouvelle version de la carte, proposée via les campagnes Ulule de [mai 2019](https://fr.ulule.com/le-retour-du-nabaztag/) et [octobre 2021](https://fr.ulule.com/l-eternel-retour-du-nabaztag/), qui fonctionne avec les Nabaztag et les Nabaztag:Tag (les micros sont sur la carte, ce qui permet aux Nabaztag de bénéficier aussi de la reconnaissance vocale).

Les schémas et fichiers de fabrication de ces deux cartes sont dans le repository [hardware](https://github.com/nabaztag2018/hardware), respectivement [`RPI_Nabaztag`](https://github.com/nabaztag2018/hardware/blob/master/RPI_Nabaztag.PDF) (2018) et [`tagtagtag_V2.0`](https://github.com/nabaztag2018/hardware/tree/master/tagtagtag_V2.0) (2019).

## Images

Les [releases](https://github.com/Wulfaz/pynab/releases) de ce fork sont des images [DietPi](https://dietpi.com/) avec Pynab pré-installé, testées sur Raspberry Pi Zero W, dans un Nabaztag et un Nabaztag:tag :
- depuis la v1.0.2+wz2.0.0 : Debian 13 (Trixie), Python 3.13, noyau 6.18 ;
- v1.0.2+wz1.0.0 : Debian 12 (Bookworm), Python 3.11, noyau 6.12.

Chaque release contient une image par carte Raspberry Pi (`pynab-<version>-<carte>.img.xz`). Dernière release : [v1.0.2+wz2.1.0](https://github.com/Wulfaz/pynab/releases/tag/v1.0.2%2Bwz2.1.0).
- [`pynab-v1.0.2+wz2.1.0-zero_dietpi.img.xz`](https://github.com/Wulfaz/pynab/releases/download/v1.0.2%2Bwz2.1.0/pynab-v1.0.2%2Bwz2.1.0-zero_dietpi.img.xz) : Raspberry Pi Zero W (l'image testée) ;
- [`pynab-v1.0.2+wz2.1.0-zero2_dietpi.img.xz`](https://github.com/Wulfaz/pynab/releases/download/v1.0.2%2Bwz2.1.0/pynab-v1.0.2%2Bwz2.1.0-zero2_dietpi.img.xz) : Raspberry Pi Zero 2 W, 32 bits (armv7l) ;
- [`pynab-v1.0.2+wz2.1.0-zero2_64_dietpi.img.xz`](https://github.com/Wulfaz/pynab/releases/download/v1.0.2%2Bwz2.1.0/pynab-v1.0.2%2Bwz2.1.0-zero2_64_dietpi.img.xz) : Raspberry Pi Zero 2 W, 64 bits (aarch64).

Les images Zero 2 W sont **expérimentales** : elles sont construites et testées par l'intégration continue (émulation), mais pas encore sur un vrai lapin. Avec ses 512 Mo de mémoire, comme le Zero W, l'image 32 bits est à préférer : en 64 bits, les processus Python occupent plus de mémoire et le lapin utilise davantage le swap. Une carte SD préparée pour un Zero W ne convient pas à un Zero 2 W, et inversement (noyau, pilotes et paquets Python différents) : flashez l'image de votre carte. Merci de signaler vos essais, réussis ou non, dans l'issue [#4](https://github.com/Wulfaz/pynab/issues/4).

Avant de flasher la carte, lisez la section « Before you start » de la release : identifiants par défaut, assistant DietPi à la première connexion SSH, nom d'hôte quand il y a plusieurs lapins sur le même réseau.

Un lapin en Bookworm reçoit les nouvelles versions de Pynab par la mise à jour habituelle (le code fonctionne sur les deux versions de Debian), mais son système reste en Bookworm. Pour passer en Trixie, il faut flasher la nouvelle image : la mise à niveau du système en place (Bookworm → Trixie) n'est pas prise en charge.

Les anciennes images (Raspberry Pi OS ou DietPi en Bullseye) restent disponibles sur le dépôt [d'origine](https://github.com/nabaztag2018/pynab/releases).

Les releases actuelles (>0.7.x) ne fonctionnent pas sur les cartes 2018 (cf [#44](https://github.com/nabaztag2018/pynab/issues/44)).

## Installation sur Raspberry Pi OS ou DietPi (pour développeurs!)

### 0. S'assurer que le système est bien à jour

Le script d'installation requiert une version basée sur Debian 13 (Trixie), avec Python 3.13, ou sur Debian 12 (Bookworm), avec Python 3.11. Ce sont les deux versions testées par l'intégration continue de ce fork (les images sont construites en Trixie).

Debian 11 (Bullseye), avec Python 3.9, et Debian 10 (Buster), avec Python 3.7 ([Raspberry Pi OS Legacy](https://www.raspberrypi.com/software/operating-systems/#raspberry-pi-os-legacy)), sont encore acceptés par le script, sans garantie.

Il est nécessaire que les 'kernel headers' installés via `apt-get` correspondent à la version installée du noyau.

```sh
sudo apt-get update
sudo apt-get upgrade
```

### 1. Configurer les pilotes pour le son, les oreilles et le lecteur RFID et redémarrer.

- Son : le pilote dépend de votre carte TagTagTag:
   - Carte Maker Faire 2018 : [pilote HiFiBerry](https://web.archive.org/web/20170914003528/support.hifiberry.com/hc/en-us/articles/205377651-Configuring-Linux-4-x-or-higher)
   - Carte Ulule 2019 : [pilote WM8960 - branche kernel-6.18](https://github.com/Wulfaz/wm8960/tree/kernel-6.18)

 - Oreilles : [pilote tagtagtag-ears - branche kernel-6.18](https://github.com/Wulfaz/tagtagtag-ears/tree/kernel-6.18)

 - Lecteur RFID :
   - [pilote CR14 - branche kernel-6.18](https://github.com/Wulfaz/cr14/tree/kernel-6.18) (Nabaztag:tag uniquement, non requis sur les Nabaztag, mais installé par les mises à jour). Il corrige la lecture des tags avec les noyaux 6.x.
   - [pilote st25r391x - branche kernel-6.18](https://github.com/Wulfaz/st25r391x/tree/kernel-6.18) (carte NFC 2022 pour Nabaztag & Nabaztag:tag)

Ces branches `kernel-6.18` sont des forks des pilotes d'origine de [pguyot](https://github.com/pguyot) et se compilent avec les noyaux de Trixie (6.18) et de Bookworm (6.12). Le script d'installation les clone et les compile lui-même.

Les 'kernel headers' sont nécessaires pour la compilation des pilotes. Sur Trixie et Bookworm, le paquet correspond au noyau installé (`linux-image-rpi-v6` → `linux-headers-rpi-v6`) :
```sh
sudo apt-get install gcc make device-tree-compiler linux-headers-rpi-v6
```
Sur les versions plus anciennes, le paquet s'appelle `raspberrypi-kernel-headers`.

### 2. Installer PostgreSQL et les paquets requis

```sh
sudo apt-get install postgresql libpq-dev git python3 python3-venv python3-dev gettext nginx openssl libssl-dev libffi-dev libmpg123-dev libasound2-dev libatlas-base-dev libgfortran5 libopenblas-dev liblapack-dev zram-tools
```
Sur Trixie, `libatlas-base-dev` n'existe plus : retirez-le de la liste (le script d'installation s'en passe).

Sur DietPi les paquets suivants sont aussi nécessaires:
```sh
sudo apt-get install alsa-utils xz-utils avahi-daemon
```

### 3. Récupérer le code

```sh
git clone -b trixie https://github.com/Wulfaz/pynab.git
cd pynab
```

### 4. Lancer le script d'installation
Ce script fait le reste, notamment l'installation et le démarrage des services via `systemd`.

```sh
bash install.sh
```

ou, pour les cartes de la Maker Faire 2018 :

```sh
bash install.sh --makerfaire2018
```

## Mise à jour

A priori, cela fonctionne via l'interface web.
Si nécessaire, il est possible de le faire en ligne de commande avec :
```sh
cd pynab
bash upgrade.sh
```
Sur les images DietPi, Pynab est installé dans `/opt/pynab` et appartient à l'utilisateur `dietpi` : lancez la mise à jour avec cet utilisateur (`cd /opt/pynab && sudo -u dietpi bash upgrade.sh`), pas en `root`.

## NabBlockly

[NabBlockly](https://github.com/pguyot/nabblockly), une interface de programmation des chorégraphies du lapin par blocs, est installé sur les images des releases depuis la 0.6.3b et fonctionne sur le port [8080](http://nabaztag.local:8080/). L'installation est possible sur le port 80 en modifiant la configuration de Nginx.

## Tags RFID et NFC

La page **NFC** de l'interface web ([nabaztag.local/nfc/](http://nabaztag.local/nfc/), aussi `/rfid/`) configure les tags : « Configurer un tag », posez le tag sur le lapin, choisissez l'application et le visuel, puis écrivez. « Annuler » arrête l'attente du tag.

- **Mes tags** liste les tags écrits depuis cette page : leur nom se modifie dans la liste. « Réinitialiser » efface le tag (posez-le sur le lapin) et le retire de la liste ; seuls les tags Violet et Karotz s'effacent. « Oublier » le retire de la liste sans y toucher, par exemple pour un tag perdu.
- **Tags Karotz** (flatnanoz, nano:ztags, bookz) : pynab garde le type et la couleur que le Karotz lit dans le bloc 7, et écrit ses données à partir du bloc 8 (28 octets au lieu de 32). Le visuel est proposé d'après ce type et cette couleur. Ces tags restent reconnus par un Karotz. Voir le [protocole nabd](PROTOCOL.md).
- **Sons** : un tag configuré joue le carillon habituel, un tag sans application joue le son d'annulation. Sur la page NFC, tous les tags jouent le carillon.

## Architecture

Voir le [protocole nabd](PROTOCOL.md)

- `nabd` : démon qui gère le lapin (e/s, chorégraphies)
- `nab8balld` : démon pour le service gourou
- `nabairqualityd` : démon pour le service de qualité de l'air
- `nabbookd` : démon pour le service livres interactifs
- `nabclockd` : démon pour le service horloge
- `nabsurprised` : démon pour le service surprises
- `nabtaichid` : démon pour le service taichi
- `nabmastodond` : démon pour le service mastodon
- `nabweatherd` : démon pour le service météo
- `nabiftttd` : démon pour le service IFTTT
- `nabradio` : démon pour le service radio
- `nabwebhook` : démon pour le service webhook
- `nabweb` : interface web pour la configuration

## Contribution

Vos contributions sont toujours les bienvenues ! Veuillez d'abord consulter les [directives de contribution](CONTRIBUTING.md).
