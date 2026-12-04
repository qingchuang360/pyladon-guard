# Pyladon Guard

[English](README.md) · [简体中文](README.zh-CN.md) · **Français** · [Español](README.es.md)

<p align="center">
  <img src="brand/out/banner.png" alt="Pyladon Guard · 本地 AI 环境守卫" width="860">
</p>

Un garde local pour les environnements de programmation assistée par IA. Un seul client
gratuit protège **Claude Code**, **Codex** et **Gemini CLI** sur la même machine :
surveillance des connexions de tous les processus au niveau de l'interface réseau,
21 contrôles d'environnement en lecture seule, et analyse du rythme d'usage des jetons.

Pyladon examine toutes les connexions sortantes au **niveau de la carte réseau** et
attribue à chacune `allow` / `warn` / `block`. Pourquoi pas au niveau de l'adresse d'API :
Claude Code ne se contente pas d'appeler une API — il ouvre un navigateur, lance des
scripts Python, fait des `git pull`. Surveiller uniquement `ANTHROPIC_BASE_URL` laisse
passer la majorité du trafic.

## Produits

| Produit | État | Remarques |
|---|---|---|
| **Pyladon Guard** | Ce dépôt · gratuit | Surveillance et protection, Claude Code / Codex / Gemini |
| Pyladon Airlock | Bêta privée · payant | Isolation par machine virtuelle, détruite à la fin de la session |
| pyladon-portal | Site web | Site statique de pyladon.com, sans dépendance de code |

Les trois clients partagent un même moteur de collecte et de décision ; les différences
tiennent uniquement à `pyladon_guard/profiles/*.json`. Ce dépôt était auparavant publié en
trois versions (`For Claude` / `For Codex` / `For Gemini`), désormais réunies en une seule.

## Fonctions

| Capacité | Détail |
|---|---|
| Surveillance réseau | Table des connexions système, TCP + UDP, tous les processus. Aucune liste blanche par nom |
| Trois verdicts | `allow` / `warn` / `block`. Une autorisation porte toujours une raison : boucle locale, réseau local, proxy local, prise en charge par le TUN, ou proxy inactif |
| Contrôle d'environnement | 21 vérifications en lecture seule, cinq groupes, chacune rattachée à la couche d'isolement qui la supprimerait (L0–L3) |
| Analyse comportementale | Jetons par heure locale, fenêtre de pointe de 3 heures, cohérence avec le rythme de la région |
| Référence régionale | Déclare le pays du compte ; fuseau, langue et heures d'activité sont comparés à cette région |
| Gel de processus | Gele le sujet concerné sur les règles graves ; libération en un clic |

## Installation

Windows 10 / 11 (x64), archive portable d'environ 24 Mo. Décompressez et lancez — sans
installateur, sans service, sans démarrage automatique. Supprimez le dossier pour désinstaller.

1. Téléchargez le dernier `pyladon-guard.exe` depuis [Releases](https://github.com/qingchuang360/pyladon-guard/releases)
2. Lancez-le : le premier démarrage effectue un contrôle d'environnement (environ 6 s)
3. La détection fonctionne en utilisateur normal ; **couper** une connexion exige les
   droits administrateur

Depuis les sources :

```bash
python -m pyladon_guard --serve      # panneau + surveillance
python -m pyladon_guard --selftest   # sonde de sortie
python -m pyladon_guard --simulate   # auto-test de la logique de verdict
```

## Fonctionnement

```
1. Collecter  lire la table des connexions une fois par seconde
2. Décider    comparer chaque connexion à l'état du proxy et du TUN
3. Agir       journaliser, notifier, ou couper la connexion
```

Rien n'est proxifié, transféré ni tunnellisé. Pyladon ne touche ni à
`ANTHROPIC_BASE_URL`, ni à `HTTPS_PROXY`, ni au fichier hosts, ni au routage.

## Verdicts

- **Allow** — boucle locale, adresse privée, passage par le proxy local, prise en charge
  par le TUN, ou aucun proxy actif. La raison est enregistrée avec l'entrée.
- **Warn** — un proxy est actif mais la connexion part directement sur Internet. L'UDP est
  explicitement rétrogradé en avertissement, faute de pouvoir être coupé.
- **Block** — règle grave déclenchée et coupure automatique activée. Sans droits
  administrateur, l'action se réduit à une entrée de journal, et l'interface le dit.

## Référence régionale

Chaque contrôle a besoin d'un référentiel : à quoi ressemble un utilisateur normal de ce
pays. Choisissez une région cible dans les réglages (11 régions), ou laissez `auto` pour
déduire du fuseau horaire du système.

La comparaison est volontairement simple : le décalage horaire doit appartenir à la
région (les États-Unis en acceptent sept), la langue du système doit être l'une de ses
langues courantes, et l'échec des deux à la fois est un constat grave, pas un simple
avertissement.

L'analyse comportementale utilise la même référence, mais convertit les horodatages dans
**l'heure locale de la région** avant de les répartir. Déclarer les États-Unis en
travaillant à 14:00 UTC+8 correspond à 01:00 à New York — c'est ce que voit la plateforme.

`auto` n'est qu'une déduction : l'interface indique toujours « manuel » ou « déduit ».

## Confidentialité

Tout s'exécute localement : aucun compte, aucun point de télémétrie, aucun envoi. Le
client lit la table des connexions, les fichiers de configuration locaux et les journaux
de session locaux ; il n'écrit que son propre journal sous `%APPDATA%\pyladon`.

## Périmètre et limites

- Ne déchiffre pas TLS : seules les métadonnées de connexion sont inspectées.
- Ne modifie pas votre configuration : ni `settings.json`, ni hosts, ni proxy.
- Windows uniquement pour l'instant ; la couche plateforme est isolée, macOS/Linux non implémentés.
- Le gel est au mieux : sans droits administrateur, le processus est seulement observé.

## Documentation

Les notes techniques complètes — architecture, machine à états, classification des fuites,
les 21 contrôles, le modèle d'isolement, le packaging — sont en chinois :
[README.zh-CN.md](README.zh-CN.md).

## Licence

Code source consultable et utilisable à titre personnel. Toute redistribution commerciale
demande une autorisation. Le nom et le logo Pyladon sont des marques de leur titulaire.
