# Réglages dmgbuild. Icônes groupées à gauche, visibles même quand Finder impose sa barre latérale.
import os
racine = os.getcwd()  # dmg.sh se place à la racine du dépôt
app = os.path.join(racine, "dist-release", "Trifold.app")
format = "UDZO"
filesystem = "HFS+"
files = [app]
symlinks = {"Applications": "/Applications"}
icon = os.path.join(racine, "app", "icons", "icon.icns")
window_rect = ((200, 120), (600, 380))
default_view = "icon-view"
show_sidebar = False
show_toolbar = False
show_status_bar = False
show_tab_view = False
show_pathbar = False
icon_size = 100
text_size = 13
icon_locations = {"Trifold.app": (110, 165), "Applications": (350, 165)}
