// Vorlage für die Zugangsdaten.
// Kopiere diese Datei nach "secrets.h" (im selben Ordner) und trage deine Daten ein.
// secrets.h wird NICHT ins Git hochgeladen.
#pragma once

#define WLAN_SSID     "DeinWLAN"
#define WLAN_PASSWORT "DeinWLANPasswort"

// Geheimes Token, das ASTRA bei jeder Anfrage mitschicken muss.
// Leer lassen ("") schaltet die Prüfung ab – nur zum Testen empfohlen.
#define API_TOKEN     "bitte-aendern-1234"

// Name im Netzwerk -> erreichbar als http://schreibtisch.local
#define MDNS_NAME     "schreibtisch"
