# Journal des versions

DragonControl — par Leksa667 from Netari.

## 1.0.7
- Capture d'écran DXGI (Desktop Duplication) en ctypes pur, avec repli GDI :
  jusqu'à 60 images/s en 1080p au lieu de ~19.
- Écrans HDR : capture en virgule flottante et conversion vers sRGB avec le
  niveau de blanc SDR de Windows (plus d'image surexposée).

## 1.0.6
- Visionneuse : affichage par tuiles, seules les zones modifiées sont
  recopiées (un curseur qui clignote ne redessine plus tout l'écran).

## 1.0.5
- Le délai d'une commande n'est plus utilisé comme délai de connexion TCP
  (commandes beaucoup plus rapides hors de la maison).

## 1.0.4
- Mode administrateur optionnel (tâche planifiée « DragonControl »,
  `install.ps1 -Admin / -AdminOnly / -RemoveAdmin`).

## 1.0.3
- Battement de cœur et reconnexion automatique de la visionneuse, touches
  relâchées après une coupure brutale.
- Envois non bloquants (file + thread d'écriture).
- Détection de la fenêtre administrateur qui bloque souris et clavier,
  commande `dc unblock`.

## 1.0.2
- Association confirmée des deux côtés.
- La découverte ne réécrit plus la configuration.
- Presse-papiers distant soumis à l'interrupteur de partage.

## 1.0.0
- Première version : écran, souris/clavier, presse-papiers, fichiers,
  terminal à distance, commande `dc`.
