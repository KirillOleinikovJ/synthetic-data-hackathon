**Frühere Oberfläche.** Für die aktuelle Version bitte die [Hochschuldemo](university-demo.md) verwenden.

# Sechs Minuten für die Hochschuldemo

**Vorbereitung.** Windows-Installation laut [README](../README.md) abschließen. Streamlit lokal starten und ein frisches Browserfenster öffnen. Regelbasiert, Digital und Gemischt sind die Voreinstellungen für Erzeugung, Bildqualität und Komplexität. Ein laufendes Sprachmodell ist entbehrlich. Bei wenig Zeit das [geprüfte Archiv](../examples/university/invoices.zip) bereithalten.

|Zeit|Klicks und Beobachtung|
|---|---|
|0:00–0:35|**Startseite → Medizinische Rechnungen** im Auswahlfeld → **Beispiel ausprobieren**. Forschungsfrage stellen. Welche Trainingsdaten helfen einem Modell beim Lesen von Rechnungen?|
|0:35–1:20|**Generierungsplan erstellen**. Drei Kardiologie, drei Pneumologie, zwei HNO und zwei Augenheilkunde zeigen. Besuchsfolgen in der Tabelle erläutern. In **Vorschau** eine Rechnung auswählen und Positionen mit der strukturierten Referenz vergleichen.|
|1:20–2:10|**Datensatz generieren → Ergebnisse analysieren → Rechnungen**. Eine Ziffer suchen, Datum, Faktor und Betrag vergleichen. **Validierung** zeigt die Prüfungen, **Downloads** enthält die Dateien.|
|2:10–3:00|**Qualität & Evaluation → Datenqualität**. Den gerade erzeugten Lauf wählen. **Welche Rechnungen ähneln sich?** öffnen und die Anzahl wiederkehrender Sets zeigen. Dann **Verteilung → Szenarien** und **Layouts** öffnen. Unter **Prüfumfang und Vielfalt** echte Strukturwiederholungen von identischen Dateien unterscheiden. Kurzbericht als PDF sichern.|
|3:00–4:00|**Modellbewertung → Automatische Auswertung → Hochschulbeispiel · 10 Rechnungen → PDF-Text · Tabellenregeln → 5 → Auswertung starten**. Eine Position mit der Referenz vergleichen. Der Parser kennt die Tabellen. **Offline-Beispiel** zeigt das gespeicherte Ergebnis für alle zehn. Dort **Qwen2.5:3B · 5 PDF** wählen und die drei ungültigen Antworten sowie die falschen Datumswerte zeigen.|
|4:00–5:10|**Experimente → Helfen mehr Fallprofile beim Lesen?** öffnen. Bei 500 Rechnungen steigt der Anteil korrekter Ziffernmengen von 51,9 % auf 67,9 %. Bei zwölf separaten Auszügen scheitern beide Modelle. Danach **Frühere Studie mit 600 Rechnungen → Unbekanntes Layout** wählen. Bei gleicher Trainingsgröße steigt Mikro-F1 von 0,7848 auf 0,8773. Der Katalog erreicht 0,8869 und erkennt nur ein Viertel der vollständigen Ziffernmengen exakt. **Generierungsmethoden vergleichen** aufklappen. Die gespeicherten Qwen-Ergebnisse einschließlich Fehlern zeigen.|
|5:10–6:00|**Startseite → Versicherungsschäden → Beispiel ausprobieren → Entwurf erstellen**. Felder und Statusregel zeigen. Abschluss mit den Grenzen der synthetischen Testdaten und dem fehlenden unabhängigen Test.|

## Weitere Versuche

Unter **Datensatz erstellen → Medizinische Rechnungen** den Text ersetzen, **Angaben übernehmen** anklicken, Auswahl kontrollieren und **Generierungsplan erstellen**. Bei widersprüchlicher Auswahl die erweiterten Einstellungen prüfen. Beispiele aus dem Benchmark:

1. 5 Rechnungen Kardiologie mit 1 Besuch
2. 6 Rechnungen Pneumologie mit 2 Besuchen
3. 8 einfache Rechnungen HNO im Layout Praxisrechnung
4. 6 Rechnungen Augenheilkunde mit 3 bis 4 Besuchen
5. 12 Rechnungen: 5 Kardiologie und 7 HNO mit 2 Besuchen im Layout Kurzrechnung

Als Gegenprobe „12 Rechnungen: 2 Kardiologie und 3 Pneumologie“ eingeben. Die Summe wird abgelehnt. Zum Wiederholen **Erweiterte Einstellungen → Gespeicherten Generierungsplan laden** öffnen und [replay.json](../examples/university/replay.json) wählen. Dieser Plan setzt auch den Zeitraum fest.

- **Live-Planung** mit installiertem Ollama über **KI-gestützt → Erweiterte Einstellungen** und das lokale Modell testen. Für vergleichbare Poolplanung **Wiederverwendbare Besuchsfolgen planen** aktivieren. Bei Ablehnung Plan ändern. **Experimente → Generierungsmethoden vergleichen → Kurzvergleich · Kardiologie → Vergleich starten** löst echte Anfragen aus.
- **Scans** über **Erweiterte Einstellungen → Dokumentenqualität → Scan** mit Poppler erzeugen. Archiv der Varianten herunterladen. Beim Test der Varianten hat reines PDF-Textlesen keine Textebene. Der experimentelle OCR-Weg benötigt zusätzlich Tesseract mit Deutsch und Ollama.
- **Weitere Beispiele** über das Auswahlfeld **Eigene Dokumentvorlage** oder über die Kfz- bzw. Mietrechnung starten. Nach **Entwurf erstellen** Regeln kontrollieren, Bestätigung markieren, **Vorschau erstellen → Datensatz generieren → Datensatz öffnen** wählen.
- **Offline bei Ausfall** unter **Datenqualität** das Hochschulbeispiel wählen. Unter **Modellbewertung → Offline-Beispiel** und **Experimente** die als „Gespeichertes Ergebnis“ markierten Werte verwenden. Ohne funktionierenden Server PDF und JSON aus dem Archiv und [Ergebnisse](EXPERIMENT_RESULTS.md) lokal öffnen.
