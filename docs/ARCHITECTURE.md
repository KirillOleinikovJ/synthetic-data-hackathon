# Architektur des Hochschulprototyps

Streamlit (app.py) verbindet vier Arbeitsbereiche. Alle Dateien liegen lokal. Der Standardpfad benötigt nach der Installation keinen Dienst. Für eine Vorführung nur an 127.0.0.1 binden. Keine echten Patienteninformationen verwenden.

## Weg einer Rechnung

1. ui/platform.py lädt eine Vorlage oder das Beispiel. invoice_gen/studio.py erkennt Mengen, Fachrichtungen, Datumsgrenzen, Layouts und ausgewählte Bedingungen. Die Oberfläche zeigt Abweichungen zur Auswahl. Freitext wird nur teilweise verstanden.
2. invoice_gen/request_ui.py erstellt einen Plan. Der Regelmodus verwendet lokale Besuchsfolgen. Im KI-Modus schlägt ein Modell strukturierte Ziffernfolgen oder wiederverwendbare Alternativen vor. Python gibt den Katalog vor, prüft das Schema und die Randbedingungen und verteilt die Mengen. Beim Poolverfahren sind höchstens drei Versuche vorgesehen. Ab 31 Rechnungen verwendet die Oberfläche automatisch Pools. Experimentelle Einzelpläne bleiben auf 30 begrenzt.
3. invoice_gen/medical_v2.py ordnet der führenden Untersuchung und ihrem Verlauf einen synthetischen Anlass zu. Der Generator variiert Termine, Patienten, Layout und zulässige Leistungen anhand des Startwerts. Tarife, Faktoren und Centbeträge werden im Python-Code berechnet. Die KI entscheidet über keinen Preis.
4. training.py schreibt PDF und JSON je Rechnungsnummer, Manifest, Bericht und Archiv. export_pdf.py rendert sechs Layouts. scans.py erzeugt bei Bedarf zusätzliche Bild-PDFs. batch_review.py vergleicht Dokumente, Positionen, Beträge, Prüfsummen und Archiv. Der Bericht hält den Prüfumfang fest.
5. ui/research.py liest abgeschlossene Berichte. batch_extract.py trennt Extraktion und Bewertung. Das Modell sieht nur Dokumenttext, die Referenz wird beim Bewerten gelesen. benchmark.py vergleicht die Planung. scripts/study_v2.py trainiert separat Klassifikatoren.

## Grenzen und Wiederholung

Ollama arbeitet lokal. Gemini und kompatible externe Anbieter sind optional und erhalten bei aktiver Anforderung Eingabedaten. Für die Offline-Demo Regelbasiert verwenden. Ein gespeicherter Plan ist stabiler als eine neue Modellanfrage. Für identische Inhalte Plan, Bibliotheken, Katalog, Zeitraum, Layoutauswahl, Seed und Version festhalten. Bei Teilplänen die fehlenden Einstellungen ergänzen. Zeitstempel und Archivmetadaten können abweichen.

Weitere Dokumenttypen nutzen usecases und ui/designer.py mit eigenen Feldern, Regeln, Vorschau und Bestätigung. Ihre Ergebnisse werden getrennt von medizinischen Prüfungen ausgewertet.
