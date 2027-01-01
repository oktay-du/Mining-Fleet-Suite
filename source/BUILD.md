# MiningFleet 0.1.5 · Windows x64

Privater Entwicklungsstand mit v3-Client und BuildRevision 1. Maßgeblich sind `matrix_updater.py` und `suite_link.py` (jeweils VERSION) sowie Version in beiden Setup-Profilen. `packaging/sharedsetup.py` prüft die Übereinstimmung. Die separate 0.1.2-Linie ist kein zweites Produkt.

## Voraussetzungen

- Windows x64, PowerShell ab 7.2, mindestens 1 GiB freier Platz auf dem Quelllaufwerk. In einem leeren lokalen Verzeichnis entpacken. In PATH müssen `x86_64-w64-mingw32-gcc` mit MinGW-w64/UCRT und für die Installer-Erstellung Git liegen.
- Reguläres CPython 3.14.11 amd64 mit GIL, experimentellem JIT, Tcl/Tk 9.0.5 und den geprüften Korrekturen. Ein unverändertes Standard-Python genügt für diesen Build nicht. Die Vorbereitung steht in `WINDOWS314.md`, Schritte 1 bis 3. Die beiden Linux-Skripte `security/prepare-fleet-runtime.sh` und `security/build-win314-libs.sh` enthalten die exakten Eingabedateien, Patches und Prüfsummen. Getrennte, leere Arbeitsverzeichnisse verwenden. Die geprüften OpenSSL-3.5.10- und zlib-1.4-DLLs gehören in die private Build-Laufzeit. Der angepasste PyInstaller-Bootloader ist nur für den separaten Legacy-Updater erforderlich.
- Eine vorbereitete isolierte Windows-Build-Umgebung außerhalb des Quellbaums mit genau den sieben Paketen aus `requirements-win314.lock`. Laufzeit und Wheels gehören nicht ins Quellarchiv. Die Beispiele mit 0.1.2 in WINDOWS314.md sind historisch. Für den aktuellen Desktop gilt der folgende Aufruf.

## App bauen

PowerShell im entpackten Hauptordner. Die vorbereitete Build-Umgebung liegt im Nachbarordner `fleet-build`. Bei anderem Speicherort ausschließlich die erste Zeile anpassen.

~~~powershell
$py = (Resolve-Path '..\fleet-build\Scripts\python.exe').Path
pwsh -NoProfile -File .\Build-Windows.ps1 -BuildPython $py -PrepareOnly
if ($LASTEXITCODE -ne 0) { throw 'Desktop-Build fehlgeschlagen' }
~~~

Der komplette App-Ordner vor der Installer-Erstellung ist `dist\MiningFleet\`. Einstieg ist `MiningFleet.exe`. Den Unterordner `_internal` vollständig lassen. Für den optionalen UI-Test auf einem Windows-Desktop den Schalter `-PrepareOnly` weglassen. Die eigenständige Diagnose lautet `.\dist\MiningFleet\MiningFleet.exe --runtime-info`.

## Installer und fehlende Eingaben

Enthalten sind die v2-Integration, Altinventare und die aktuelle v3-Vorbereitung in `packaging\mining-fleet-v3.json`. Die Registrierung wird nur für die Rolle base ausgewertet. Das geprüfte v2-Profil bleibt `packaging\mining-fleet.json`. Das Tool wählt v3 erst bei einem geprüften v3-Pin. Bei neuer Nutzlast derselben Version BuildRevision erhöhen und die vorherige Lock-Datei am Ausgabepfad vorhalten.

Der Desktop benötigt keine Git-Historie. Für die spätere Paketierung verlangt der vorhandene Wrapper einen sauberen Git-Arbeitsbaum mit lokalem Commit. Nach dem Entpacken bei Bedarf einen neuen lokalen Checkout anlegen, vor dem Build nur die geprüften Quellen aufnehmen und lokal committen. Dabei die restriktive .gitignore beachten. Kein Remote erforderlich. Der neue lokale Commit hat eine eigene Identität.

~~~powershell
pwsh -NoProfile -File .\Build-Updater.ps1 -BuildPython $py -PrepareOnly
~~~

Dieser zweite Befehl erzeugt mit dem aktuell gepinnten v2-Archiv `dist\MiningFleet-0.1.5-x64.exe` samt Lock-Datei, sofern die Engine verfügbar ist. Er baut den Desktop erneut. Bei leerem Cache ruft der Wrapper das gepinnte Release online ab. Für einen Offline-Aufruf nach dem Desktop-Build das geprüfte v2-Archiv separat bereitstellen und stattdessen `& $py -I -B .\packaging\sharedsetup.py --archive ..\SharedSetup-win-x64.zip` verwenden. Das v2-Paket ist keine Freigabe zur Aktualisierung einer anderen 0.1.5-Nutzlast.

Nicht enthalten sind die externe SharedSetup-Engine, ein freigegebener v3-Pin, private Signaturschlüssel, fertige Laufzeitbinärdateien und gegebenenfalls das letzte private Installer-Lock am Ausgabeort. Ohne freigegebenes v3-Release ist ein produktiver v3-Installer nicht reproduzierbar. Die Projektlizenz liegt als Entwurf in LICENSE-DRAFT.md vor.

## Herkunft

Lokaler Git-Stand `b7ddfd7c299d5986495041be3a826df7563919d4`. SHA256SUMS.txt enthält die Prüfsummen aller Dateien außer der Prüfliste selbst. Das Archiv enthält keine Git-Historie. Die Windows-Befehle wurden bei diesem Export nicht ausgeführt.
