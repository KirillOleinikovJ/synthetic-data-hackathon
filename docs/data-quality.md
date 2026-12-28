# Datenqualität im Studio

Die Leitfrage lautet, ob die Daten für eine konkrete Lernaufgabe brauchbar sind. Für das Erkennen von Datumsfeldern zählt die Streuung der Daten. Für Tabellenextraktion sind Wiederholungen, Seitenwechsel und Zeilenreihenfolge wichtig. Bei Bilddaten muss zusätzlich die Lesbarkeit geprüft werden.

## Datenweg

Die Oberfläche in `invoice_gen/request_ui.py` trennt erkannte Textvorgaben von der bestätigten Konfiguration. Der Plan stammt aus Regeln, einer gespeicherten Datei oder einer optionalen Modellanfrage. `training.py` erzeugt synthetische Rechnungen mit festem Startwert, `render_jobs.py` rendert PDF und JSON, `batch_review.py` prüft die gespeicherten Dateien. Erst danach wird der Lauf unter `output/training-…` freigegeben. Bei Änderungen erneut prüfen.

`analytics.py` liest die JSON-Referenzen mit Prüfsummen aus dem Manifest. `assessment.py` vergleicht Anforderungen, Plan und Ergebnis. Die Differenz ist Ist minus Soll, die Differenz in Prozentpunkten ist 100 × (Istanteil − Sollanteil). Exakte Quoten, Grenzen, Wahrscheinlichkeiten und Ziele haben unterschiedliche Bedeutung. Freitext außerhalb erkannter Felder bleibt offen. Der Nenner der erfüllten Vorgaben enthält nur bewertete Zeilen.

## Was wird gezählt?

- Katalogabdeckung ist die Größe der Schnittmenge aus verwendeten und nach Plan wählbaren Ziffern geteilt durch die Anzahl wählbarer Ziffern. Für Profile gilt dieselbe Regel. Bei unbekannter Grundmenge gibt es keine Quote.
- Der Ablauf berücksichtigt Fach, Reihenfolge und Besuchsgrenzen. Die Kombination zählt Wiederholungen ohne Ordnung. Das Set lässt Wiederholungen und Beratung 1 weg. Ein Beleg mit geteiltem Set zählt auch dann, wenn er zuerst vorkam. Zusätzliche Kopien sind dagegen N minus Zahl der Gruppen.
- Der engere Inhaltsvergleich berücksichtigt auch Anlass, Layout, Mengen, Faktoren, Zeilenbeträge und Material. Er ignoriert Stammdaten und Termine. Gleiche PDF-Prüfsummen messen Bytegleichheit.
- Häufigster Anteil und Top 5 sind die relativen Häufigkeiten der größten bzw. fünf größten Gruppen. Selten bedeutet ein oder zwei Beobachtungen. Fehlend ist der Anteil leerer oder fehlender Werte. Verteilungsmaße schließen diese Werte aus.
- Gleichmäßigkeit ist die normierte Shannon-Entropie −Σ pᵢ ln(pᵢ) / ln(k) für k beobachtete Werte. Bei einem Wert gilt 0, bei leerer Eingabe fehlt der Wert. Für Zahlen werden Mittel, Populationsstandardabweichung, Quartile, Median und Grenzen berichtet. Beträge in der Statistik sind beschreibend. Die Abrechnung verwendet Dezimalzahlen.
- Für eine Kontingenztafel mit r Zeilen, k Spalten und n Paaren ist das korrigierte Cramérs V die Wurzel aus max(0, χ²/n − (r−1)(k−1)/(n−1)) geteilt **innerhalb der Wurzel** durch min(r−1−(r−1)²/(n−1), k−1−(k−1)²/(n−1)). Unter 30 Paaren, bei konstanten Daten, erwarteten Häufigkeiten unter eins oder mehr als 20 % unter fünf entfällt der Wert. Ab 0,4 gibt es einen Hinweis. Zusammenhang erklärt keine Ursache.
- Ein häufigster Anteil ab 70 % bei mindestens fünf Beobachtungen löst für ausgewählte Felder einen Hinweis aus. Explizit festgelegte Daten werden gekennzeichnet. Die Schwellen sind heuristisch. Positionen und Belege haben verschiedene Nenner.

## Prüfgrenzen

Technische Einzelprüfungen umfassen Pflichtfelder, Chronologie, Rechnungsbeträge, lokale Katalogregeln und Tarifabgleich. Für aktuelle Exporte kommen die gedruckten Kopfdaten, Positionswerte und Profilprüfungen gemäß Bericht hinzu. Archiv, Dateibestand und Manifest zählen je einmal. Fehler, fehlende Nachweise und übersprungene Prüfungen sind getrennt. Das historische Archiv bleibt schreibgeschützt. [Medizinischer Umfang](MEDICAL_COVERAGE.md) und [Grenzen](limitations.md).

## Beobachtete Ergebnisse

|Je 600 Belege|Archiv|Ausgewogen|Ausgewogen mit Ziel 80 %|Grenzfälle|Realitätsnah|
|---|---:|---:|---:|---:|---:|
|Anlässe|4|51|51|51|49|
|Rechnungsdaten|1|62|63|55|69|
|Zahlungsziele|1|71|75|66|81|
|Abläufe|543|543|543|543|411|
|Sets|238|245|274|249|186|
|Belege mit geteiltem Set|485|479|444|477|521|
|Weitere gleiche Inhalte|28|17|20|18|32|

[Berichte mit Konfigurationen und Nachweisen](../examples/quality-v2/audit.json). Alle neuen 600er-Läufe haben je 150 Rechnungen pro Fach und 75 Eingriffsprofile. Das Archiv enthält drei Layouts, die neuen Läufe verwenden sechs. Unterschiede haben mehrere Ursachen. Der Anteil Menge 1 bleibt bei rund 96 %. Material kommt weiterhin nur in der Augenheilkunde vor. Ein Modell kann solche Abhängigkeiten ausnutzen.
