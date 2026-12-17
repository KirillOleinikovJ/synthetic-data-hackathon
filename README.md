# Synthetic Data Studio

Synthetische medizinische Rechnungsdaten für Training, Test und Evaluation

Das Studio erzeugt digitale Rechnungen mit passenden JSON-Referenzen. Python prüft die geplanten Leistungen, berechnet die Beträge und erstellt beide Dateien aus demselben Datensatz. Ein Sprachmodell kann die Besuchsfolgen planen. Für die erste Demonstration genügt die regelbasierte Generierung.

## Installation unter Windows

Git und Python installieren. In PowerShell im gewünschten Arbeitsverzeichnis ausführen, sobald der Zweig auf GitHub verfügbar ist.

```powershell
git clone --branch codex/german-ui-redesign https://github.com/KirillOleinikovJ/synthetic-data-hackathon.git
cd synthetic-data-hackathon
```

Bei einer vorhandenen lokalen Arbeitskopie direkt den Ordner mit `app.py` öffnen. Ein Doppelklick auf `start_studio.bat` erstellt bei Bedarf die virtuelle Umgebung, installiert die Abhängigkeiten und startet Streamlit. Alternativ in PowerShell ausführen.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Im Browser [localhost:8501](http://localhost:8501) oder die im Terminal angezeigte Adresse öffnen. Zum Beenden im Terminal Strg+C drücken. Ab dem zweiten Start genügt die letzte Zeile. Bei belegtem Port hilft der Zusatz `--server.port 8764`.

### PyCharm

1. Den Projektordner mit `app.py` öffnen. Unter **Settings → Python Interpreter** die Datei `.venv\Scripts\python.exe` auswählen.
2. Unter **Run → Edit Configurations** eine Python-Konfiguration anlegen. Als Modul `streamlit`, als Parameter `run app.py` und als Arbeitsverzeichnis den Projektordner setzen.
3. Die Konfiguration starten. Im Terminal mit aktivierter Umgebung funktionieren auch die beiden Standardbefehle.

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Erste Demonstration

1. **Datensatz erstellen → Regelbasierte Generierung** öffnen. Für einen kurzen Probelauf 24 Rechnungen und alle vier Fachrichtungen wählen.
2. **Gleichmäßig verteilen** ergibt sechs Rechnungen je Fachrichtung. Restmengen gehen in der Reihenfolge der Auswahl an die ersten Fachrichtungen. Bei **Individuelle Verteilung** muss die Summe genau stimmen.
3. **Generierungsplan erstellen** anklicken. Anzahl, GOÄ-Ziffern, Besuchsfolgen und Layouts prüfen. Bei Änderungen der Eingaben verfällt der Plan.
4. **Datensatz generieren** bestätigen. Erst jetzt entstehen die Dateien. Nach der Prüfung **Ergebnisse analysieren** öffnen.
5. Unter **Rechnungen** nach einer Ziffer suchen, das PDF mit den Einzelpositionen vergleichen und die JSON-Referenz aufklappen. Unter **Downloads** befinden sich Archiv, Bericht, Dateiverzeichnis und Plan.

Für komplexe Fälle nur **Augenheilkunde** auswählen. Unter **Erweiterte Einstellungen** die Option **Fallprofile mit Eingriffen** und einen Zeitraum von mindestens 21 Tagen wählen. Dort lassen sich auch Alter, Layouts, Besuchszahl und Zufallsstartwert ändern. Einen heruntergeladenen Plan über **Gespeicherten Generierungsplan laden** erneut prüfen und ausführen. Vollständige Pläne enthalten ihre eigenen Einstellungen. Für ältere Teilpläne die ursprünglichen Einstellungen aus dem Bericht übernehmen.

**Einstellungen** enthält die Fallbibliothek, die GOÄ-Suche, Patientenkohorten, Patientenverläufe, exakte Leistungszahlen, Spezialprofile, Archivprüfung und Wiederholung von Leistungsplänen.

## KI-Anbieter

### Ollama auf dem eigenen Rechner

[Ollama für Windows](https://ollama.com/download/windows) installieren und starten. In einem Terminal ausführen.

```powershell
ollama pull qwen2.5:3b
ollama list
```

Falls der Dienst nicht läuft, `ollama serve` in einem separaten Terminal starten. Unter **KI-gestützte Generierung → Lokales KI-Modell (Ollama)** ein lokal installiertes Modell auswählen. Das Studio fragt den Dienst unter `127.0.0.1:11434` ab. Ein kurzer Beispielauftrag ist

> Erstelle 3 Rechnungen, 2 Kardiologie und 1 Pneumologie, mit 2 bis 3 Besuchen.

**Angaben übernehmen** anklicken und die erkannten Vorgaben prüfen. Bei fehlender eindeutiger Fachrichtung kann das Modell eine Zuordnung vorschlagen. Freitext wird nur teilweise automatisch erkannt. Weitere Wünsche im Plan prüfen. Pro Aufruf werden höchstens drei Rechnungen einer Fachrichtung geplant. Bei großen Mengen kann die KI-Planung lange dauern. Bestätigen verwendet den geprüften Plan ohne erneute Anfrage. Bei Ausfall des Anbieters erfolgt kein automatischer Wechsel. Der gespeicherte Qwen-Plan unter **Erweiterte Einstellungen** lässt sich auch offline laden.

### Google Gemini und weitere Anbieter

Den Schlüssel unter **Einstellungen → KI-Anbieter** für die Sitzung eingeben oder `GEMINI_API_KEY` in der lokalen Datei `.env` im Projektordner hinterlegen. Optional mit `GEMINI_MODEL` eine freigeschaltete Modell-ID wählen. Nach Änderungen an der Datei die Anwendung neu starten. Unter **Datensatz erstellen → KI-gestützte Generierung** den Anbieter **Google Gemini** wählen.

Für eine OpenAI-kompatible API `OPENAI_API_KEY`, `OPENAI_MODEL` und bei Bedarf `OPENAI_BASE_URL` setzen. Externe Anbieter erhalten den Auftrag und relevante Kataloginformationen. Es können Kosten entstehen. Keine echten Patientendaten eingeben und Schlüssel niemals ins Repository übernehmen.

## Ergebnisse und Grenzen

Unter `output/training-…` liegen PDF und JSON in `pairs/`, das Archiv `invoices.zip`, das Dateiverzeichnis `manifest.jsonl`, der Plan und der Bericht. Im Bereich **Validierung** lassen sich die Dateien erneut prüfen. Bei aktuellen Datensätzen prüft das Studio unter anderem die gedruckten Positionen, Beträge, Zuordnungen und Prüfsummen. Ein Strich steht für einen fehlenden Messwert. Warnungen zur Abdeckung getrennt von Dateifehlern beurteilen.

Verschiedene PDF-Prüfsummen können allein durch andere Namen entstehen. Für strukturelle Vielfalt zählen Fachrichtung und geordnete Ziffernfolgen je Besuch. Die technische Prüfung umfasst den implementierten Ausschnitt der GOÄ. Sie belegt weder vollständige medizinische oder rechtliche Korrektheit noch eine Verbesserung eines trainierten Modells. Die experimentellen Fachrichtungen haben eingeschränkte Prüfungen. Die PDFs enthalten digitalen Text. Eine OCR für Scans ist nicht enthalten.

## Modellbewertung

**Modellbewertung → Qwen-Beispiel → Bewertung starten** wertet eine gespeicherte Vorhersage erneut aus. Es findet kein Live-Aufruf statt. Für eigene Ergebnisse einen gespeicherten Datensatz wählen oder JSON-Referenzen hochladen. Modellvorhersagen im Format von [prediction.json](examples/line_evaluation/prediction.json) importieren und die Bewertung starten.

Precision misst den Anteil zutreffender erkannter Ziffern, Recall den Anteil gefundener Referenzziffern. Der F1-Score verbindet beide Werte. Für eine vollständig richtige Position müssen zusätzlich Datum, Anzahl, Faktor und Betrag stimmen. Wiederholungen zählen einzeln. Die Betragstoleranz ist standardmäßig null. Fehlende, zusätzliche und fehlerhafte Positionen filtern, exportieren und Bewertungen für den späteren Vergleich speichern.

## Tests und technische Dokumentation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m invoice_gen.line_evaluation --reference examples/line_evaluation/invoice.json --prediction examples/line_evaluation/prediction.json --amount-tolerance 0 --output report-lines.json
```

Die separate Extraktionsstudie untersucht die Erkennung von Ziffern aus PDF-Text. Zum Wiederholen einen leeren Zielordner verwenden.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-evaluation.txt
Expand-Archive examples/extraction-study/dataset.zip -DestinationPath output/study-input
.\.venv\Scripts\python.exe scripts/evaluate_extraction.py output/study-input output/repeated-study.json
```

Die [archivierte technische Referenz](docs/technical-reference.md) enthält weitere CLI-Beispiele, Tarifquellen, Studien und Hinweise zur Erweiterung. Die dort beschriebenen früheren Bildschirmabläufe sind überholt.
