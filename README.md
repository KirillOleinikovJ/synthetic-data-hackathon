# Synthetic Data Studio

Synthetische Dokumente für Training, Test und Evaluation

Das Studio erzeugt medizinische Rechnungen mit dem bestehenden GOÄ-Modul und weitere Dokumente aus bestätigten Vorlagen. Alle vier mitgelieferten Anwendungsfälle funktionieren lokal ohne API-Schlüssel. Die aktuelle Erweiterung liegt in der lokalen Arbeitskopie. Ein Klon enthält nur die jeweils veröffentlichte Version.

## Wie gut eignet sich der Datensatz für das Training und die Evaluation von KI-Modellen?

**Startseite → Beispiel ausprobieren → Generierungsplan erstellen → Datensatz generieren → Ergebnisse analysieren** erzeugt zehn Rechnungen. Unter **Qualität & Evaluation** den Datensatz wählen. **Übersicht** zeigt die wichtigsten Befunde, **Datenvielfalt** vergleicht Vorgaben und Verteilungen, **Datenqualität** dokumentiert die Prüfungen und **Modellevaluation** misst Extraktion oder startet ein Training.

[Hochschuldemo und Befehle](docs/university-demo.md) · [Strategien](docs/generation-strategies.md) · [Datenqualität](docs/data-quality.md) · [Evaluation](docs/evaluation-methodology.md) · [Laufzeiten](docs/performance-benchmarks.md) · [Grenzen](docs/limitations.md)

Bei 600 neuen ausgewogenen Rechnungen gab es 62 Rechnungsdaten, 51 Fallprofile und 245 unterschiedliche Leistungssets. 479 Belege teilten ihr Set mit mindestens einem anderen Beleg. Für die Ziffernerkennung liefert die gemischte Trainingsauswahl einen höheren Mikro-F1 als die einfache Kontrolle, bei vollständig richtigen Ziffernmengen liegt die einfache Kontrolle vorn. [Messwerte](examples/quality-v2/)

[Architektur](docs/ARCHITECTURE.md) · [Medizinische Abdeckung](docs/MEDICAL_COVERAGE.md) · [OCR und Profilstudie](docs/ROBUSTHEIT.md) · [Offline-Beispiel](examples/university/)

Der lokale Zweig heißt `codex/data-quality-evaluation-performance` und basiert auf `codex/synthetic-invoice-mvp` (1a07fca). In der vorhandenen Arbeitskopie genügt `git switch codex/data-quality-evaluation-performance`. Auf einem anderen Rechner funktioniert der folgende Klon erst nach Veröffentlichung dieses Zweigs.

```powershell
git clone --branch codex/data-quality-evaluation-performance --single-branch https://github.com/KirillOleinikovJ/synthetic-data-hackathon.git
Set-Location synthetic-data-hackathon
```

## Installation unter Windows

Python installieren und in PowerShell den Projektordner mit `app.py` öffnen. Ein Doppelklick auf `start_studio.bat` erstellt bei Bedarf die virtuelle Umgebung, installiert die Abhängigkeiten und startet Streamlit. Alternativ in PowerShell ausführen.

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

## Rundgang

**Startseite** zeigt die Anwendungsfälle und die letzten fünf Berichte. Ein Klick öffnet den gewählten Lauf. Unter **Einstellungen und Spezialwerkzeuge** bleiben die früheren Spezialfunktionen zugänglich.

**Datensatz erstellen** führt durch Beschreibung, Regelprüfung, Vorschau und Bestätigung. Der medizinische Ablauf zeigt beim Planen automatisch bis zu drei echte Vorschauen. Bei anderen Vorlagen zuerst die Felder bestätigen und dann **Vorschau erstellen** wählen. Änderungen am Entwurf erfordern eine neue Bestätigung. Die Vorschau zeigt den Anfang des späteren Datensatzes und deckt nicht zwingend alle Gruppen ab.

**Meine Datensätze** enthält die Gruppen **Medizinische Rechnungen** und **Weitere Dokumente**. Dort Dokumente, Berichte und Downloads öffnen. Alle Dateien bleiben im lokalen Projektordner. Die Datensätze sind für alle Benutzer derselben Serverinstanz sichtbar. Den Server nur lokal betreiben.

**Qualität & Evaluation** zeigt die tatsächlich ausgeführten Prüfungen. Bei der Modellevaluation zwischen medizinischen Positionen und eigenen Dokumenttypen wählen. Fehlende Messwerte und nicht ausgeführte Prüfungen sind gesondert bezeichnet.

## Drei Demonstrationen

### 1. Medizinische Rechnungen

Auf der Startseite **Medizinische Rechnungen** wählen. Folgende Beschreibung einfügen.

> Erstelle 100 Rechnungen: 40 Kardiologie, 35 Pneumologie und 25 Augenheilkunde. Einige Patienten sollen mehrere Behandlungstermine haben.

**Angaben übernehmen → Generierungsplan erstellen** wählen. Die Verteilung, Ziffernfolgen und Beispielbelege prüfen. Mit **Datensatz generieren** bestätigen und **Ergebnisse analysieren** öffnen. Unter **Rechnungen** nach einer Ziffer suchen und die PDF-Positionen mit der Referenz vergleichen. Bei ungleichen Mengen erhalten die ersten Fachrichtungen die Restmengen. Unter **Erweiterte Einstellungen** lassen sich die Mengen individuell angeben.

Für komplexe Fälle nur **Augenheilkunde** auswählen. Unter **Erweiterte Einstellungen** die Option **Fallprofile mit Eingriffen** und einen Zeitraum von mindestens 21 Tagen wählen. Dort lassen sich auch Alter, Layouts, Besuchszahl und Zufallsstartwert ändern. Einen heruntergeladenen Plan über **Gespeicherten Generierungsplan laden** erneut prüfen und ausführen. Vollständige Pläne enthalten ihre eigenen Einstellungen. Für ältere Teilpläne die ursprünglichen Einstellungen aus dem Bericht übernehmen.

**Einstellungen** enthält die Fallbibliothek, die GOÄ-Suche, Patientenkohorten, Patientenverläufe, exakte Leistungszahlen, Spezialprofile, Archivprüfung und Wiederholung von Leistungsplänen.

### 2. Kfz-Rechnungen

**Kfz-Rechnung** wählen. Beispielauftrag in Englisch eingeben.

> Create 20 German car repair invoices with labor charges, spare parts, 19% VAT and different payment terms.

**Entwurf erstellen** anklicken. Werkstatt, Kunden- und Fahrzeugfelder, Arbeitsleistungen, Teile und Zahlungsziele prüfen. Der Steuersatz ist ein veränderbarer Beispielsatz. Das Programm berechnet Menge mal Einzelpreis, summiert netto und rundet die Umsatzsteuer kaufmännisch auf Cent. Bei zwei Positionsgruppen enthält jeder Beleg beide Gruppen. Regeln bestätigen, Vorschau erstellen und generieren. [Vorlage](examples/platform/car/spec.json) und [fünf Beispieldokumente](examples/platform/car/dataset.zip).

### 3. Versicherungsschäden

**Versicherungsschäden** wählen und „Erstelle 200 Versicherungsschäden als CSV und JSON“ eingeben. Im Entwurf wird ein bewilligter Betrag nur für regulierte Schäden erzeugt. Der Anteil bezieht sich auf die Forderung. In der Vorschau und im Export die Statusverteilung kontrollieren. Für offene oder abgelehnte Fälle bleibt das Feld leer. [Vorlage](examples/platform/claims/spec.json) und [Beispieldaten](examples/platform/claims/dataset.zip).

## Eigene Vorlage entwerfen

1. **Eigene Vorlage entwerfen** öffnen, Namen und Beschreibung eingeben. Eine zusätzliche Vorlage ist die [Mietrechnung](examples/platform/rental/spec.json) mit [Beispielarchiv](examples/platform/rental/dataset.zip).
2. Optional ein rein synthetisches Beispiel bis 2 MB hochladen. Unterstützt sind UTF-8-CSV mit Überschrift, JSON-Objekte oder Listen von Objekten und unverschlüsselte Text-PDFs bis zehn Seiten mit Feldnamen am Zeilenanfang und Doppelpunkt. Der lokale Import nutzt nur geeignete Feldnamen, keine Beispielwerte. Vorschläge vor dem Speichern auf sensible Überschriften prüfen. Keine echten personenbezogenen Daten hochladen. Es gibt keine OCR oder Bildanalyse.
3. Ohne KI erkennt das Studio bekannte Vorlagen, einfache Mengen, Formate und ganzzahlige Steuersätze. Weitere Wünsche im Editor konkretisieren. Bei unbekannten Dokumenten dient eine einfache Vorlage als Ausgangspunkt. Für einen KI-Entwurf unter **Erweiterte Einstellungen** die Option **Vorlage mit KI entwerfen** aktivieren. Der Anbieter erhält Name, Beschreibung und Regelwünsche. Die Beispieldatei und erkannte Spalten werden erst lokal mit dem Entwurf zusammengeführt. Bei einem ungültigen Vorschlag erhält das Modell eine Korrekturanforderung, insgesamt höchstens drei Versuche.
4. Über **Entwurf erstellen** die Tabelle öffnen. Beispiel „Lieferliste“ mit den Feldern „Nummer“ (Kennung), „Lieferdatum“ (Datum) und „Zustand“ (Auswahl mit `Offen; Versendet`). Neue Zeilen am Tabellenende hinzufügen. Eine Häufigkeit unter 100 ist eine Wahrscheinlichkeit und keine exakte Quote. Für „Nur wenn“ ein vorheriges Auswahlfeld nennen, für „Gleich“ einen seiner Werte. „Anteil“ nimmt Prozentwerte, „Fällig am“ addiert Tage. „Summe“ und „Produkt“ verwenden zwei vorherige numerische Pflichtfelder. Abhängigkeiten über mehrere Rechenstufen sind eingeschränkt. Beliebige Formeln oder Skripte werden nicht ausgeführt.
5. Die Ausgabeformate und Regeln ausdrücklich bestätigen. **Vorlage lokal speichern** legt eine versionierte Konfiguration in `output/specs` ab. Neue Varianten erhalten einen eigenen Inhaltsschlüssel. Die gespeicherten Varianten erscheinen auf der Startseite.
6. **Vorschau erstellen → Datensatz generieren → Datensatz öffnen**. Bei gleicher Konfiguration und Programmversion bleiben die Dokumentwerte reproduzierbar.

### Dateien und Wiederholung

Unter `output/documents-…` liegt je Lauf ein Archiv `dataset.zip`. Es enthält `plan.json` mit bestätigter Vorlage, Startwert, Zeitraum und Anzahl, `manifest.jsonl` mit Dateinamen und SHA-256-Prüfsummen, `report.json`, die Referenzen in `pairs/` und je nach Auswahl PDF und eine UTF-8-Tabelle mit Semikolon. `DOC-000001.positions.json` beschreibt die Textgrundlinien ab der linken unteren Seitenecke in PDF-Punkten. Diese Angaben sind keine Bildkoordinaten oder erkannten Begrenzungsrahmen. Für medizinische Dokumente gibt es diese Positionsdateien nicht.

Zum Wiederholen die heruntergeladene `plan.json` unter **Eigene Vorlage entwerfen → Erweiterte Einstellungen → Vorlage oder vollständigen Plan laden** öffnen. Ein vollständiger Plan hat Vorrang vor den Mengeneinstellungen. Eine reine Vorlage enthält keine Laufparameter. Regeln erneut prüfen und bestätigen. Kein Modellaufruf ist für die Wiederholung erforderlich. Laufordner, Zeitstempel und Archivmetadaten können abweichen.

Der Export wird erst nach abgeschlossener Prüfung veröffentlicht. Bei einem Fehler Eingaben korrigieren und erneut starten. Die generische Strukturmetrik zählt vorhandene Felder und die Reihenfolge der Positionsarten. Die verfügbare Vielfalt hängt direkt von den Regeln ab. Es gibt keine Garantie für eine bestimmte Mindestzahl einzigartiger Strukturen. Preise und Namen sind synthetische Beispiele, ihre Verteilung ist nicht empirisch kalibriert. Die Vorlagen enthalten keine geprüften Rechtsregeln.

## KI-Anbieter

### Ollama auf dem eigenen Rechner

[Ollama für Windows](https://ollama.com/download/windows) installieren und starten. In einem Terminal ausführen.

```powershell
ollama pull qwen2.5:3b
ollama list
```

Falls der Dienst nicht läuft, `ollama serve` in einem separaten Terminal starten. Unter **KI-gestützt → Erweiterte Einstellungen → Lokales KI-Modell (Ollama)** ein lokal installiertes Modell auswählen. Das Studio fragt den Dienst unter `127.0.0.1:11434` ab. Ein kurzer Beispielauftrag ist

> Erstelle 3 Rechnungen, 2 Kardiologie und 1 Pneumologie, mit 2 bis 3 Besuchen.

**Angaben übernehmen** anklicken und die erkannten Vorgaben prüfen. Bei fehlender eindeutiger Fachrichtung kann das Modell eine Zuordnung vorschlagen. Freitext wird nur teilweise automatisch erkannt. Weitere Wünsche im Plan prüfen. Unter **Erweiterte Einstellungen** kann die KI wiederverwendbare Besuchsfolgen planen. Python verteilt die zugelassenen Ziffern auf die angeforderten Mengen. Bei mehr als 30 Rechnungen ist diese Option im regulären KI-Modus fest aktiviert. Die alternative Einzelplanung und experimentelle Fachrichtungen verarbeiten höchstens drei Rechnungen pro Aufruf und können lange dauern. Gemeldete Aufrufzahlen beziehen sich auf die Planerstellung. Kosten sind unbekannt. Bestätigen verwendet den geprüften Plan ohne erneute Anfrage. Bei Ausfall des Anbieters erfolgt kein automatischer Wechsel. Der gespeicherte Qwen-Plan unter **Erweiterte Einstellungen** lässt sich auch offline laden.

### Google Gemini und weitere Anbieter

Den Schlüssel unter **Einstellungen → KI-Anbieter** für die Sitzung eingeben oder `GEMINI_API_KEY` in der lokalen Datei `.env` im Projektordner hinterlegen. Optional mit `GEMINI_MODEL` eine freigeschaltete Modell-ID wählen. Nach Änderungen an der Datei die Anwendung neu starten. Unter **Datensatz erstellen → KI-gestützt → Erweiterte Einstellungen** den Anbieter **Google Gemini** wählen.

Für eine OpenAI-kompatible API `OPENAI_API_KEY`, `OPENAI_MODEL` und bei Bedarf `OPENAI_BASE_URL` setzen. Externe Anbieter erhalten den Auftrag und relevante Kataloginformationen. Es können Kosten entstehen. Keine echten Patientendaten eingeben und Schlüssel niemals ins Repository übernehmen.

## Ergebnisse und Grenzen

Unter `output/training-…` liegen PDF und JSON in `pairs/`, das Archiv `invoices.zip`, das Dateiverzeichnis `manifest.jsonl`, der Plan und der Bericht. Im Bereich **Validierung** lassen sich die Dateien erneut prüfen. Bei aktuellen Datensätzen prüft das Studio unter anderem die gedruckten Positionen, Beträge, Zuordnungen und Prüfsummen. Ein Strich steht für einen fehlenden Messwert. Warnungen zur Abdeckung getrennt von Dateifehlern beurteilen.

Verschiedene PDF-Prüfsummen können allein durch andere Namen entstehen. Für strukturelle Vielfalt zählen Fachrichtung und geordnete Ziffernfolgen je Besuch. Die technische Prüfung umfasst den implementierten Ausschnitt der GOÄ. Sie belegt weder vollständige medizinische oder rechtliche Korrektheit noch eine Verbesserung eines trainierten Modells. Die experimentellen Fachrichtungen haben eingeschränkte Prüfungen. Die PDFs enthalten digitalen Text. Für Scans gibt es einen optionalen, mit 18 synthetischen Varianten getesteten OCR-Adapter.

## Modellevaluation

**Qualität & Evaluation → Modellevaluation → Weitere Dokumente bewerten** akzeptiert eine JSON-Liste bis 10 MB mit einer Vorhersage je Dokument und `id` wie `DOC-000001`. Als Formatbeispiel die JSON-Dateien aus `pairs/` als Liste zusammenstellen. Nur tatsächliche Modellvorhersagen erlauben Aussagen zur Extraktionsleistung. Die Auswertung vergleicht Feldwerte und Typen exakt, Positionen in Reihenfolge und wiederholte Einträge einzeln. Fehlende Dokumente zählen als Fehler. Bei Tabellen ohne Positionen bleibt die Positionsquote leer.

**Qualität & Evaluation → Modellevaluation → Gespeichertes Beispiel → Qwen · Einzelbeleg → Bewertung starten** wertet eine gespeicherte Vorhersage erneut aus. Es findet kein Live-Aufruf statt. Für eigene Ergebnisse einen gespeicherten Datensatz wählen oder JSON-Referenzen hochladen. Modellvorhersagen im Format von [prediction.json](examples/line_evaluation/prediction.json) importieren und die Bewertung starten.

Precision misst den Anteil zutreffender erkannter Ziffern, Recall den Anteil gefundener Referenzziffern. Der F1-Score verbindet beide Werte. Für eine vollständig richtige Position müssen zusätzlich Datum, Anzahl, Faktor und Betrag stimmen. Wiederholungen zählen einzeln. Die Betragstoleranz ist standardmäßig null. Fehlende, zusätzliche und fehlerhafte Positionen filtern, exportieren und Bewertungen für den späteren Vergleich speichern.

## Reproduktion unter Windows

Im Projektordner nach der Grundinstallation ausführen. Die Lernstudie benötigt zusätzlich scikit-learn. Sie schreibt die Auswertung in examples/extraction-study/study-v2.json und lässt das bisherige Archiv und die frühere Studie unverändert.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-evaluation.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.study_v2
.\.venv\Scripts\python.exe -m scripts.measure_demo 100
```

Für die lokale Planung Ollama wie oben starten und das Modell laden. Der Kurzvergleich verwendet Aufgabe 1. Die zweite Zeile startet die längere Messung mit allen Aufgaben. Für mehrere Durchläufe etwa `--seeds 11 23 47` verwenden. Ergebnisse landen unter output/experiments. Mehrere Minuten Laufzeit sind normal.

```powershell
.\.venv\Scripts\python.exe -m invoice_gen.benchmark --model qwen2.5:3b --cases 1 --seeds 42
.\.venv\Scripts\python.exe -m invoice_gen.benchmark --model qwen2.5:3b --cases 1 2 3 4 5 6 7 8 9 10 11 12 --seeds 42
```

Für Bildvarianten muss Poppler mit `pdftoppm` im Suchpfad stehen. Für OCR die lokale Node-Variante aus [Robustheit](docs/ROBUSTHEIT.md) installieren oder Tesseract mit deutschem Sprachpaket verwenden. Unter **Modellevaluation → Live-Evaluation** die Methode wählen. Nur **PDF-Text · Tabellenregeln** läuft ohne Modell. Die Auswertung speichert Teilergebnisse lokal. Sie kann bei gleicher Auswahl fortgesetzt werden.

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
