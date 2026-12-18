# claude-bot

Bot Discord qui fait tourner Claude Code avec le plugin officiel
[`discord@claude-plugins-official`](https://github.com/anthropics/claude-plugins-official/tree/main/external_plugins/discord),
sur ton abonnement Claude, sur **Claude Sonnet 5.5** en effort `medium` par défaut (Haiku 5.5 au choix), dans un conteneur Docker isolé.

Le bot a Bash, la lecture et l'écriture de fichiers dans `/workspace`, ainsi que WebSearch et WebFetch. L'image contient Python 3 avec Pillow, ffmpeg, yt-dlp, faster-whisper, des polices pour les mèmes et les 100 templates imgflip les plus utilisés (`/opt/bot/meme.py`).

## Éléments interactifs

Le plugin Discord est une copie modifiée du plugin officiel (`marketplace/plugins/discord`, base `claude-plugins-official@fd30cee3`, Apache-2.0). Il est publié via une marketplace locale `claude-bot`. Les modifications sont marquées `claude-bot` dans `server.ts`.

| Outil | Rôle |
| --- | --- |
| `reply` / `edit_message` + `components` | Boutons, menus déroulants, et boutons qui ouvrent un formulaire. `components: []` retire tout. |
| `respond_interaction` | Répond à un clic précis, en privé par défaut (message éphémère), dans les 14 minutes. |
| `create_poll` / `get_poll_results` / `end_poll` | Sondages Discord natifs. |
| `fetch_messages` | Historique d'un salon ou d'un fil, y compris les messages qui ne mentionnent pas le bot. Pagination avec `before` / `after` / `around`. |
| `list_servers` / `get_server` | Serveurs du bot ; état d'un serveur : salons par catégorie avec leurs ID, qui est en vocal, rôles, emoji, événements. |
| `get_user` | Profil d'une personne : noms, avatar, bannière, puis rôles, pseudo et date d'arrivée sur un serveur, ou serveurs en commun. Recherche par nom avec `guild_id` + `query`. |
| `ssh_exec` / `ssh_upload` | Commande sur la VM de `VM_SSH_*` ; copie d'un fichier ou dossier de `/workspace` vers la VM (tar compressé dans une seule connexion). Visibles seulement si la VM est configurée. Le bot écrit et teste dans `/workspace`, puis copie. |
| `claude_usage` | Quota de l'abonnement Claude (fenêtres 5 h et 7 jours : % utilisé et restant, réinitialisation) et tokens de la session. Lu dans `statusline.json`, que la status line gérée (`statusline.sh`) écrit dans le dossier d'état du plugin. Si le token n'a pas le scope profil, Claude Code ne fournit pas le quota et l'outil le dit. |
| `net_probe` | `ping`, `traceroute`, `dig` et `whois` vers un hôte public, lancés par le plugin sans shell (arguments fixes, seuls l'hôte et le type DNS sont libres). |
| `ssh_terminal` | Terminal interactif sur la VM : session tmux `cb-<nom>` persistante (vrai TTY), où le bot tape du texte ou des touches et lit l'écran. Il tape le mot de passe sudo seulement si un prompt de mot de passe est affiché. On peut rejoindre la session avec `tmux attach -t cb-<nom>`. Il faut `tmux` sur la VM. |
| `send_dm` | Envoie un MP à une personne, avec texte et/ou fichiers (mêmes dossiers autorisés que `reply`, via `guard-reply.sh`) (5 par personne et 20 au total par heure). Ses réponses n'arrivent au bot que si elle est dans `DISCORD_ALLOWED_USERS`. |
| `delete_message` | Supprime un message du bot (salon ou MP). Seulement ses propres messages. |
| `edit_message` + `remove_attachments` | Retire des pièces jointes d'un message du bot, par nom de fichier ou ID (`["all"]` pour toutes). Marche aussi dans les MP ouverts par `send_dm`. |
| `remove_reaction` | Retire une réaction que le bot a mise (par exemple le 👀 d'accusé de réception). |
| `search_messages` | Recherche dans tout l'historique d'un serveur (mots, auteur, mentions, salon, dates, pièces jointes), via la recherche de Discord. Les résultats des salons hors `DISCORD_CHANNELS` sont retirés. Si Discord refuse la recherche au bot, il parcourt les messages récents salon par salon (4 000 messages au plus). |
| `download_file` | Télécharge une URL publique (image, GIF, vidéo, PDF, police, page HTML brute) dans `/workspace/downloads`, depuis le plugin, donc hors de la liste de domaines de la sandbox. 50 Mo max. Adresses privées, locales et de lien local refusées, y compris après une redirection. |
| `set_reminder` / `list_reminders` / `cancel_reminder` | Rappels et minuteurs, ponctuels ou répétés. Le plugin les poste lui-même à l'heure dite (pas de tour de Claude), ou réveille Claude avec `wake` pour une tâche. |
| `create_vote` / `get_vote` / `end_vote` | Votes gérés par le plugin, sans tour de Claude par clic : classement (Borda), notes, approbation, choix unique. Résultats en direct, fermeture automatique possible. |
| `scoreboard` | Points par personne et par serveur, dans des tableaux nommés, pour les jeux. |

**« Ton avis est noté ».** Le plugin enregistre au démarrage une commande de message : clic droit (ou appui long) sur un message > Applications > *Ton avis est noté*. Le bot répond à ce message « Ton avis est noté. 🗿 », sans tour de Claude. Mêmes règles d'accès qu'un clic. Un bot invité avant 2022 peut nécessiter une nouvelle invitation avec le scope `applications.commands` ; sinon le log affiche `cannot register the "Ton avis est noté" command`.

**Données persistantes.** Rappels, votes et tableaux de scores sont dans le volume Docker `botdata` (`/var/lib/claude-bot`). Il n'est jamais vidé. Les votes fermés depuis plus de 30 jours sont supprimés.

**Réactions.** Une réaction ajoutée à un message du bot est transmise à Claude, avec l'emoji, le texte du message et l'auteur. Mêmes règles d'accès qu'un clic. Le prompt système dit quoi faire selon l'emoji :

- 👍 ❤️ 😂 🗿… : rien ;
- 👎 ❌ : vérifier et corriger ;
- 🔄 : refaire autrement ;
- ❓ : expliquer ;
- ✂️ : raccourcir ;
- ➕ : développer ;
- drapeau : traduire ;
- 🗑️ : vider le message.

Si le message demandait de réagir pour voter ou jouer, la réaction compte comme un choix. Les réactions du bot lui-même et des autres bots sont ignorées. Les retraits de réaction aussi. La même personne qui remet le même emoji sur le même message dans la minute est ignorée. Le hook `require-reply.py` n'exige pas de réponse après une réaction.

Chaque réaction prise en compte déclenche un tour de Claude, même un 👍 qui ne mène à rien : du quota consommé.

Chaque clic, choix dans un menu ou envoi de formulaire est accepté seulement si son auteur pourrait écrire au bot à cet endroit (mêmes règles que les messages, sans exiger de mention). Claude le reçoit alors comme un message et met à jour le jeu, en général en éditant le même message.

Chaque clic déclenche un tour de Claude : compte quelques secondes de latence par action, et du quota consommé.

## Mise en route

1. **Bot Discord.** Developer Portal > New Application > Bot :
   - active **Message Content Intent** ;
   - désactive **Public Bot** ;
   - Reset Token et garde le token.

   Invite le bot sur ton serveur (OAuth2 > URL Generator, scope `bot`) avec les permissions View Channels, Send Messages, Send Messages in Threads, Read Message History, Attach Files et Add Reactions.
2. **Token Claude.** Sur ta machine : `claude setup-token`. Garde le token affiché.
3. **Config.**
   ```sh
   cp .env.example .env
   chmod 600 .env
   ```
   Remplis `CLAUDE_CODE_OAUTH_TOKEN`, `DISCORD_BOT_TOKEN` et `DISCORD_ALLOWED_USERS` (ton ID Discord). Pour récupérer un ID : active le mode développeur dans Discord, puis clic droit > Copier l'identifiant.
4. **Profil AppArmor** (hôte Ubuntu 24.04 ou plus récent). Sans lui, la sandbox Bash échoue avec `setting up uid map: Permission denied`, `loopback: Failed RTM_NEWADDR` ou `apply-seccomp: write /proc/self/setgroups ... Permission denied`. L'hôte refuse les capabilities dans les user namespaces aux processus non confinés (`kernel.apparmor_restrict_unprivileged_userns=1`) et aux enfants de `/usr/bin/bwrap` (profil `bwrap-userns-restrict`). Le profil `claude-bot` autorise tout, mais comme il est appliqué, ces deux règles ne touchent plus le conteneur.
   ```sh
   sudo install -m 0644 config/apparmor-claude-bot /etc/apparmor.d/claude-bot
   sudo apparmor_parser -r /etc/apparmor.d/claude-bot
   ```
   Le profil est chargé à chaque démarrage depuis `/etc/apparmor.d`. Sur un hôte sans AppArmor, remplace `apparmor=claude-bot` par `apparmor=unconfined` dans `compose.yaml`.
5. **Lancement.**
   ```sh
   docker compose up -d --build
   docker attach claude-bot
   ```
   La session Claude Code s'affiche. Si un écran de confirmation apparaît au premier lancement, valide-le. Pour te détacher sans arrêter le bot : `Ctrl-P` puis `Ctrl-Q`.
6. Envoie un MP au bot.

Après une modification de `.env` : `docker compose up -d`. Logs : `docker logs -f claude-bot`.

## Accès SSH à une VM (optionnel)

Dans `.env` :

| Variable | Effet |
| --- | --- |
| `VM_SSH_HOST` | IP (ou nom) de la VM. Vide : pas d'outil `ssh_exec`. |
| `VM_SSH_USER` / `VM_SSH_PORT` | Utilisateur et port, `root` et `22` par défaut. |
| `VM_SSH_PRIVATE_KEY_FILE` | Chemin absolu de la clé privée sur l'hôte, lisible par l'uid 1000, sans passphrase. |
| `VM_SSH_PUBLIC_KEY_FILE` | Chemin de la clé publique. Seulement comparée à la clé privée au démarrage. |
| `VM_SSH_SUDO_PASSWORD` | Mot de passe sudo de `VM_SSH_USER` (optionnel). Avec lui, `sudo` marche sans invite dans `ssh_exec`. |

Les fichiers sont montés en lecture seule dans `/run/vm-ssh/`. `entrypoint.sh` copie la clé privée dans `~/.claude/channels/discord/vm-ssh/` (mode 600). L'outil `Read` et la sandbox Bash n'ont pas le droit de lire ces deux emplacements. C'est le plugin Discord qui lance `ssh`, hors sandbox : le bot ne voit jamais la clé et la sandbox Bash ne peut pas joindre la VM. La clé d'hôte de la VM est acceptée à la première connexion après chaque démarrage (`StrictHostKeyChecking=accept-new`).

Le mot de passe sudo suit le même chemin que la clé : `entrypoint.sh` l'écrit dans `~/.claude/channels/discord/vm-ssh/sudo_password` et le retire de l'environnement de Claude, donc la sandbox ne le voit pas. Le plugin l'envoie à la VM sur la première ligne de stdin, jamais en argument de commande. Sur la VM, un script `~/.cache/claude-bot-bin/sudo` placé en tête du `PATH` valide le mot de passe (`sudo -S -v`) puis lance le vrai `sudo`. La commande elle-même ne reçoit donc jamais le mot de passe sur son stdin. Le mot de passe est remplacé par `[sudo password]` s'il apparaît dans une sortie. Ça n'empêche pas une commande de le récupérer sur la VM (il est dans l'environnement de la session SSH) : toute personne qui parle au bot peut l'obtenir, et de toute façon `sudo` lui donne déjà root.

**Tout le monde peut s'en servir.** Toute personne qui peut parler au bot peut faire exécuter des commandes sur la VM, avec les droits de `VM_SSH_USER`. Elle peut donc aussi y ajouter sa propre clé dans `authorized_keys`. Prends une VM jetable et un utilisateur sans droits superflus.

## Instagram (optionnel)

Le plugin `instagram@claude-bot` (`marketplace/plugins/instagram`) fait du bot un membre de groupes Instagram (et de MP). Il passe par l'API privée de l'application mobile, via [instagrapi](https://github.com/subzeroid/instagrapi) : Meta n'offre aucune API officielle pour les groupes.

**Risques.** C'est contraire aux conditions d'Instagram. Le compte peut recevoir des vérifications, être limité ou banni, surtout s'il répond beaucoup. Prends un compte dédié, jamais ton compte perso. Instagram change souvent son API privée : si la connexion ou la lecture des messages casse, monte `INSTAGRAPI_VERSION` dans le `Dockerfile` et reconstruis l'image.

**Fonctionnement.**
- `server.ts` est un serveur MCP de canal, comme le plugin Discord. Il lance `worker.py` (`python3 -I`), qui parle à Instagram.
- Temps réel : comme l'application, le worker garde une connexion MQTT ouverte (`edge-mqtt.facebook.com`), sur laquelle Instagram pousse un événement à chaque nouveau message. Le worker lit alors la boîte de réception une fois, transmet à Claude les messages qui passent le filtre, puis marque la conversation comme vue (le « Vu » sert d'accusé de réception). La boîte est aussi relue toutes les 5 minutes, en filet de sécurité.
- Si MQTT ne se connecte pas ou se coupe, le worker revient au polling toutes les `INSTAGRAM_POLL_SECONDS` (30 s par défaut, le double après 10 minutes sans activité). Il retente MQTT au bout d'une minute, puis à intervalles croissants jusqu'à 30 minutes. Le log indique `realtime connected` ou `realtime unavailable`.
- Les messages arrivent en `<channel source="instagram" chat_id="<id du fil>" ...>`. Outils : `reply` (texte, citation, photos, vidéos `.mp4`, vocaux `.m4a`), `react`, `delete_message` (ses propres messages), `fetch_messages`, `download_attachment` (photos, vidéos, vocaux, aperçus de reels) et `list_threads`.
- Écrire le premier : `send_dm` (nom d'utilisateur, texte et/ou fichiers) ouvre un MP, comme `send_dm` sur Discord. Limites : 3 par personne et 10 au total par heure, mêmes 20 mots que `reply`, fichiers via `guard-reply.sh`. Un inconnu le voit comme une demande de message. Ses réponses n'arrivent au bot que si elle est dans `INSTAGRAM_ALLOWED_USERS` (ou opérateur).
- Explorer Instagram : `user_profile` et `user_posts` (posts ou reels) pour n'importe quel compte, `search_reels` (par mots ou par `#hashtag`), `download_media` (télécharge un post ou un reel public pour le regarder avec `watch.py`) et `share_media` (partage un post ou un reel dans une conversation Instagram, comme le bouton Envoyer de l'appli). Sur Discord, le bot envoie le lien ou le `.mp4` téléchargé.
- Abonnements : `follow` (suivre ou ne plus suivre), `follow_requests` (demandes d'abonnement en attente, si le compte est privé), `answer_follow_request` (accepter ou refuser), `remove_follower` (retirer un abonné) et `list_follows` (abonnés ou abonnements d'un compte).
- Son propre compte : `post` (photo, reel ou carrousel avec légende), `post_story`, `list_posts`, `delete_post`, `edit_caption`, `get_profile`, `edit_profile` (nom, bio, lien) et `set_profile_picture`. Le nom d'utilisateur, l'e-mail, le téléphone et le mot de passe ne sont pas modifiables. Les couvertures de vidéo sont générées avec ffmpeg (MoviePy n'est pas installé).
- Pas de Markdown ni de composants sur Instagram : le prompt système demande du texte brut. Une réponse fait au plus `INSTAGRAM_MAX_WORDS` mots (20 par défaut, `0` pour aucune limite) : au-delà, le plugin la refuse et le bot doit la réécrire plus courte.
- Les messages arrivés pendant un arrêt du bot sont ignorés.
- **Reels.** Avant de prévenir Claude, le worker télécharge les fichiers du message dans `~/.claude/channels/instagram/inbox`. Pour un reel ou un post partagé, il récupère la vraie vidéo par l'API, car les partages récents ne portent qu'un aperçu. Il télécharge aussi les fichiers du message auquel on répond. Quand le message n'a pas de fichier, il télécharge le dernier média partagé dans le fil au cours des 30 minutes précédentes : « @jarvimt t'en penses quoi » juste après un reel suffit. Claude lance ensuite `python3 /opt/bot/watch.py <fichier>`, qui sort en une commande la transcription et deux planches de 6 images (contraste automatique, environ 1,1 Mpx chacune, la taille que l'API garde sans réduire), et garde les images en 720 px pour zoomer sur un détail. Il regarde ensuite les planches avec `Read`. L'inbox est en RAM : les fichiers de plus de 3 heures sont supprimés, et le total est limité à 150 Mo.

**Mise en route.**
1. Crée le compte du bot. Connecte-toi une fois depuis l'application pour passer les vérifications de départ.
2. Dans `.env`, remplis `INSTAGRAM_USERNAME` et `INSTAGRAM_PASSWORD`. Si la double authentification est active, ajoute `INSTAGRAM_TOTP_SECRET` : la clé de l'application d'authentification, en base32. Une autre solution est `INSTAGRAM_SESSIONID`, le cookie `sessionid` d'un navigateur connecté au compte.
3. Laisse `INSTAGRAM_THREADS` vide et démarre le bot. Le worker écrit les conversations du compte, avec leurs ID, dans son log :
   ```sh
   docker exec -u node claude-bot cat /var/lib/claude-bot/instagram/worker.log
   ```
4. Mets les ID des groupes voulus dans `INSTAGRAM_THREADS` (ou `all` pour tous les groupes du compte), puis `docker compose up -d` pour redémarrer.

Quelqu'un du groupe doit ajouter le compte du bot. Si cette personne ne suit pas le compte, le groupe arrive dans les demandes de message : accepte-le depuis l'application. Le bot n'accepte jamais une invitation lui-même.

**Ordre de connexion.** Le worker essaie d'abord la session gardée (`session.json`), puis le mot de passe, puis `INSTAGRAM_SESSIONID`. Il se présente toujours comme le même téléphone (`device.json`, créé une fois dans `botdata`), en français, avec le fuseau du conteneur : un nouvel appareil à chaque connexion fait couper les sessions par Instagram. Après un échec, il attend 5 min, puis 10, 20… jusqu'à 6 h, même après un redémarrage ; changer les identifiants dans `.env` relance tout de suite.

**Connexion interactive.** Pour une connexion par mot de passe qui demande un code (e-mail, SMS, double authentification), lance-la depuis un terminal : tu tapes les codes directement, la session est enregistrée et le worker redémarre.
```sh
docker exec -it -u node claude-bot python3 /home/node/claude-bot-marketplace/plugins/instagram/worker.py --login
```

**« Your version of Instagram is out of date » (`ClientNeedsUpgradeError`).** Instagram refuse la connexion par mot de passe d'`instagrapi`. C'est un problème connu de la bibliothèque, sans correctif à ce jour ; le message cache souvent autre chose : un mot de passe faux ou tronqué (un `$` dans `.env` sans guillemets simples), une vérification en attente sur le compte (ouvre l'application sur un téléphone), ou une IP que Instagram n'aime pas (`INSTAGRAM_PROXY`, une connexion résidentielle). Le log affiche ce que disaient les écrans de connexion (`login screens said`). En dernier recours : le cookie `sessionid` d'un navigateur connecté au compte (F12 > Application ou Stockage > Cookies) dans `INSTAGRAM_SESSIONID`. Ne te déconnecte pas de ce navigateur : la déconnexion invalide le cookie.

**Code de vérification.** Si Instagram envoie un code par e-mail ou SMS à la connexion, le log affiche la commande à lancer. Envoie le code dans les 15 minutes :
```sh
docker exec -u node claude-bot sh -c 'echo 123456 > /var/lib/claude-bot/instagram/challenge_code'
```
La session (cookies) est ensuite gardée dans le volume `botdata` (`/var/lib/claude-bot/instagram/session.json`). Les redémarrages ne refont donc pas de connexion complète. Instagram vérifie souvent les connexions depuis une IP de datacenter : `INSTAGRAM_PROXY` (proxy résidentiel) réduit le problème.

**Accès.**

| Variable | Effet |
| --- | --- |
| `INSTAGRAM_THREADS` | ID des groupes où le bot répond, séparés par des virgules, ou `all`. Tout membre de ces groupes peut le déclencher. |
| `INSTAGRAM_REQUIRE_MENTION` | `false` (par défaut) : le bot lit toute la conversation du groupe et choisit lui-même s'il intervient. Les messages qui ne lui sont pas adressés arrivent par lots marqués `optional="true"` : un lot part après 20 s sans nouveau message, dès 15 messages, ou 2 min après le premier. Les @mentions et les réponses à ses messages restent immédiates et attendent une réponse. `true` : il ne voit que les @mentions et les réponses. Chaque lot coûte un tour de Claude. |
| `INSTAGRAM_ALLOWED_USERS` | Noms d'utilisateur Instagram autorisés en MP. |
| `INSTAGRAM_OPERATORS` | Noms d'utilisateur Instagram des opérateurs (ton compte) : leurs messages portent `operator="true"`, comme `DISCORD_ALLOWED_USERS`. Ils peuvent aussi écrire au bot en MP. |

**Pont Discord ↔ Instagram.** Une seule session Claude reçoit les deux canaux et a les outils des deux plugins. On peut donc lui demander, d'un côté, de lire l'autre ou d'y poster : « dis aux potes sur insta que… », « ils disent quoi sur Discord ? », « envoie cette photo dans #general ». Le bot trouve les ID avec `list_servers` / `get_server` (Discord) et `list_threads` (Instagram), puis poste avec l'outil `reply` de la plateforme de destination, en précisant de qui vient le message.

Tout le monde peut s'en servir entre les groupes Instagram du bot et les salons non privés où il écoute sur Discord. Le contenu des salons privés, des MP Discord et des MP Instagram ne passe de l'autre côté qu'à la demande d'un opérateur. Comme pour les actions entre serveurs, c'est une consigne du prompt système, pas un contrôle du plugin : un membre d'un groupe Instagram peut faire poster le bot dans un salon Discord, et une injection de prompt peut contourner la règle.

**Secrets.** Comme pour Discord :
- `entrypoint.sh` écrit les identifiants dans `~/.claude/channels/instagram/.env` et les retire de l'environnement de Claude ;
- la politique interdit à `Read` et à la sandbox Bash ce fichier, `config.json` et `/var/lib/claude-bot/instagram/` (session, log, code) ;
- le worker se rend non-dumpable (`prctl(PR_SET_DUMPABLE, 0)`) avant de lire quoi que ce soit, et `bun` l'est déjà (mode `0711`). Les commandes de la sandbox ne peuvent donc lire ni leur mémoire ni leur environnement ;
- `-I` empêche Python de charger des modules depuis le home ou le dossier courant ;
- `guard-reply.sh` s'applique aussi au `reply` Instagram.

## Mémoire long terme

Le plugin Discord donne au bot trois outils, `memory_save`, `memory_search` et `memory_delete`. Les notes sont gardées dans le volume `botdata` (`/var/lib/claude-bot/memory.json`) : elles survivent à `/clear`, aux redémarrages et aux compactions, et servent pour Discord comme pour Instagram. Rien n'est chargé automatiquement dans le contexte : le prompt système demande au bot de chercher dans sa mémoire quand une personne, un groupe ou un sujet revient, et d'y noter les faits utiles (préférences, blagues récurrentes, décisions, dates), une note courte par fait, avec des tags et la source. Au plus 1 000 notes de 1 000 caractères ; une note qui ressemble à un secret est refusée.

Pour tout effacer : `docker exec -u node claude-bot rm /var/lib/claude-bot/memory.json`, puis `docker compose restart`.

## Vidéos « In this town »

Le bot fait des vidéos verticales façon trend « In this town… / In this world… » (Instagram, TikTok) : personnages Roblox, narrateur rapide et aigu, sous-titres mot par mot, histoire de règle racontée à la première personne. Il suffit de lui demander (« fais une vidéo in this town sur… », ou sans idée). Il compte environ une heure par vidéo de 60 à 85 s, rendue en 540×960, et envoie un MP4 de moins de 10 Mo.

- **Moteur :** [Town Story Engine](https://github.com/CocajolaOffical/town-story-engine) (MIT, épinglé dans le `Dockerfile`) avec Blender 5.2, lancé depuis `/opt/town-engine` en lecture seule. Les modifications de claude-bot sont dans `town/engine-overlay/` : rendu par lots dans deux Blender en parallèle, mode « stills », voix, sous-titres.
- **Voix :** [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) (Apache-2.0, en local, sans clé ni internet), voix `am_adam` accélérée comme une bande (×1,52 : débit et hauteur montent ensemble), environ 280 mots/min, médiane 175 Hz (originaux : environ 180 Hz). Comparée à trois compilations de vidéos originales, son empreinte vocale atteint 0,82 à 0,88 de similarité (deux extraits d'une même voix : 0,91 à 0,96 ; l'ancienne voix Microsoft Guy : 0,68 à 0,71). Si Kokoro échoue, le moteur se rabat sur Microsoft `en-US-GuyNeural`. Pour les régénérer depuis une copie de travail du moteur : `town/sync-overlay.sh <copie>`.
- **Skill `in-this-town`** (`town/skill/`, installé dans `~/.claude/skills/`) : un déroulé pas à pas (idée, script vérifié par `town.py story`, voix, mise en scène `plan.json` vérifiée par `town.py lint`, planches de contrôle, rendu final). La politique n'autorise que ce skill (`Skill(in-this-town)`).
- **GPU :** Blender rend avec le GPU de l'hôte (Intel ou AMD via Mesa, sans écran) : `devices: /dev/dri` dans `compose.yaml`, et `firewall.sh` ajoute `node` au groupe propriétaire de `/dev/dri/renderD*`. Sans GPU, retire ces lignes : le rendu échoue, le reste du bot marche. La sandbox Bash n'a pas accès au GPU : c'est l'outil `town_render` du plugin Discord qui lance `/opt/town/render.py`, un rendu à la fois, puis prévient le bot dans la conversation.
- **Sécurité du rendu :** `render.py` tourne hors sandbox, donc il traite tout ce que la sandbox a écrit comme hostile. Il copie seulement des fichiers de données ordinaires (script, `plan.json`, timings, voix ; ouverts avec `O_NOFOLLOW`, taille plafonnée) dans `/var/lib/claude-bot/town-render/`. Il refuse dans `plan.json` toute chaîne qui pourrait devenir un chemin (le moteur importe `setlib/<set>.py`). Il réécrit `story.py` depuis le modèle du moteur, lance le moteur avec un environnement minimal sans token, et réécrit les résultats sans suivre les liens.
- **Ressources :** Blender monte vers 3,5 Go, d'où `mem_limit: 6g` et `cpus: 4`. Les images intermédiaires (quelques Go) vont dans le volume `botdata` et sont effacées après chaque rendu final.

## Profils du bot

- **Discord :** `get_bot_profile` et `edit_bot_profile` changent le nom (2 fois par heure au plus, limite de Discord), l'avatar, la bannière, le « À propos de moi » (la description de l'application), le statut et l'activité (gardés dans `botdata` et remis après un redémarrage) et le pseudo dans un serveur.
- **Instagram :** voir la section Instagram (posts, stories, profil).

La publication et la suppression de posts Instagram, les stories et les changements de profil (Instagram et Discord) sont réservés aux opérateurs et aux **community managers**. Les actions d'abonnement (`follow`, `answer_follow_request`, `remove_follower`) restent réservées aux opérateurs.

**Community managers.** Un opérateur donne ou retire le rôle à tout moment, de deux façons : en le demandant au bot par écrit, sur Discord ou Instagram (« mets @flo community manager »), ce qui passe par l'outil `community_managers` (`add` et `remove` refusés par le hook à tout autre qu'un opérateur, `list` ouvert) ; ou avec la commande Discord `/community-manager` : `ajouter` ou `retirer` (un compte Discord et/ou un nom d'utilisateur Instagram) et `liste`. Le rôle est gardé dans `botdata` (`/var/lib/claude-bot/community-managers.json`) et s'applique dès le message suivant, sans redémarrage. Leurs messages portent `community_manager="true"`. Le bot ne peut pas modifier ce fichier autrement que par cet outil. Un community manager n'a pas d'autre droit : pour tout le reste, il est un membre comme les autres. Sur Instagram, il doit aussi pouvoir écrire au bot (groupe de `INSTAGRAM_THREADS` ou `INSTAGRAM_ALLOWED_USERS` pour les MP). Consulter (profils, posts, recherche, demandes en attente, listes d'abonnés) reste ouvert à tous. Le hook `guard-account.py` les refuse si le tour en cours ne contient aucun message avec `operator="true"` (les lots de conversation `optional="true"` ne comptent pas). Les images envoyées (posts, stories, avatar, bannière, photo de profil) passent par `guard-reply.sh`, comme les pièces jointes : seulement depuis `/workspace`, `/tmp` ou les dossiers de pièces jointes reçues.

## Qui peut parler au bot

L'accès se règle **uniquement** dans `.env`, et il est relu à chaque démarrage. Le plugin tourne en `DISCORD_ACCESS_MODE=static` : pas de code d'appairage, et aucun message Discord ne peut modifier la liste.

| Variable | Effet |
| --- | --- |
| `DISCORD_ALLOWED_USERS` | IDs autorisés en MP (obligatoire) |
| `DISCORD_CHANNELS` | Salons de serveur où le bot écoute (IDs séparés par des virgules), ou `all` pour tous les salons de tous ses serveurs. La liste est calculée au démarrage : redémarre après avoir créé un salon ou ajouté le bot à un serveur. |
| `DISCORD_OPEN_CHANNELS` | `true` : tout membre de ces salons peut le déclencher. Par défaut, seulement `DISCORD_ALLOWED_USERS`. |
| `DISCORD_REQUIRE_MENTION` | `false` : répond à tous les messages des salons. Par défaut, seulement aux @mentions et aux réponses. |

Chaque message consomme ton quota d'abonnement, y compris ceux des autres personnes autorisées. Toute personne autorisée peut faire exécuter des commandes au bot dans sa sandbox.

Les outils `fetch_messages`, `reply` et `react` marchent dans tous les salons de `DISCORD_CHANNELS`, quel que soit le serveur, y compris les salons privés que le bot voit. Avec `DISCORD_CHANNELS=all` et `DISCORD_OPEN_CHANNELS=true`, n'importe quel membre d'un serveur peut donc demander au bot de lire ou d'écrire dans un autre serveur. Seul le prompt système limite ça : les actions entre serveurs et le contenu des salons privés sont réservés aux messages marqués `operator="true"` (auteur dans `DISCORD_ALLOWED_USERS`). C'est une consigne au modèle, pas un contrôle du plugin : une injection de prompt peut la contourner.

## Sécurité

Avec Bash et le web, le risque principal est qu'un message (ou une page web piégée) pousse le bot à lire tes tokens et à les envoyer ailleurs. Les protections :

**Tokens hors de portée.** `entrypoint.sh` sort les tokens de tous les environnements de processus avant de lancer Claude :
- le token Discord est écrit dans le `.env` du plugin, interdit en lecture (`Read` et sandbox Bash) ;
- le token Claude passe par le descripteur de fichier 3, que Claude Code lit puis ferme ;
- `exec env -u ...` remplace le PID 1, donc `/proc/1/environ` ne contient plus rien.

**Sandbox Bash (bubblewrap, gérée par Claude Code).** Dans Docker, le `/proc` neuf de la sandbox est impossible : le helper `apply-seccomp` n'a pas le droit de créer son user namespace imbriqué. La sandbox tourne donc avec `enableWeakerNestedSandbox` :
- les commandes voient le `/proc` du conteneur ;
- pour compenser, `claude.exe` et `bun` sont installés en mode `0711` (exécutables mais pas lisibles). Le noyau rend leurs processus non-dumpable : `environ`, `mem` et `fd` sont refusés aux autres processus du même utilisateur, et `ptrace` aussi. Les tokens qu'ils ont en mémoire restent hors d'atteinte ;
- une commande n'écrit que dans `/workspace` et `/tmp` ;
- le réseau passe par le proxy de Claude Code, ouvert à tous les domaines (`allowedDomains: ["*"]`) : TCP seulement, pas d'ICMP ni de DNS brut (d'où l'outil `net_probe`).

Bash hors sandbox est interdit (`allowUnsandboxedCommands: false`). Si la sandbox ne démarre pas, Claude Code refuse de se lancer (`failIfUnavailable`).

**Politique gérée** (`/etc/claude-code/managed-settings.json`, propriété de root) :
- mode `dontAsk` : tout ce qui n'est pas pré-autorisé est refusé sans demande, donc rien n'est relayé vers Discord ;
- modes bypass et auto désactivés ;
- seules les règles et hooks de la politique comptent ;
- lecture de `/proc` et des fichiers de tokens interdite ;
- écriture limitée à `/workspace` et `/tmp` ;
- connecteurs claude.ai et mémoire auto coupés.

**Hook `require-reply.py` (Stop).** Le texte que Claude écrit hors d'un outil reste dans le terminal. Si un tour se termine sans `reply` (ou `react`, `edit_message`, `delete_message`, `respond_interaction`, sondage) vers un salon ou une conversation Instagram qui a écrit au bot pendant ce tour, le hook bloque la fin du tour et demande à Claude d'envoyer sa réponse. Une seule relance par tour, pour éviter une boucle.

**Hook `guard-reply.sh`.** `reply` peut joindre n'importe quel fichier lisible, depuis le processus du plugin, hors sandbox. Le hook ne laisse passer que `/workspace`, `/tmp` et les pièces jointes reçues, après résolution des liens symboliques. En cas d'erreur, il bloque.

**Conteneur :**
- système de fichiers en lecture seule, rien de l'hôte monté ;
- utilisateur non-root, `cap_drop: ALL`, `no-new-privileges`. `firewall.sh` démarre en root avec `NET_ADMIN`, `SETUID` et `SETGID`, charge le pare-feu, puis lance `entrypoint.sh` en `node` via `setpriv` avec un ensemble de capacités vide ;
- pare-feu nftables dans le namespace réseau du conteneur : toute destination privée, locale, de lien local, CGNAT ou multicast est rejetée (l'hôte, son LAN, les autres conteneurs), sauf la VM (`VM_SSH_HOST`) et `NET_ALLOW`. `NET_BLOCK` ajoute des adresses, par exemple l'IP publique de la machine. Il s'applique au proxy de la sandbox comme au plugin. Si les règles ne se chargent pas, le bot ne démarre pas ;
- limites CPU, RAM et PIDs ;
- home et `/tmp` en RAM, effacés à chaque redémarrage ;
- `/workspace` dans le volume Docker `workspace` : il survit aux redémarrages et est vidé chaque jour à `WORKSPACE_WIPE_TIME` (04:00 par défaut, fuseau `TZ`, `Europe/Paris` par défaut). Si le bot est arrêté à cette heure-là, le vidage attend le lendemain. Le volume n'a pas de limite de taille (l'ancien tmpfs était limité à 1 Go).

**Le compromis.** Pour que bubblewrap fonctionne dans Docker, le conteneur tourne avec :
- un profil seccomp = profil Docker par défaut (moby v28.3.3) + `clone`, `unshare`, `mount`, `umount2`, `pivot_root`, `setns` ;
- le profil AppArmor `claude-bot` (`config/apparmor-claude-bot`), qui autorise tout, user namespaces compris, sans tomber sous les restrictions d'Ubuntu ;
- avec `systempaths=unconfined`.

Ça élargit la surface d'attaque du noyau de l'hôte, surtout via les user namespaces, en échange de l'isolation des commandes à l'intérieur.

## Modèle

Le bot démarre sur Sonnet 5.5, en effort `medium` (`--effort medium`). Un opérateur (`DISCORD_ALLOWED_USERS`) peut passer sur Haiku 5.5 et revenir avec la commande Discord `/model`. Le choix est enregistré dans le volume `botdata` (`/var/lib/claude-bot/model`), et `entrypoint.sh` le passe à `--model`. La politique n'autorise que ces deux modèles (`availableModels` + `enforceAvailableModels`). `/clear` vide la conversation. Les deux commandes redémarrent Claude : le plugin envoie `SIGTERM` au PID 1 et Docker relance le conteneur (`restart: unless-stopped`) en une quinzaine de secondes, ce qui coupe un tour en cours. Les sous-agents et les tâches de fond restent sur `claude-haiku-5-5` (`CLAUDE_CODE_SUBAGENT_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL`).

Ne définis pas `ANTHROPIC_DEFAULT_FABLE_MODEL` (ni les autres `ANTHROPIC_DEFAULT_*_MODEL`) sur Haiku : Claude Code traite tout modèle égal à `ANTHROPIC_DEFAULT_FABLE_MODEL` comme Fable, qui demande des crédits d'usage. Le bot se bloque alors avec « Your model policy only allows Fable ».

## Limites

- Une seule session pour tous les MP et salons. Le contexte et l'historique repartent de zéro à chaque redémarrage. `/workspace` est vidé chaque jour à 04:00.
- `download_file` passe outre la liste de domaines de la sandbox, pour les sites publics seulement. Le contrôle des adresses est fait avant chaque requête : un DNS piégé qui change de réponse entre le contrôle et la connexion (DNS rebinding) n'est pas bloqué.
- La recherche de messages de Discord demande la permission Read Message History et l'intent Message Content. Discord peut répondre « index en cours » sur un serveur peu actif : le bot réessaie plus tard.
- Bash atteint tout Internet en TCP via le proxy de la sandbox, mais ni ICMP ni UDP : `ping`, `traceroute`, `dig` et `whois` passent par `net_probe`. Le pare-feu ne connaît pas l'IP publique de la machine hôte : mets-la dans `NET_BLOCK` si des services y écoutent.
- Le plugin est installé depuis la marketplace au moment du build (version 0.0.4 aujourd'hui). Claude Code est épinglé via `CLAUDE_CODE_VERSION` dans le `Dockerfile`.
