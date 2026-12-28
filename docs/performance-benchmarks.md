# Laufzeitvergleich unter Windows

[Messdaten und Archivprüfsummen](../examples/quality-v2/performance.json). Pro Größe ein Lauf je Version mit `scripts.measure_demo`, identischem alten Stichprobenverfahren, Startwert 42, 01.01. bis 01.02.2025, vier Fachgebieten und sechs Layouts. Ausgangspunkt vor der Rendering-Optimierung war der lokale Stand 064847c. Gemessen wurde die Erstellung mit Schreiben und Prüfung ohne Modellaufruf. Die Zeiten sind Einzelbeobachtungen.

|Belege|Vorher s|Nachher s|Faktor|Prüfung danach s|ZIP MiB|Spitze Hauptprozess MiB vorher / nachher|
|---:|---:|---:|---:|---:|---:|---:|
|10|0,65|0,52|1,25|0,11|0,03|89,28 / 89,49|
|100|4,27|3,42|1,25|1,36|0,31|91,23 / 91,62|
|500|19,33|11,85|1,63|4,72|1,56|97,84 / 96,55|
|1 000|37,29|20,45|1,82|9,18|3,16|104,32 / 102,21|
|3 000|115,99|57,76|2,01|27,04|9,66|123,98 / 123,64|
|10 000|494,95|212,84|2,33|109,61|32,84|180,64 / 182,77|

Beim Profiling mit cProfile entfielen bei 100 Dokumenten rund 7,22 von 11,45 Sekunden auf PDF-Erstellung. Die Instrumentierung erzeugt eigenen Aufwand. Das Studio vermeidet doppelte Textextraktion und überflüssige Probelayouts. Zufallsauswahl und Archivschreiben bleiben im Hauptprozess. PDF und JSON werden bei paralleler Ausführung in begrenzten Gruppen von acht Belegen pro Prozess erzeugt und geordnet geschrieben. Fehler beim Prozessstart können zur seriellen Ausführung führen. Das Manifest und die Analyse wachsen mit der Belegzahl.

Standard nutzt einen Prozess. Optimiert nutzt ab 500 Belegen drei Prozesse. Bei 100 Belegen dauerten drei Prozesse 5,25 s. Der Startaufwand lohnte sich dort nicht. Beide Wege prüfen gespeicherte Dateien. Alle sechs ZIP-Paare hatten identische SHA-256-Werte. Die Validierung beanspruchte bei 10 000 Belegen mehr als die Hälfte der Laufzeit. Prozesszeiten können sich überlappen. Spitzenwerte enthalten keine Kindprozesse.

Ab 100 Rechnungen läuft der Export im Hintergrund. Die Restzeit schätzt die Dauer aus beobachtetem Fortschritt bei Erstellung und Prüfung. Ein Abbruch wird an Verarbeitungsschritten erkannt. Ein unfertiger Lauf wird nicht als fertiger Datensatz angeboten. Parallele Browser-Sitzungen und harte Prozessabbrüche sind nicht umfassend getestet.

[PowerShell-Befehle](university-demo.md). Für erneute Messungen Last und Softwareversionen festhalten, mehrere Wiederholungen durchführen und die neue Stichprobenlogik separat messen.
