# Modellevaluation

## Drei Wege

Unter **Qualität & Evaluation → Modellevaluation** einen Datensatz wählen. Gespeicherte Beispiele haben eigene Quellen. **Qwen · Einzelbeleg** prüft genau eine gespeicherte Vorhersage. **Modellantworten importieren** vergleicht eigene JSON-Antworten mit Referenzen. **Live-Evaluation** liest die ausgewählten Dokumente neu. Vor einem externen Aufruf ist die Übermittlung ausdrücklich zu bestätigen. Nur freigegebene synthetische Dokumente verwenden. Schlüssel gehören in die lokale Umgebung.

Die Tabellenregeln kennen die Layouts. Der Hybrid lässt das Modell die Ziffernspalte bestimmen, Python liest den Inhalt. Bei vollständiger Textextraktion durch ein Sprachmodell erhält dieses nur Dokumenttext und Aufgabenbeschreibung mit Schema. Für OCR wird zunächst lokal Text erkannt. Referenzdaten bleiben beim Prüfer. Eine ungültige strukturierte Ausgabe kann einen zweiten Versuch auslösen. Abbruch wirkt zwischen Dokumenten. Fortsetzen erfordert dieselbe Konfiguration. Ergebnisse liegen in `output/extractions`. JSON enthält Details, CSV den Status je Versuch.

## Wie lesen?

Standardumfang sind Rechnungsnummer, Gesamtsumme und geordnete Positionen mit Datum, Ziffer, Menge, Faktor und Betrag. Optionale Zusatzfelder umfassen Datum, Zahlungsziel, Name, Geburtsdatum, Anlass, Fach und Auslagen. Die Betragstoleranz ist absolut in Euro. Exakte Rechnungen zählen nur bei Übereinstimmung im gesamten gewählten Umfang. Der Hauptnenner enthält auch fehlgeschlagene Versuche. Detailquoten beziehen sich auf auswertbare Antworten.

Die monotone Zuordnung bestraft fehlende und zusätzliche Zeilen. Eine Ziffernmenge ignoriert Wiederholungen, eine Multimenge zählt sie mit. Reihenfolge verlangt zusätzlich die richtige Position. Präzision ist TP/(TP+FP), Trefferquote TP/(TP+FN), Mikro-F1 ist 2TP/(2TP+FP+FN) über alle Vorkommen. Gruppen mit wenigen Belegen eignen sich zur Fehlersuche. Für direkte Vergleiche müssen Manifest, Auswahl, Prüfumfang, Toleranz, Eingabeart, Promptversion und Aufrufgrenzen übereinstimmen.

**Einfache Vergleichswerte** hält ein Viertel der unterschiedlichen Ziffernmultimengen zurück, mindestens eine Gruppe. Identische Patienten bleiben aus dem Training. Häufigster Wert für Datum, Faktor und Menge stammt aus dem Training. Die Live-Analyse entfernt die gesamte ausgewählte Stichprobe samt gleichen Patienten und Ziffernmultimengen aus der Kalibrierung. Sie vergleicht nur erfolgreich zugeordnete Zeilen. Makro-Trefferquote ist das ungewichtete Mittel der klassenspezifischen Trefferquoten. Selten bedeutet höchstens zwei Kalibrierungsbeispiele. Ausfälle und Zuordnungsfehler sind im Hauptbericht sichtbar.

## Reale lokale Messung

[Ollama, Qwen2.5:3B](../examples/quality-v2/live.json), fünf identische digitale Testbelege aus der ausgewogenen 600er-Auswahl, Startwert 42, Standardumfang. Der Hybrid hatte drei vollständig richtige, einen abweichenden und einen nicht auswertbaren Beleg in 17,06 s. Das Sprachmodell allein lieferte eine abweichende Antwort, drei ungültige Ausgaben und einen Verbindungs- oder Zeitfehler in 356,15 s. Vier bzw. acht Modellaufrufe. Für den Hybrid war die Menge auf allen 14 zugeordneten Positionen eins. Das trifft auch ein konstanter Tipp. Die Stichprobe erlaubt keine allgemeine Rangfolge.

[Planungsversuch](../examples/quality-v2/planning.json) mit fünf Kardiologiebelegen und einem Besuch pro Beleg. Beide Methoden erfüllten die geprüften Vorgaben. Die Regeln benötigten 0,011 s Planung, Qwen 13,87 s mit einem Aufruf. Es entstanden fünf bzw. vier Abläufe. Keine belastbare Aussage über fremde Modellversionen oder Kosten.

## Trainingsexperiment

Ziel ist die Ziffernmenge aus dem eingebetteten PDF-Text. Die Testgruppe nutzt das Layout `statement`. Identische Texte, gleiche Patienten und gleiche Ziffernmultimengen werden aus dem Trainingspool ausgeschlossen. Wort-TF-IDF wird pro Trainingsarm angepasst. Logistische Regression je Klasse, C=8, ausgeglichene Klassengewichte. Startwerte 11, 23 und 47. Jeweils 24 einfache Beispiele und zwei gleich große größere Gruppen mit bis zu 240 Belegen. Die Katalogsuche vergleicht numerische Tokens mit dem Katalog. Sie benötigt kein Training.

|Methode|Mikro-F1 Archiv, 200 Testbelege|Mikro-F1 neu, 100 Testbelege|Exakte Menge neu|
|---|---:|---:|---:|
|Klein|0,5472|0,5358|5,67 %|
|Nur einfach|0,7848|0,7438|44,00 %|
|Gemischt|0,8773|0,8366|41,67 %|
|Katalogsuche|0,8869|0,8761|17,00 %|

[Wiederholung des Archivs](../examples/quality-v2/replication.json) und [neue Studie](../examples/quality-v2/bench-ml.json). Im neuen Versuch verbessert die Mischung den Mikro-F1 gegenüber der einfachen Kontrolle um 0,0928. Bei exakten Mengen verliert sie 2,33 Prozentpunkte. Für Layouttransfer sind die beiden Testmengen unterschiedlich zusammengesetzt. Zwischen Archiv und neuer Studie ist kein kausaler Vergleich zulässig. Keine unabhängige Prüfung an eingehenden Versicherungsbelegen.
