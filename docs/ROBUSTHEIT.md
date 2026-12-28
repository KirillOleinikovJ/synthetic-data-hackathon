# Wie belastbar sind die Ergebnisse?

## Was bedeutet „100 von 100“?

Die technische Prüfung zählt ausgegebene Belege ohne gemeldeten Fehler. Abgebrochene Läufe und medizinische Fachurteile sind darin nicht enthalten. Die gespeicherten alten Prüfungen ändern sich bei einem Softwareupdate nicht. Im Bereich Meine Datensätze → Validierung erneut prüfen.

|Merkmal|100 Rechnungen|3000 Rechnungen|
|---|---:|---:|
|Fachrichtung mit geordneten Besuchsfolgen|100|3000|
|Ziffernkombinationen mit Wiederholungen, ohne Reihenfolge|99|1968|
|Leistungssets ohne Beratung 1, Reihenfolge und Wiederholung|76|814|
|Belege, deren Set nur einmal vorkommt|60|542|
|Belege, deren Set mehrfach vorkommt|40|2458|
|Weitere Exemplare nach dem ersten pro Set|24|2186|
|Muster der Positionsanzahlen je Besuch|10|10|

Die häufigste Gruppe im großen Lauf umfasst 102 Belege mit den Ziffern 651, 652 und 653. Die Gruppierung ignoriert Patientendaten, Preise und Layout. Für eine Studie zu Wiederholungen wären gerade diese Unterschiede wichtig. Niemals pauschal alle mehrfachen Sets löschen. Für Lernversuche ganze Gruppen einer Seite des Splits zuweisen.

## Manipulationstest

[Vorher](../examples/university/challenge-before.json) und [nachher](../examples/university/challenge.json) beziehen sich nur auf inspect_pair. Hundert Belege, je sechs einzeln veränderte JSON-Kopien und neu berechnete Prüfsummen. Vorher fand der Paarvergleich die Abweichungen bei Endsumme, Datum und Ziffer. Name, Anlass und Zahlungsziel wurden übersehen. Jetzt wurden alle 600 Änderungen gemeldet und keine der 100 unveränderten Kontrollen beanstandet. Die separate Profilprüfung konnte auch zuvor bestimmte falsche Anlässe erkennen. Die neue Textprüfung sucht zusätzlich das Geburtsdatum. Sie prüft das Vorkommen der Werte, nicht jede typografische Zuordnung. Kein Anspruch auf vollständige Fehlererkennung.

## Mehr Profile und andere Dokumente

[Studie](../examples/university/profiles.json) mit 3000 digitalen Studio-Rechnungen. 500 Belege im Layout Behandlungsverlauf bilden den festen Test. Zusätzlich zwölf manuell definierte Ziffernfolgen auf separat mit ReportLab erstellten Leistungsauszügen. Die Auszüge stammen aus diesem Projekt, enthalten keine echten Abrechnungen und sind keine unabhängige externe Stichprobe. Kein Patientendatensatz ging an Dritte.

Gleiche Trainingsgröße je Lauf (vier Fachrichtungen mit jeweils 100 Belegen). Eng wählt die häufigsten Profile zuerst. Breit zieht pro Profil mindestens einen Beleg und füllt zufällig auf. Startwerte 11, 23 und 47. Identische Texte und ungeordnete Mehrfachmengen der Ziffern beider Tests werden aus dem Training entfernt. TF-IDF und logistische Regression wie in der früheren Studie. Die Profile verändern auch die Klassenverteilung. Die Ziehungen können sich stark überschneiden. Der Vergleich liefert keine kausale Schätzung der Wirkung eines einzelnen Profils.

|Test|9 Profile Mikro-F1|48 Profile Mikro-F1|Katalog|
|---|---:|---:|---:|
|500 Studio-PDF|0,9292 ± 0,0013|0,9504 ± 0,0077|0,8642|
|12 Auszüge|0,2299 ± 0,0682|0,1590 ± 0,0363|0,8750|

Ganze Ziffernmengen auf dem Studio-Test waren im Mittel bei 51,9 % bzw. 67,9 % richtig. Auf den Auszügen erreichten beide Lernverfahren null exakte Mengen. Der Katalog traf vier von zwölf. Die Auszüge enthalten absichtlich weniger Kontext. Unterschiede können auch aus fehlenden Leistungsbeschreibungen entstehen.

## Extraktion und OCR

Die erste Kennzahl unter Modellbewertung zählt vollständig richtige Dokumente geteilt durch alle Versuche einschließlich ungültiger Antworten. Die Detailkennzahlen gelten nur für auswertbare Antworten. Die Live-Auswahl verwendet eine feste Zufallsstichprobe (Seed 42) ohne Zurücklegen. Historische Vergleiche nutzten die ersten N Dateien.

- Reines Qwen2.5:3B erkannte eine von fünf Rechnungen vollständig. Der Zwischenversuch mit Ziffernfolge durch Qwen und Tabellenregeln für die übrigen Felder traf zwei derselben fünf und fünf von zehn insgesamt. Die aktuelle Hybridmethode lässt Qwen nur zwischen zwei Spaltenüberschriften entscheiden. Python liest die Tabellenwerte. Zehn bekannte Demo-PDF waren vollständig richtig. Das Modell hat keine Rechnung selbstständig rekonstruiert.
- [Zusatztest](../examples/university/column-test.json) auf 100 zufälligen Belegen aus dem 3000er-Lauf, Seed 143. Die Tabellenregeln alleine und die Spaltenwahl trafen jeweils alle 100. Die Regeln brauchten 0,947 Sekunden, der Hybrid 8,320 Sekunden inklusive fünf Modellaufrufen. Nur das Messskript speichert die Spaltenwahl je Überschriftenpaar zwischen. Beide Methoden sind auf Studio-Tabellen zugeschnitten.
- [Tesseract.js 6.0.1](../examples/university/ocr.json) mit deutschem Sprachpaket. Sechs Originale in je drei Stufen, keine versteckte Textebene. Nummer und beschriftete Endsumme wurden bei leichter Beeinträchtigung und Scan jeweils sechsmal erkannt. Bei starker Beeinträchtigung gelangen drei Nummern und fünf Beträge. Die Messung schließt die Suche nach der Beschriftung ein. Im [Einzeltest OCR plus Qwen](../examples/university/ocr-qwen.json) stimmten Nummer und Summe, aber keine der drei Zeilen vollständig. Es gibt keine belastbare Schätzung der OCR-Leistung an realen Belegen.

## Wiederholen unter Windows

Im Projektordner mit aktivierter virtueller Umgebung, Node.js, Poppler im Suchpfad und lokalem Ollama mit qwen2.5:3b. Die Skripte ersetzen die jeweiligen Ergebnisdateien. Historische Zwischenstände bleiben archiviert.

```powershell
python -m pip install -r requirements-evaluation.txt
npm.cmd install --prefix output/ocr --ignore-scripts tesseract.js@6.0.1 '@tesseract.js-data/deu@1.0.0'
python -m scripts.measure_demo 100
python -m scripts.measure_demo 3000
# Jeweils den ausgegebenen Ordnernamen einsetzen
python -m scripts.audit_challenge output/<100er-Lauf>
python -m scripts.profile_study output/<3000er-Lauf>
python -m scripts.column_trial output/<3000er-Lauf>
python -m scripts.scan_check
```

Die 48 Profile sind fachlich offen. Datenqualität → Medizinische Fachprüfung vorbereiten exportiert eine CSV mit Beispielen. Bisher erlaubt jedes Profil sämtliche diagnostischen Folgeziffern derselben Fachrichtung. Der Zusammenhang zwischen Anlass und Folgeuntersuchung braucht daher externe Prüfung. Kein automatischer Prüfbericht ersetzt diese Freigabe.
