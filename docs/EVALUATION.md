# Auswertung und Nenner

## Datenqualität

N bezeichnet die Anzahl der Rechnungen im ausgewählten Bericht. Die Validierungsquote ist (N minus Anzahl verschiedener fehlerhafter Rechnungsnummern) / N nach einem vollständigen Prüflauf. Bei globalen Fehlern ohne Zuordnung oder fehlender Prüfung bleibt sie offen. Sie sagt nichts über verworfene Versuche vor dem Export aus.

- PDF-Dubletten zählen N minus Anzahl verschiedener gespeicherter PDF-Prüfsummen. Eine geänderte Nummer genügt für einen anderen Hash.
- Strukturwiederholungen zählen N minus Anzahl unterschiedlicher Kombinationen aus Fachrichtung und geordneten Ziffern pro Besuch. Die zusätzliche Kennzahl für Leistungskombinationen sortiert alle Ziffern je Rechnung und behält Wiederholungen bei.
- Anlasskonzentration ist die Häufigkeit des häufigsten erfassten Anlasses geteilt durch N. Szenarien zählen unterschiedliche Anlasskennungen, bei älteren Daten ersatzweise Fallprofile.
- Kataloganteil ist die Zahl der verwendeten Ziffern aus den geprüften Diagnose- und Eingriffsprofilen geteilt durch 50. Bei experimentellen Rechnungen sind weitere Ziffern möglich. Die Anzahl mit Zeilenprüfung weist den Umfang der digitalen Prüfung aus.
- Häufigkeiten sind absolute Werte. Beim Vergleich mit freigegebenen aggregierten JSON-Daten wie `{"Kardiologie":30,"Pneumologie":20}` wird jede Seite durch ihre eigene Summe geteilt.

## Automatische Extraktion

Die Live-Auswertung zieht N Belege ohne Zurücklegen mit Startwert 42. Ältere gespeicherte Läufe verwendeten die ersten N Einträge. Dadurch können Fachrichtungen ungleich vertreten sein. Ausgaben werden nach jedem Versuch unter output/extractions gesichert. Mit denselben Optionen fortsetzen. Ein Stopp wirkt zwischen Dokumenten. Lokale Modellaufrufe haben ein Zeitlimit von 120 Sekunden, bei ungültiger Struktur ist ein zweiter Versuch möglich.

Erfolgsquote = auswertbare Antworten / versuchte Dokumente. Ungültige Ausgabe oder fehlender Text wird ebenfalls durch alle Versuche geteilt. Dienst- und Lesefehler separat beachten. Die übrigen Metriken beziehen sich ausschließlich auf auswertbare Antworten. Das ist eine bedingte Bewertung.

- TP ist die Summe der kleineren Häufigkeit je Ziffer und Rechnung in Referenz und Vorhersage. Präzision = TP / vorhergesagte Positionen, Trefferquote = TP / Referenzpositionen, Mikro-F1 = 2 TP / (vorhergesagte + erwartete Positionen). Bei leerem Nenner fehlt der Wert.
- Exakte Menge ignoriert Wiederholungen. Die Zeilenprüfung erhält sie. Dynamische Programmierung in line_evaluation.align ordnet beide Folgen unter Beibehaltung der Reihenfolge zu. Lücken zählen als zusätzliche oder fehlende Positionen und als Fehler für alle Felder.
- Positions- und Feldgenauigkeit teilen korrekte Zeilen bzw. Felder durch alle ausgerichteten Zeilen einschließlich Lücken. Datum und Dezimalwerte werden normalisiert, Beträge ohne Toleranz geprüft. Exakte Rechnungen verlangen korrekte Nummer, Endsumme und alle fünf Felder jeder Leistungszeile. Einzelne Auslagen werden nicht bewertet.
- Nummer, Gesamtbetrag, exakte Rechnung und exakte Menge teilen Treffer durch auswertbare Rechnungen. Komplex bedeutet in dieser Gruppierung mindestens vier Zeilen oder Auslagen. Die Generierung verwendet eigene Besuchsvorgaben.

## Planung und Lernen

Beim Planvergleich zählen richtige Ablehnungen zur Auftragserfüllung über alle Anfragen. Plan- und Exportquoten teilen durch zugelassene Aufträge. Ein Dienstfehler liefert keinen gültigen Plan. Die Ausgabezeit umfasst Erzeugung und Prüfung.

Die Lernstudie bewertet die Menge der Ziffern je Dokument einmalig je Klasse. Mikro-F1 aggregiert über alle Dokumente und Klassen. Makro-F1 mittelt die F1-Werte der im Test vertretenen Klassen. Exakte Menge zählt vollständig richtige Dokumente geteilt durch Testgröße. Die Streuung ist die Stichprobenstandardabweichung über drei Trainingsziehungen bei festem Test. Details stehen in [Ergebnisse](EXPERIMENT_RESULTS.md).
