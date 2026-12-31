[English](README.md) | **Français**

# Pi CarPlay pour BMW Motorrad

**Apple CarPlay sur l'écran 10,25" de votre moto BMW, 100 % sans fil.**

Un petit boîtier Raspberry Pi et un adaptateur CarPlay font afficher CarPlay sur l'écran de
navigation de votre moto : cartes, musique, messages. Vous le pilotez avec les commandes au
guidon. Rien n'est branché à la moto ni au téléphone ; le boîtier se range sous la selle ou
dans une sacoche de réservoir.

![L'écran de la moto, prêt à connecter votre iPhone](docs/screen-wide.jpg)

![Les liaisons : iPhone, adaptateur CarPlay, boîtier Pi, écran de la moto](docs/how-it-connects.fr.svg)

> Projet personnel, sans lien avec BMW ni Apple. Faites l'installation moto à l'arrêt, et
> gardez les yeux sur la route.

**L'installation prend environ 30 minutes, une seule fois.** Ensuite, CarPlay s'affiche tout
seul à chaque sortie.

---

## Étape 1 : achetez le matériel

| | Quoi | Remarques | Exemple |
| --- | --- | --- | --- |
| 1 | **Raspberry Pi 4 Model B** | 1 Go de mémoire suffit largement | [PiShop.ca](https://www.pishop.ca/product/raspberry-pi-4-model-b-1gb/) |
| 2 | **Adaptateur USB CarPlay sans fil Carlinkit, modèle CPC200-CCPA** | **N'achetez qu'un adaptateur dont l'annonce ou la boîte indique clairement CPC200-CCPA** : les autres, même s'ils se ressemblent, ne fonctionnent pas. Testé : Carlinkit A15W (apparaît sous le nom « AutoKit-… ») | [Amazon](https://a.co/d/0bSMkhVc) |
| 3 | **Carte microSD de 32 Go ou plus** | Une carte rapide (marquée A1 ou A2) : le boîtier démarre plus vite | [Amazon.ca](https://www.amazon.ca/Micro-SD-Cards/b?ie=UTF8&node=3381334011) |
| 4 | **Batterie USB de 10 000 mAh** + un **câble USB-C** | Choisissez-en une qui fournit 3 A (15 W) ou plus. Testé : plus de 5 heures de route | Toute bonne marque |
| 5 | Un **boîtier** pour le Pi 4 | Facultatif, mais il protège le Pi | N'importe quel boîtier Pi 4 |

> **À propos de l'adaptateur CarPlay (article 2) :** on trouve beaucoup d'adaptateurs qui se
> ressemblent. Le boîtier ne fonctionne qu'avec le **Carlinkit CPC200-CCPA**. Si la page du
> produit ou la boîte n'indique pas clairement **CPC200-CCPA**, choisissez-en un autre.

Il vous faut aussi :
- une **moto BMW Motorrad avec l'écran Connectivity 10,25" et la navigation**,
- un **iPhone** compatible CarPlay,
- un **ordinateur avec un lecteur de carte microSD**, une seule fois, pour préparer la carte.

## Étape 2 : téléchargez le logiciel

Ouvrez la **[dernière version](https://github.com/macgaver/pi-carplay-motorrad/releases/latest)**
et téléchargez le fichier **`pi-carplay-motorrad-<version>.img.xz`** (environ 900 Mo).

Ne le décompressez pas ; l'étape suivante le lit tel quel.

## Étape 3 : copiez le logiciel sur la carte microSD

1. Installez **[Raspberry Pi Imager](https://www.raspberrypi.com/software/)** (gratuit, pour
   Windows, macOS et Linux) et insérez la carte microSD dans votre ordinateur.
2. Dans Raspberry Pi Imager :
   - **Appareil** : *Raspberry Pi 4*.
   - **Système d'exploitation** : descendez tout en bas, choisissez **Use custom**
     (image personnalisée), puis le fichier téléchargé.
   - **Stockage** : votre carte microSD.
3. Cliquez sur **Suivant**. Si Imager propose de **personnaliser le système** (nom
   d'utilisateur, Wi-Fi…), répondez **Non** / passez : la carte contient déjà tout ce qu'il
   faut.
4. Confirmez, et attendez qu'Imager indique que c'est terminé (quelques minutes).

## Étape 4 (recommandée) : ajoutez votre Wi-Fi maison, pour les mises à jour

Avec votre Wi-Fi maison sur la carte, le boîtier se met à jour quand une nouvelle version
sort (il vous le demande d'abord, sur l'écran de la moto). La moto, elle, n'en a pas besoin.

1. Retirez la carte et réinsérez-la. Un lecteur nommé **`bootfs`** apparaît.
   > Sous Windows, un message peut proposer de **formater** un disque : cliquez sur
   > **Annuler**. C'est l'autre partie de la carte, que Windows ne sait pas lire. Ne la
   > formatez pas.
2. Ouvrez **`bmw-carplay.txt`** sur `bootfs` avec le Bloc-notes (Windows) ou TextEdit (Mac).
3. Remplissez ces trois lignes, puis enregistrez :
   ```
   WIFI_COUNTRY=CA
   WIFI_SSID=Le nom de votre Wi-Fi
   WIFI_PASSWORD=Le mot de passe de votre Wi-Fi
   ```
   `WIFI_COUNTRY` est le code à deux lettres de votre pays : `CA`, `FR`, `BE`, `CH`, `US`, …
4. Éjectez la carte.

### Page de réglages facultative sur le Wi-Fi de la maison

![Tableau de bord Pi CarPlay avec les réglages de la carte, du son, du Bluetooth et du système et les erreurs récentes](docs/home-dashboard.png)

*Les mesures et les messages de cette capture d’écran sont des exemples.*

Avant d’éjecter la carte, renseignez `WEB_PASSWORD=` dans `bmw-carplay.txt`. Ajoutez cette
ligne si nécessaire. Choisissez un mot de passe unique de 12 à 128 caractères ASCII
imprimables, différent de ceux du Wi-Fi et du Pi. Laissez la valeur vide pour désactiver
la page. Toute personne ayant la carte peut lire ce fichier.

Après le démarrage à la maison, cherchez l’adresse IPv4 du Pi dans votre routeur.
Sur le même réseau, ouvrez `https://<IP-du-Pi>/` avec le nom **pi** et le mot de passe
de la page. Le Pi crée son propre certificat. Avant de saisir le mot de passe, comparez
son empreinte SHA-256 à celle de `sudo tftpush-status` via une connexion SSH de confiance.
La page est accessible uniquement sur le premier profil Wi-Fi. Elle se ferme quand la
moto prend le contrôle de cette interface et revient à la reconnexion au Wi-Fi de la maison.

Réglez la carte, l’apparence, le son, le Bluetooth, les mises à jour, l’horloge et l’alerte
d’image figée. **Save changes** enregistre les réglages sans interrompre la session en cours.
À l’arrêt, déconnectez la moto et choisissez **Reboot Pi**, puis **Reboot now** pour appliquer
les réglages. La page bloque le redémarrage si elle détecte une liaison avec la moto, un
appareil Bluetooth connecté ou une mise à jour en cours. Rechargez la page au retour du
Wi-Fi.

**Reboot required** reste visible après l’enregistrement, même en cas de
reconnexion au Wi-Fi. Ce rappel en mémoire vive disparaît au prochain démarrage.

**System → Export settings** télécharge un fichier JSON avec les réglages CarPlay,
le fond prédéfini, les préférences d’horloge et de mise à jour, le délai d’alerte
et les actions de la molette. Les mots de passe, le Wi-Fi, le Bluetooth, la position,
les photos et les codes bruts restent sur le Pi. Avec **Import settings**, vérifiez
les différences puis choisissez **Apply to form**. Indiquez votre position si le mode
automatique le demande. Choisissez **Save changes** ou rechargez la page pour annuler.

#### Arrêt facultatif après le trajet

Dans **System → After a ride** ou dans `bmw-carplay.txt`, choisissez d’abord
`BIKE_SHUTDOWN=monitor` et `BIKE_SHUTDOWN_DELAY=15`. Enregistrez et redémarrez.
Le mode `off` (par défaut) désactive cette fonction. Le mode `monitor` indique dans
**Ride history** quand le Pi se serait arrêté. Le mode `auto` demande un arrêt
normal. Coupez puis rétablissez l’alimentation pour redémarrer. Les sauvegardes
du tableau de bord excluent ces deux options.

Après une session ayant envoyé une image, les deux liaisons avec le TFT
(Bluetooth et Wi-Fi) doivent être coupées dans les 10 secondes suivant la fin
du nettoyage de la session. Le délai commence alors (10, 15, 20, 25 ou 30 secondes).
Une reconnexion, un contrôle impossible ou une mise à jour en cours annule l’arrêt.

**Une perte de liaison peut déclencher l’arrêt même en roulant.** Faites les essais
à l’arrêt. Vérifiez que la prise USB reste alimentée assez longtemps après la
coupure du contact pour la détection, le délai et l’arrêt complet du Pi.

#### Horloge et diagnostic

Si l’heure du Pi est incorrecte, à l’arrêt et une fois la moto déconnectée, choisissez
**Sync time**. Comparez les deux horloges dans le fuseau horaire du navigateur. Vérifiez
la date et l’heure du téléphone ou de l’ordinateur avant de choisir **Sync now**. Le Pi
prend l’heure du navigateur au moment de la confirmation, sans redémarrage. Son fuseau
horaire, la synchronisation réseau et les règles d’écriture de l’horloge à pile restent
inchangés.

**Device health** affiche l’état du service et ses redémarrages, le Bluetooth, la détection
USB du Carlinkit, l’iPhone, l’écran TFT, la synchronisation de l’heure, la température
du processeur, les alertes de tension, la durée de fonctionnement et la version installée.
Les deux lignes SD indiquent l’espace libre et la capacité des partitions système et
de démarrage. La page signale le manque d’espace, le montage en lecture seule et les
alertes du noyau détectées depuis le démarrage.

**Power supply** indique **Low voltage** en cas d’alerte active récente et **Low earlier**
si une baisse de tension a été détectée depuis le démarrage. Le Pi signale les alertes sans
donner de valeur en volts. Le micrologiciel est interrogé toutes les 30 secondes. Le
journal du noyau permet aussi de repérer les baisses de tension brèves.
Pour l’iPhone et le TFT, le tableau affiche le dernier état signalé depuis le démarrage
du service. **Unknown** indique une mesure indisponible. Actualisez le panneau à la
demande. Il ne lance aucune recherche d’appareils et n’interroge pas le Pi en continu.

À l’arrêt, déconnectez la moto puis choisissez **System → Shut down Pi** et confirmez.
Le tableau vérifie les connexions Bluetooth, le Wi-Fi de la moto et les mises à jour.
Attendez l’arrêt complet du Pi avant de débrancher son alimentation. La disparition
de la page ne suffit pas à confirmer l’arrêt. Rebranchez le Pi pour le redémarrer.

**Ride history** consulte le journal existant à l’ouverture ou à l’actualisation.
Choisissez un démarrage pour revoir les connexions, les premières images, les pannes de
l’adaptateur et les alertes de température ou de tension. **Download ride** télécharge
la chronologie sans ajouter de fichiers sur le Pi. Le tableau lit au plus 1 500 entrées
récentes et affiche 60 événements par démarrage sur dix démarrages. Une coupure de
courant ou la rotation du journal peut laisser des lacunes. Si l’heure du Pi est
incorrecte, utilisez le temps écoulé depuis le démarrage.

Le tableau indique le dernier événement du TFT, de l’adaptateur USB et du téléphone,
ainsi que la dernière alerte de connexion. Si possible, il précise l’étape où la
tentative a échoué. **Handlebar inputs** affiche les 24 dernières commandes reçues
avant leur conversion. L’appui et le relâchement comptent séparément. Ces événements
figurent aussi dans le téléchargement.

**TFT background** change le fond des écrans d’attente. Choisissez un des quatre décors
ou une photo JPEG, PNG ou WebP. Enregistrez quand la moto est déconnectée et redémarrez
le Pi. Le navigateur réduit la photo et le Pi conserve un seul JPEG de 512 Kio maximum.
Réécrire la carte efface la photo. La vidéo CarPlay et le réglage `IMAGE` restent inchangés.

**Download report** enregistre ces mesures dans un fichier texte sur votre téléphone ou
ordinateur. Les réglages, les adresses des appareils et les journaux bruts en sont exclus.
Vous pouvez actualiser **Recent errors** séparément sans perdre vos modifications.
Les identifiants réseau et les réglages avancés restent dans le fichier texte.

## Étape 5 : assemblez le boîtier

1. Glissez la carte microSD dans la fente **sous** le Pi.
2. Branchez l'**adaptateur CarPlay** sur un des ports USB du Pi (n'importe lequel des quatre).
3. Mettez le Pi dans son boîtier.

## Étape 6 : alimentez-le

**Simple : batterie USB.** Branchez la batterie sur le port **USB-C** du Pi. Le Pi démarre dès
qu'il est alimenté. Rechargez la batterie entre les sorties, et débranchez le Pi quand la moto
est stationnée, pour ne pas vider la batterie.

**Avancé : courant de la moto.** Relié à un circuit 12 V qui suit le contact, par un
**convertisseur 12 V → Adapteur USB-C (3 A)**, le boîtier démarre et s'arrête avec la moto. Si le câblage d'une moto ne vous est pas familier,
confiez-le à un atelier. Vous avez trouvé une bonne solution ? Partagez-la dans les
[Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions).

Rangez le boîtier sous la selle ou dans une sacoche de réservoir. Sur la **R1300RT**, il
loge dans le petit coffre sous le siège passager, avec ce
[couvercle de remplacement à imprimer en 3D](https://www.thingiverse.com/thing:7439704/files).

## Étape 7 : jumelez le boîtier avec la moto (une fois)

1. Mettez le contact et alimentez le boîtier. Attendez environ **une minute** qu'il démarre :
   le voyant vert du Pi clignote **lentement** quand il est prêt à être jumelé.
2. Sur l'écran de la moto : **Réglages > Connexions > Appareil mobile > jumeler un nouvel
   appareil**.
3. Choisissez **Pi CarPlay**, et confirmez le code sur la moto. Le boîtier confirme de son
   côté tout seul.
4. **Vérifiez que ça a marché :** ouvrez la **navigation** de la moto et patientez. En
   **2 minutes** environ, le symbole Wi-Fi de la moto cesse de clignoter et l'écran affiche
   la page **Connect your iPhone** du boîtier :

   ![Écran « Connect your iPhone »](docs/screen-wide.jpg)

   Le voyant vert du Pi est alors **allumé, avec un bref clignotement toutes les 2 secondes**.

**Ne passez pas à l'iPhone avant de voir cette page.** Elle montre que le boîtier et la moto
sont entièrement connectés (Bluetooth, puis Wi-Fi). Si le symbole Wi-Fi clignote encore ou si
la navigation reste grisée au bout de 5 minutes, voyez
[En cas de problème](#en-cas-de-problème) avant d'aller plus loin.

**Une fois que ça marche, verrouillez le jumelage.** Sur le Wi-Fi de la maison, ouvrez
**Device settings → Bluetooth → Pin a paired TFT**. Sélectionnez votre moto à l’aide des
quatre derniers caractères de son adresse Bluetooth. Appuyez sur **Save changes**, puis
redémarrez le Pi à l’arrêt. Le Pi enregistre l’adresse du TFT et désactive les nouveaux
jumelages. Pour changer de moto, choisissez **No pin**, enregistrez et redémarrez le Pi.
Le jumelage automatique sera rétabli sans effacer le jumelage existant.

La liste comprend les écrans BMW et ICC jumelés ainsi que le TFT mémorisé ou configuré
s’il est toujours jumelé. Fermez puis rouvrez **Bluetooth** pour actualiser la liste.

Vous pouvez aussi modifier `bmw-carplay.txt` sur la carte. Dans ce fichier,
mettez `PAIRING=off` et `TFT_ADDR=` suivi de l'adresse Bluetooth de votre moto (sur le Pi,
`bluetoothctl devices Paired` l'affiche). Aucun autre appareil ne peut
alors se jumeler avec le boîtier, même juste après son démarrage.

## Étape 8 : connectez votre iPhone (une fois)

Avec la page **Connect your iPhone** sur l'écran de la moto :

1. Sur l'iPhone : **Réglages > Bluetooth**, et touchez l'adaptateur (**AutoKit-…**, le nom
   qu'affiche l'écran de la moto).
2. Touchez **Utiliser CarPlay** quand l'iPhone le demande.

Laissez le Wi-Fi et le Bluetooth de l'iPhone activés : CarPlay sans fil a besoin des deux.

**C'est fait.** Désormais, tout se connecte tout seul.

---

## À chaque sortie

1. Mettez le contact (et alimentez le boîtier s'il est sur batterie).
2. Ouvrez la **navigation** de la moto. CarPlay s'affiche en une minute environ.

| Commande au guidon | Dans CarPlay |
| --- | --- |
| Tourner vers le haut / le bas | Élément suivant / précédent |
| Pousser à gauche / à droite | Retour / Sélectionner |
| Maintenir à gauche / à droite | Accueil / Sélection maintenue |

- CarPlay s'affiche sur les **deux** écrans de navigation, le grand écran large et la petite
  case carrée, et vous suit quand vous passez de l'un à l'autre.
- Le son de CarPlay passe par l'audio Bluetooth de la moto (votre intercom de casque).

### Personnaliser les commandes au guidon

Dans **Device settings → Controls** ou directement dans `bmw-carplay.txt` sur
`bootfs`, modifiez les commandes et redémarrez le Pi. Le fichier fonctionne même
si la page web est désactivée. Gardez une seule ligne `KEYMAP` active.

[**Reverse scrolling**](docs/wonder-wheel.png) inverse les deux paires de signaux de la molette.
Chaque sens de rotation s’applique à ses deux signaux. **Separate** indique
des actions distinctes dans le fichier. Pour vérifier les signaux du TFT,
consultez **Ride history → Handlebar inputs**.

- Pour inverser uniquement les signaux de rotation, utilisez `KEYMAP=WHEEL+=left,WHEEL-=right`.
- Si la moto réserve la molette au volume, inversez les touches haut et bas
  avec `KEYMAP=UP=left,DOWN=right`. Le Pi ne reçoit que les commandes transmises par le TFT.
- Pour inverser les deux paires et appeler Siri par un appui long à droite,
  utilisez `KEYMAP=WHEEL+=left,WHEEL-=right,UP=left,DOWN=right,RIGHT_LONG=siri`.
- Ajoutez `_LONG` à `UP`, `DOWN`, `LEFT`, `RIGHT`, `OK` ou `BACK` pour affecter un
  appui long. L’appui court est alors envoyé au relâchement. L’appui long est
  reconnu au signal du TFT ou au relâchement après 0,8 seconde.
- **Reset Wonder Wheel** puis **Save changes** réinitialisent les six gestes.
  Laissez `KEYMAP=` vide pour réinitialiser toutes les commandes.

## Mises à jour

Si votre Wi-Fi maison est sur la carte (étape 4), le boîtier cherche une nouvelle version
chaque fois qu'il démarre à la maison. S'il y en a une, l'écran de la moto demande :

![Nouvelle version prête : Update now (mettre à jour) ou Not now (plus tard)](docs/screen-update.jpg)

- **HAUT / BAS** pour choisir, **DROITE** pour confirmer.
- **Update now** (mettre à jour) : gardez le contact ; CarPlay revient en une minute environ,
  dans la nouvelle version.
- **Not now** (plus tard) : CarPlay tout de suite. La question revient au prochain démarrage
  à la maison.

Si la moto n'a encore jamais affiché les écrans du boîtier (par exemple si la Navigation
reste grisée), la question ne peut pas s'afficher : le boîtier installe alors la nouvelle
version sans demander.

Le numéro de version est affiché dans le coin des écrans du boîtier.

## En cas de problème

| Ce que vous voyez | Que faire |
| --- | --- |
| **« CarPlay dongle not found »** sur l'écran de la moto | L'adaptateur CarPlay n'est pas branché, ou démarre encore. Vérifiez qu'il est sur un port USB du Pi et attendez une minute. |
| Après le jumelage, le **symbole Wi-Fi de la moto clignote sans arrêt** et la navigation reste grisée | La moto est jumelée en Bluetooth, mais le boîtier n'arrive pas à rejoindre le Wi-Fi de la moto. Vérifiez : c'est un **Raspberry Pi 4 Model B** ; la moto a l'**écran 10,25"** ; `WIFI_COUNTRY` (étape 4) est votre pays ; la batterie fournit 3 A. Loin de votre Wi-Fi maison, éteignez tout, alimentez le boîtier, attendez une minute, puis mettez le contact et attendez 5 minutes. Ça clignote encore ? Demandez dans les [Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions), en précisant ce que fait le voyant vert. |
| La moto ne trouve pas **Pi CarPlay** | Le boîtier a besoin d'environ une minute après la mise sous tension. Vérifiez que son voyant vert clignote lentement. |
| Jumeler une **autre moto** | Éteignez et rallumez le boîtier, et jumelez la nouvelle moto dans les 3 minutes. En dehors de ce délai, seule votre moto peut se jumeler. |
| L'iPhone ne se connecte pas | Activez le Wi-Fi et le Bluetooth de l'iPhone. Sinon, oubliez l'AutoKit dans les réglages Bluetooth de l'iPhone et refaites l'étape 8. |
| L'écran du boîtier clignote, puis la moto se reconnecte | Normal : le boîtier débloque une connexion coincée tout seul, en général en moins de 30 secondes. |
| **« CarPlay picture frozen »** sur l'écran de la moto | CarPlay n'a envoyé aucune nouvelle image depuis une minute (`CARPLAY_STALE`). Le boîtier relance l'adaptateur tout seul, et la carte revient dès que l'iPhone l'envoie. Si l'écran apparaît à l'arrêt à un feu, sur un écran immobile, augmentez `CARPLAY_STALE`. Souvent : l'iPhone est figé ou à plat. |
| L'image saccade par forte chaleur, ou le boîtier redémarre tout seul | Lisez le journal de santé sur le Pi : `journalctl -u tftpush \| grep thermal`, ou `tftpush-status`. « Pi is hot » : il lui faut de l'air ou un dissipateur ; « under-voltage » : la batterie ou le convertisseur 12 V est trop faible (3 A ou plus). |
| Texte trop petit dans CarPlay | Sur l'iPhone : désactivez le zoom de l'affichage et choisissez une taille de texte plus grande pour CarPlay dans les réglages d'accessibilité. |

![Écran « CarPlay dongle not found »](docs/screen-no-dongle.jpg)

**Voyant vert du Pi :**

| Voyant | Signification |
| --- | --- |
| Clignotement lent | En attente de jumelage avec la moto |
| Clignotement rapide | Connexion à la moto en cours |
| Allumé, bref clignotement toutes les 2 s | Connecté à la moto, en attente de l'iPhone |
| Allumé fixe | CarPlay à l'écran de la moto |

## Réglages (facultatif)

`bmw-carplay.txt` sur la carte (étape 4) contient les réglages, relus à chaque démarrage du
boîtier. Modifiez une ligne, ou ajoutez-la si elle n'y est pas. Les plus utiles :

| Réglage | Valeurs | Effet |
| --- | --- | --- |
| `ZOOM` | `small`, `normal`, `large` | Taille de CarPlay dans la petite case carrée |
| `SMALL_NAV_VIEW` | `center`, `left`, `right` | Partie de la carte affichée dans la case carrée |
| `CARPLAY_NIGHT` | `0`, `1`, `auto` | Mode sombre de CarPlay ; `auto` : sombre après le coucher du soleil, clair après le lever (il faut `LOCATION`) |
| `LOCATION` | `latitude,longitude` | Où vous roulez, pour `CARPLAY_NIGHT=auto`, p. ex. `45.50,-73.57`. Deux décimales suffisent |
| `KEYMAP` | p. ex. `WHEEL+=left,WHEEL-=right` | [Commandes au guidon](#personnaliser-les-commandes-au-guidon). Vide pour les réglages par défaut. |
| `BT_NAME` | un nom | Le nom qu'affiche la moto au jumelage |
| `PAIRING` | `auto`, `always`, `off` | Quand le boîtier accepte un nouveau jumelage (`off` une fois votre moto jumelée) |
| `TFT_ADDR` | adresse Bluetooth | L'écran de votre moto ; vide : appris au premier jumelage |
| `CARPLAY_STALE` | secondes, `0` | Délai sans nouvelle image avant l'écran « CarPlay picture frozen » (`60` par défaut ; `0` : jamais) |
| `BIKE_SHUTDOWN` | `off`, `monitor`, `auto` | Arrêt après perte des deux liaisons (désactivé par défaut). |
| `BIKE_SHUTDOWN_DELAY` | `10`, `15`, `20`, `25`, `30` | Délai en secondes (15 par défaut). |
| `AUTO_UPDATE` | `on`, `any`, `off` | Mises à jour sur le Wi-Fi maison (`any` : aussi sur un partage de connexion ; `off` : jamais) |

## Options matérielles

Chacune se règle depuis un ordinateur qui a ce dépôt, avec `tools/setup-pi.sh` ; le début
du script explique chaque option. Il faut un accès SSH au boîtier : avant son premier
démarrage, ajoutez la clé publique de votre ordinateur sous `ssh_authorized_keys:` dans
`user-data` sur la carte (voir [image/README.md](image/README.md), en anglais). Sans option,
le script installe le code du dépôt, règle l'ordre de démarrage plus rapide et vérifie
l'adaptateur Wi-Fi USB :

```sh
tools/setup-pi.sh pi@bmw-carplay.local
```

**Adaptateur Wi-Fi USB.** Le Wi-Fi intégré du Pi partage sa radio avec le Bluetooth, ce qui
peut hacher le son dans le casque. Un adaptateur USB prend en charge la liaison avec la moto,
mais il doit gérer le Wi-Fi Direct en client : sous Linux, `iw list` doit afficher
`* P2P-client` sous « Supported interface modes ». Beaucoup d'adaptateurs bon marché ne le
font pas. Essayés et **non** fonctionnels : CanaKit « WLAN 11n » (RTL8188CUS), D-Link DWA-182
rév. C (RTL8812AU). Les adaptateurs à puce MediaTek MT7612U (par exemple l'ALFA AWUS036ACM)
le gèrent. Branchez-le sur un port USB 2.0 **noir** : les ports USB 3 bleus perturbent les
radios 2,4 GHz. `setup-pi.sh` indique si l'adaptateur conviendra.

**Horloge à pile (DS3231).** Le Pi n'a pas d'horloge à lui : loin de votre Wi-Fi maison, il
repart de la dernière heure enregistrée, et le mode nuit automatique bascule à la mauvaise
heure. Un module DS3231 garde l'heure. Branchez-le sur le connecteur du Pi : VCC sur la
broche 1 (**3,3 V**, pas 5 V), SDA sur la broche 3, SCL sur la broche 5, GND sur la broche 9,
Pi éteint. C'est tout : le Pi trouve le module au démarrage suivant et s'en sert ensuite
(`RTC=off` dans `bmw-carplay.txt` désactive cette recherche). Un module neuf prend l'heure du
Pi dans les 15 minutes d'un démarrage à la maison.
`tftpush-status` sur le Pi affiche les deux horloges.

> **Vérifiez la pile du module.** Beaucoup de modules DS3231 bon marché (souvent marqués
> ZS-042) rechargent leur pile bouton, mais sont livrés avec une CR2032 non rechargeable, qui
> peut gonfler ou couler, surtout à la chaleur sous une selle. Mettez une **LIR2032**
> rechargeable, ou retirez la résistance ou la diode de charge du module.

**Alimentation à arrêt propre.** Une alimentation reliée au contact, qui garde le Pi alimenté
quelques secondes après la coupure du contact et le signale sur une broche GPIO, permet au Pi
de s'éteindre proprement au lieu de perdre le courant en pleine écriture. Reliez le signal à
une broche GPIO libre (**pas** 2 ni 3, prises par l'horloge), puis :

```sh
tools/setup-pi.sh pi@bmw-carplay.local --shutdown-pin 17
```

Ajoutez `--poweroff-pin N` si l'alimentation attend un signal « terminé » avant de couper.
`--shutdown-pin off` l'annule. Avec un signal d'arrêt sur GPIO 2 ou 3, le Pi ne cherche pas
de module horloge.

## Aide et idées

Des questions, des idées, une bonne façon d'alimenter le boîtier par la moto ? Partagez-les
dans les [Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions).

Développeurs : le fonctionnement, le code et la construction du logiciel sont dans
[docs/DEVELOPERS.fr.md](docs/DEVELOPERS.fr.md).

Licence MIT, voir [LICENSE](LICENSE).
