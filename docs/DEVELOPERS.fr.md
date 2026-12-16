[English](DEVELOPERS.md) | **Français**

# pi-carplay-motorrad : guide du développeur

Le fonctionnement interne, le code, et comment construire et publier. Motocyclistes : voyez
plutôt le [README principal](../README.fr.md).

- Construire soi-même l'image de la carte SD, les versions et la mise à jour automatique :
  [image/README.md](../image/README.md) (en anglais)
- Le plan initial de la phase 2 (CarPlay) : [phase2-plan.md](phase2-plan.md) (en anglais)

## Tous les réglages

Tous les réglages sont dans `bmw-carplay.txt`, sur la partition `bootfs` de la carte ; ils
sont relus à chaque démarrage. Les plus utiles :

| Réglage | Valeurs | Effet |
| --- | --- | --- |
| `ZOOM` | `small`, `normal` (défaut), `large` | Taille de CarPlay dans la petite case carrée |
| `SMALL_NAV_VIEW` | `center` (défaut), `left`, `right` | Partie de l'image large montrée dans la case carrée |
| `PAIRING` | `auto` (défaut), `always`, `off` | Quand le Pi accepte un nouveau jumelage |
| `PAIRING_WINDOW` | secondes, `180` par défaut | Délai après la mise sous tension pendant lequel un autre TFT peut se jumeler |
| `TFT_ADDR` | adresse Bluetooth | Le TFT de la moto ; vide : appris au premier jumelage |
| `KEYMAP` | p. ex. `UP=left,DOWN=right` | Touche du guidon vers commande CarPlay |
| `CARPLAY_STALE` | secondes, `60` par défaut, `0` : désactivé | Sans nouvelle image CarPlay pendant ce délai : écran « CarPlay picture frozen » et demande d'image clé |
| `CARPLAY_NIGHT` | `0`, `1`, `auto` | Mode sombre de CarPlay ; `auto` : sombre après le coucher du soleil, clair après le lever (il faut `LOCATION`) |
| `LOCATION` | `latitude,longitude` | Où vous roulez, pour `CARPLAY_NIGHT=auto`, p. ex. `45.50,-73.57`. Deux décimales suffisent |
| `PHONE_BATTERY`, `PHONE_SIGNAL` | `auto`, `off`, `0`-`100` | Ce qu'affiche la barre d'état de la moto (l'adaptateur ne transmet pas les vraies valeurs de l'iPhone) |
| `AUTO_UPDATE` | `on` (par défaut), `any`, `off` | Au démarrage sur le Wi-Fi maison (`any` : aussi un partage de connexion), télécharge la nouvelle version et demande sur le TFT : mettre à jour maintenant / plus tard. |

La liste complète, avec explications, est dans `tftpush/auto.py` (`DEFAULTS`).

Pour un texte plus gros sur le grand écran, passez par l'iPhone : désactivez le zoom de
l'affichage et choisissez une plus grande taille de texte pour CarPlay dans les réglages
d'accessibilité de l'iPhone. (CarPlay s'ajuste à la hauteur de l'écran ; changer la taille
de l'image côté Pi n'y change rien.)

## Reprise automatique

Le Pi n'abandonne jamais ; chaque panne mène à une nouvelle tentative :

| Problème | Réaction du Pi |
| --- | --- |
| Moto éteinte ou hors de portée | Réessaie toutes les 6 s |
| Le Bluetooth décroche pendant la connexion | Nouvelle tentative aussitôt |
| Le TFT accepte la connexion mais l'ignore (vu après un plein d'essence) | Après 3 essais, redémarre sa radio Bluetooth ; après 6, tout son logiciel Bluetooth |
| Le Wi-Fi Direct échoue ou décroche en roulant | Détecté en 15 s, nouvelle tentative |
| Le TFT affiche l'application mais ne demande aucune image | Redemande après 2 s, nouvelle session après 6 s |
| Service Bluetooth redémarré ou adaptateur perdu | tftpush redémarre et refait toute la configuration |
| L'iPhone ne se reconnecte pas à l'adaptateur | Demande à l'adaptateur de se reconnecter toutes les 15 s |
| Liaison Wi-Fi Direct morte avec des données non acquittées | TCP_USER_TIMEOUT et keepalive ferment la session en 15 s environ |
| L'image CarPlay ne change plus | Écran « CarPlay picture frozen » après `CARPLAY_STALE` s, image clé redemandée |
| Trame Ice ou message de l'adaptateur mal formé | Noté dans le journal et ignoré ; la session continue |
| Plantage, quel qu'il soit | systemd relance tftpush en moins de 5 s |

## Fonctionnement

1. **Bluetooth.** Le Pi ressemble à un téléphone : classe d'appareil `0x5a020c`, audio
   (A2DP/HFP) connecté, et l'enregistrement SPP de BMW annoncé (UUID
   `c707050e-efae-1449-3913-c191e5bb32dc`).
2. **Ice.** Il ouvre une connexion RFCOMM vers le service BMW du TFT et parle ZeroC Ice
   (protocole 1.0, encodage 1.1) : `createMySpinICESession`, Hello, code de pays, puis
   `getMySpinICEveh(WLAN_CREDENTIALS_P2P)` renvoie le nom et le NIP Wi-Fi Direct du TFT.
3. **Wi-Fi Direct.** Il rejoint le groupe du TFT avec ce NIP WPS et signale « connecté ».
   Un adaptateur Wi-Fi USB est utilisé s'il y en a un ; sinon la radio intégrée est
   empruntée (le Wi-Fi maison décroche alors tant que le lien avec la moto est actif).
4. **mySPIN.** Le TFT annonce son point d'accès en JSON sur UDP 8158. Le Pi s'y connecte en
   TCP, fait la poignée de main mySPIN de Bosch et déclare les applications BMW.
5. **Écrans.** Chaque écran de navigation demande ses images de son côté (`screen_id`,
   taille). Le Pi répond à chaque FrameRequest par un JPEG de base 4:2:0 exactement à cette
   taille, visant environ 60 Ko et jamais plus de 72 Ko (fixe, mesuré sur la moto). Quand le motard change d'écran, le Pi sonde les
   autres écrans (type 168) et réenregistre le nouveau (type 164), ce qui garde les deux
   écrans actifs dans une même session.
6. **CarPlay.** L'iPhone se connecte à l'adaptateur en CarPlay sans fil ; l'adaptateur
   envoie la vidéo H.264 en 1920x464 par USB. Le Pi la décode en logiciel (le décodeur
   matériel du Pi 4 retient 22 images) et ne garde que l'image la plus récente. La case
   carrée reçoit un découpage carré centré sur la carte.
7. **Commandes.** Les touches du guidon arrivent comme CustomData mySPIN et partent vers
   l'adaptateur comme commandes de molette CarPlay. Le Pi envoie `MMC_FOCUS` par Ice quand
   son application est à l'avant-plan, pour que le TFT cesse d'utiliser les touches pour le
   volume.

Les formats de protocole viennent de la rétro-ingénierie publique de
[MOTO-HUB](https://github.com/vincenzobpt/MOTO-HUB) et
[open-connected-tft](https://github.com/vandelayautollc/open-connected-tft). Ce code est une
implémentation indépendante sous licence MIT ; aucun code n'a été copié de ces projets.

## Plan du code

| Module | Rôle |
| --- | --- |
| `tftpush/auto.py` | Mode autonome : réglages, agent et verrou de jumelage, boucle de session, reprise, voyant |
| `tftpush/bt.py` | Enregistrement SDP, connexion RFCOMM avec reprise, trames Ice et battement de cœur |
| `tftpush/ice.py`, `tftpush/ice_dialog.py` | Codec Ice ; dialogue Bluetooth jusqu'aux identifiants Wi-Fi Direct |
| `tftpush/remotehmi.py`, `tftpush/hmi.json` | Rejoue les réponses `RemoteHMI_App` enregistrées qui font dégriser le menu Navigation de la moto (actif par défaut ; `TFTPUSH_HMI_CAPTURE=` le désactive) |
| `tftpush/wifi.py`, `tftpush/p2p.py` | Choix de l'interface Wi-Fi, `wpa_supplicant` dédié, connexion Wi-Fi Direct |
| `tftpush/myspin.py`, `tftpush/session.py` | Paquets mySPIN, session TCP, images par écran, surveillance des démarrages bloqués |
| `tftpush/carlinkit/` | Protocole USB Carlinkit, pilote de l'adaptateur, simulateur |
| `tftpush/video.py` | Décodage H.264, image la plus récente, découpage pour la case carrée, JPEG par taille d'écran, préparé avant la demande du TFT |
| `tftpush/carplay.py` | Relie adaptateur, vidéo, touches et son ; écrans d'état |
| `tftpush/cards.py` | Les écrans d'état (dessinés par le code, sans fichiers image) |
| `tftpush/carplay_input.py`, `tftpush/carplay_audio.py` | Touches vers CarPlay ; son de CarPlay vers la moto |
| `tftpush/phone_status.py` | Batterie et signal pour la barre d'état de la moto (mains libres) |
| `tftpush/fake_tft.py` | Simulateur du TFT pour les essais sur table |
| `tftpush/thermal.py` | Journal de température, de bridage et de sous-tension (`journalctl -u tftpush \| grep thermal`) |
| `tftpush/daynight.py` | Hauteur du soleil calculée hors ligne pour `CARPLAY_NIGHT=auto` ; d'où vient l'heure |
| `image/` | Construit l'image de carte SD prête à graver |
| `tools/deploy.sh` | Copie le code sur un Pi et redémarre le service |
| `tools/setup-pi.sh` | Réglage unique par SSH : installe le code et les scripts, ordre de démarrage EEPROM, vérification P2P de l'adaptateur Wi-Fi USB, `--shutdown-pin` et `--rtc` en option (blocs config.txt entre marqueurs ; `--rtc` ne sert que pour un Pi d'une image plus ancienne ; les images et mises à jour récentes trouvent le module seules) |
| `image/rootfs/usr/local/sbin/tftpush-rtc` | Horloge DS3231, `load` au démarrage (`tftpush-rtc.service` ; un module absent de config.txt est cherché avec un `dtoverlay` chargé à chaud et, s'il répond, ajouté à config.txt entre les marqueurs de `--rtc` ; `RTC=off` l'évite), `save` toutes les 15 min après une mise à l'heure par Internet (`tftpush-rtc-save.timer`), `status` |

## Essai sur table (n'importe quel Linux, sans moto)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test,carplay]'
pytest -q
tftpush carplay-desk --out frames   # faux adaptateur + faux TFT : tout le chemin CarPlay
```

La case carrée affiche le même écran d'état, empilé :

![Écran Pi CarPlay dans la case carrée](screen-square.jpg)
