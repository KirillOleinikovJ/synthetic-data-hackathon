# Gemessene Ergebnisse

Ergänzung zur ursprünglichen Studie: [48 Profile, separate Kontrollauszüge, Fehlerproben und OCR](ROBUSTHEIT.md).

## Digitaler Text und Trainingsvielfalt

[Messdaten](../examples/extraction-study/study-v2.json) aus dem unveränderten Archiv examples/extraction-study/dataset.zip. 600 digitale Rechnungen, TF-IDF und logistische Regression pro Ziffer, C = 8, ausgeglichene Klassengewichte. Die Katalogregel sucht eigenständige Zifferntokens im Text und benötigt kein Training. Die Testmengen sind fest. A verwendet eine Ziehung mit Startwert 143 über bekannte Layouts. B hält alle Leistungsübersichten zurück. Aus dem Training entfallen identische Dokumentkennungen, identische Texte und alle Ziffernkombinationen des Tests, unabhängig von der Reihenfolge, einschließlich der Wiederholungszahlen. Das ist eine technische Näherung für gleiche Fälle.

Je Startwert 11, 23 und 47 enthalten beide großen Stichproben dieselben 24 einfachen Beispiele. Einfach schließt Eingriffe mit Material aus. Gemischt zieht die übrigen 216 aus dem gesamten zulässigen Pool. Die Einzeldatei enthält Kennungen, Klassenkombinationen, Teilgruppen nach Layout und Fachrichtung und Versionsstände.

|Test|Training|Mikro-F1 ± SD|Makro-F1|Exakte Menge|Mikro-F1 Eingriffe|
|---|---|---:|---:|---:|---:|
|A, 150|24 klein|0,4861 ± 0,0681|0,2329|0,0578|0,1382|
|A|240 einfach|0,7907 ± 0,0043|0,5835|0,4778|0,1978|
|A|240 gemischt|0,8772 ± 0,0072|0,7847|0,4733|0,8043|
|A|Katalog|0,8917|0,9640|0,2867|0,9535|
|B, 200|24 klein|0,5472 ± 0,0248|0,2746|0,0850|0,1969|
|B|240 einfach|0,7848 ± 0,0124|0,5959|0,4600|0,1969|
|B|240 gemischt|0,8773 ± 0,0023|0,8121|0,4817|0,8013|
|B|Katalog|0,8869|0,9635|0,2500|0,9542|

Gemischtes Training verbessert den Mikro-F1 gegenüber gleich großem einfachem Training, besonders bei Eingriffen. In A sinkt die Quote exakt richtiger Mengen leicht. Der Katalog führt beim Mikro-F1 in beiden Tests, macht aber häufiger mindestens einen Fehler pro Dokument. Der Versuch misst Ziffernklassifikation aus digitalem Text. Test C und eine unabhängige Studie zu KI-generierten Trainingsdaten stehen aus.

## Besuchsplanung

[12 Aufgaben und Ergebnisse](../examples/university/benchmark.json). Zwei Teilserien mit den Aufgaben 1–5 und 6–12, jeweils Seed 42. Ollama qwen2.5:3b, Revision 357c53fb659c, Temperatur 0,2, Kontext 4096. Für jede Methode dieselbe Eingabe mit unabhängigen Sollbedingungen. Drei gemeinsame korrekte Ablehnungen betreffen Dermatologie, ungefähre Menge und falsche Summe. Die Zeit der Vorprüfung ist enthalten.

|Messung|Regelbasiert|KI-gestützt|
|---|---:|---:|
|Auftrag erfüllt einschließlich Ablehnungen|12/12|9/12|
|Gültiger Plan und erfolgreicher Export|9/9|6/9|
|Kein gültiger Plan|0/9|3/9|
|Erzeugte Rechnungen|66|42|
|Planung insgesamt|0,030 s|390,619 s|
|Erzeugung und Prüfung insgesamt|2,256 s|1,109 s|
|Aufrufe / zusätzliche Versuche|0 / 0|14 / 5|

Fall 6 hatte einen Anbieterfehler, Fälle 10 und 11 scheiterten an der Prüfung. 10 115 gemeldete Token über Aufträge mit vollständigen Tokenangaben, keine vollständige Summe oder Kostenermittlung. Die Exportzeiten betreffen unterschiedliche Dokumentzahlen. Für die sechs beidseitig erzeugten Aufträge mit je insgesamt 42 Dokumenten summierten sich die pro Auftrag unterschiedlichen Strukturen auf 42 gegenüber 36, die Kombinationen auf 42 gegenüber 36, die Ziffern auf 51 gegenüber 35 und die Szenarien auf 31 gegenüber 35. Über Aufträge hinweg sind Wiederholungen möglich. Mehr Anlässe in diesen Teilmengen belegen keine allgemeine Überlegenheit der KI.

## Durchsatz unter Windows

[Einzelmessungen](../examples/university/performance.json) in getrennten Python-Prozessen, Seed 42, vier gleich verteilte Fachrichtungen, sechs Layouts, digital, ohne KI. Die Zeit umfasst Datenerzeugung, Dateien und Audit nach dem Laden des Katalogs. Speicher ist das maximale Working Set des Prozesses. Die Last anderer Anwendungen war nicht kontrolliert.

|Geprüfte Dokumente|Sekunden|MiB|Strukturen|Ziffern|Profile|
|---:|---:|---:|---:|---:|---:|
|10|0,40|88,79|10|18|7|
|100|2,86|91,65|100|37|41|
|1000|27,57|104,55|1000|37|48|
|3000|115,55|121,13|3000|37|48|

Im größten Lauf bleiben beim Ignorieren der Besuchsreihenfolge 1968 Kombinationen. Unterschiedliche Abläufe sind keine 3000 unabhängigen Krankheiten. Die Werte sind keine Garantie für andere Rechner oder Scanläufe.

## Extraktion

Der interne [Tabellenparser](../examples/university/evaluation.json) lieferte auf den zehn vorbereiteten PDF-Dateien zehn exakte Rechnungen nach der [Messdefinition](EVALUATION.md). Der Parser wird auch zur Exportprüfung verwendet. Dies ist ein Funktionstest. Die erste lokale Qwen-Probe vor Verschärfung des Antwortschemas ergab [keine gültige Antwort](../examples/university/qwen-extraction.json) nach zwei Aufrufen.

Im [anschließenden Versuch](../examples/university/qwen-batch.json) mit den ersten fünf Hochschulbelegen, PDF-Text und Qwen2.5:3B (Seed 42) waren zwei Antworten auswertbar. Drei Ausgaben blieben ungültig. Neun Aufrufe dauerten zusammen einschließlich Verarbeitung 263,882 Sekunden. Nur eine von fünf Rechnungen war vollständig richtig. Bei den zwei auswertbaren Antworten trafen alle acht Ziffern zu, aber nur drei von acht Zeilen waren exakt. Fünf Leistungsdaten waren falsch. Das bedingte Ziffern-F1 von 1,0 allein würde den Eindruck stark verzerren.
