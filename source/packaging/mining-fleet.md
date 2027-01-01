# Mining Fleet Suite · SharedSetup v2

`Build-Updater.ps1` baut den Desktop aus dem Checkout und paketiert ihn mit
SharedSetup v2. `-CheckEngine` meldet neuere stabile Releases zur Prüfung.
Die Datei `sharedsetup-pin.json` bindet Release-ZIP, Engine und Alt-Inventar.
Die reguläre App-ID ist `mining-fleet`. Neu gebaute Programmdateien erhalten
Version 0.1.5. Ein reiner Engine-Wechsel bei 0.1.2 setzt identische
Programmdateien des registrierten SharedSetup-v1-Pakets voraus.

Das vollständige externe Profil unter `%USERPROFILE%\.mining-suite`
und der SSH-Ordner bleiben am selben Ort. Preserve schützt zusätzlich
bekannte Konfigurationsdateien und Datenordner, falls sie im Programmordner
liegen. `_internal/config.example.json` bleibt eine Programmdatei.

Das inventarisierte Altmaterial stammt aus zwei überprüften portablen
Windows-Archiven und fünf überprüften Legacy-Payloads. Das alte lokale
Besitzmanifest bleibt beim Import als Fremddatei erhalten. Der Abgleich
verwendet die gepinnten Inventare. Zusätzliche nicht passende Altstände
benötigen ein eigenes geprüftes Inventar.

Der native Starter prüft die PythonCore-3.14-Registrierung zuerst maschinenweit
und danach pro Benutzer. Er prüft jede DLL vor dem Laden gegen den im Starter
festgelegten SHA-256 der CPython-3.14.11-x64-DLL und verwendet ausschließlich
die geprüfte Standardbibliothek und die Erweiterungen aus dem App-Ordner.
CLI, MCP und Worker verwenden denselben Starter. MINING_FLEET_JIT=0 schaltet
den experimentellen JIT für den Prozess aus. --runtime-info zeigt den
tatsächlichen Zustand und die geladene Python-Quelle an.

Der diagnostische Aufruf zeigt mit runtimeReason die gewählte Quelle oder
den Grund für die mitgelieferte Laufzeit. Der Installer verwendet ausschließlich
die eigenen Programmdateien. Der Build-Katalog prüft bei --shared nur das
bereits ausdrücklich gewählte Build-Python samt Paketbestand und Isolation.
Einträge in sharedSetupV1Paths sind Dateiverweise und keine Startbefehle.

Das sechste Inventar prüft die 63 Programmdateien des privaten 0.1.2-JIT-Installers mit SHA-256 bb636a7c31bc18ae09f16545940b32bc990824f35533b4ac9dbe5dc3d3586fa4.

Private Testvariante mit siebtem Inventar aus dem verifizierten historischen Windows-Sicherheitsupdate 0.1.2 mit 984 Programmdateien.

## Private Laufzeitkorrektur für 0.1.5

Der Windows-Starter lehnt als InstallPath eingetragene Scripts-Verzeichnisse
sowie pyvenv.cfg im angegebenen Verzeichnis oder eine Ebene darüber ab.
Die Suche bleibt auf die beiden PythonCore-Schlüssel und die mitgelieferte
Laufzeit beschränkt. Der Starter führt keine externe python.exe aus.
Die geladene DLL muss den festgelegten Hash und den erwarteten Pfad haben.
Die Diagnose --runtime-info liefert pythonDllPath aus dem laufenden
CPython-Modul. Für die Abnahme diesen lokalen Pfad mit dem erwarteten
Basisverzeichnis vergleichen. Die Ausgabe kann einen Benutzernamen enthalten.
Die Paketverzeichnisse externer Installationen und venvs werden nicht importiert.

## Gemeinsame Fähigkeiten

MiningFleet.exe --cli capabilities und das MCP-Werkzeug capabilities liefern
systemCapabilities (Schema 1). python beschreibt nur den aktuellen Prozess.
optional meldet nicht abgefragte Komponenten als not-probed. localAI und
onlineUpdateViaMcpAllowed geben Einstellungen an. Weder eine Verbindung
noch eine GPU-Abfrage ist dafür erforderlich. Die vollständige lokale
DLL-Diagnose bleibt dem getrennten Aufruf --runtime-info vorbehalten.

## Privater v3-Entwicklungsstand

Für die erste geänderte Nutzlast unter 0.1.5 enthält
`mining-fleet-v3.json` die positive Ganzzahl `BuildRevision` mit Wert 1.
Bei weiteren Änderungen der Nutzlast unter derselben App-Version diesen
Wert erhöhen. Die übrigen Profilfelder müssen mit dem bisherigen Profil
übereinstimmen. Bei gleicher Nutzlast ist dieselbe Revision zulässig.

Das Build-Skript wählt dieses Profil erst bei geprüftem v3-Pin.
Die v2-Bindung und die bisherigen Inventare bleiben hier unverändert.
Ein vorhandenes Lock am Ausgabeort wird vor dem Ersetzen geprüft.
Für saubere Builds die vorherige Lock-Datei am Ziel bereitstellen.
Die verbindliche Prüfung gegenüber dem tatsächlich installierten Stand
bleibt Aufgabe von SharedSetup. Keine Freigabe mit einem lokalen
Test-Digest oder ohne das geprüfte v3-Release erzeugen.
