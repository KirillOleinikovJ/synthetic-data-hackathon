# Hochschuldemo

## Start in Windows PowerShell

Im vorhandenen lokalen Repository arbeiten. Die neue Branch ist bis zur Veröffentlichung nur lokal verfügbar. Eine bereits eingerichtete Umgebung kann weiterverwendet werden.

```powershell
git switch codex/data-quality-evaluation-performance
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-evaluation.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8767
```

[Studio öffnen](http://127.0.0.1:8767). Zum Stoppen Strg+C. Für reine Generierung genügt requirements.txt. Die Zusatzpakete werden für die Studie benötigt.

## Ollama

Bei installiertem Ollama in einem separaten Fenster nur dann den Server starten, wenn er noch nicht läuft.

```powershell
ollama serve
```

In einem weiteren Fenster das Modell laden und interaktiv prüfen. Mit `/bye` den Chat verlassen. Für das Studio genügt der laufende Server mit geladenem Modell.

```powershell
ollama pull qwen2.5:3b
ollama list
ollama run qwen2.5:3b
```

## Acht Schritte

1. **Datensatz erstellen → Medizinische Rechnungen**. „Erstelle 100 Rechnungen mit 25 Kardiologie, 25 Pneumologie, 25 HNO und 25 Augenheilkunde.“ Angaben übernehmen. Unter **Erweiterte Einstellungen** die Mengen prüfen. Startwert 42, Zeitraum 01.01. bis 03.03.2026, sechs Layouts, fünf mögliche Besuche und eine feste Ausstellung am 04.03.2026 einstellen. Regelbasiert und ausgewogen planen, Vorschau ansehen, generieren.
2. **Qualität & Evaluation → Datenvielfalt** öffnen. Unter **Soll und Ist** die vier Mengen und die Zahl der Belege abgleichen. Textwünsche ohne Nachweis offen lassen.
3. **Übersicht** öffnen. Das feste Datum lässt sich ohne PDF-Lesen erraten. Unter **Datenqualität** die ausgeführten Prüfungen zeigen. Eine bestandene Summenprüfung sagt nichts über die Verteilung.
4. Zum Erstellungsdialog zurückkehren. Die gleichen Mengen, Layouts, Zeitraum und Startwert einstellen, das feste Datum entfernen. Für einen isolierten Vergleich nur diese eine Einstellung ändern.
5. Plan bestätigen und die zweite Stichprobe erzeugen. Beide Läufe bleiben unter **Meine Datensätze** verfügbar.
6. **Übersicht → Zwei Datensätze vergleichen**. Ersten Lauf als Vergleich wählen. Rechnungsdaten, Mengen und wiederholte Leistungssets besprechen. Für den Langversuch den historischen 600er-Benchmark und einen neuen 600er-Lauf verwenden.
7. **Modellevaluation → Live-Evaluation**. Zunächst fünf digitale PDF mit Tabellenregeln auswerten. Dann dieselben Belege und denselben Startwert mit **PDF-Text · Tabellenregeln + Sprachmodell** und lokalem Qwen verwenden. **Evaluation starten**. Ohne Ollama unter **Gespeichertes Beispiel** eine frühere Antwort ansehen und als solche kennzeichnen.
8. Vollständig richtige Belege durch alle Versuche teilen. Einen Fehler im Zeilenvergleich erklären. Die Trefferquote gegen einen konstanten Tipp auf zugeordneten Positionen einordnen. Optional mit 600 Belegen **Trainingsexperiment** starten und Mikro-F1 sowie exakte Ziffernmenge vergleichen.

Weitere Prompts für die Planprüfung sind „5 Rechnungen Kardiologie mit 1 Besuch“ und „Erstelle 30 Rechnungen aus Kardiologie und Pneumologie mit 2 bis 3 Besuchen.“ Die bestätigte Vorschau ist maßgeblich.

## Reproduzierbare Versuche

Im Projektordner mit installierten Evaluationspaketen ausführen. Jeder Export erhält ein eigenes Verzeichnis. Die folgende Auswahl für das Training greift auf den zuletzt erstellten 600er-Lauf des Skripts zu.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pytest -q
& $py -m scripts.benchmark_v2 --count 100 --workers 1
& $py -m scripts.benchmark_v2 --count 1000 --workers 3
& $py -m scripts.benchmark_v2 --count 600 --workers 3 --strategy Ausgewogen --seed 42 --surgery 50 --target 0
$run = Get-ChildItem .\output\training-*\benchmark-v2.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $py -m scripts.evaluate_extraction $run.DirectoryName ("output\study-" + [guid]::NewGuid().ToString() + ".json")
& $py -m scripts.benchmark_v2 --count 600 --workers 3 --target 80
& $py -m scripts.benchmark_v2 --count 600 --workers 3 --strategy Grenzfälle
& $py -m scripts.benchmark_v2 --count 600 --workers 3 --strategy Realitätsnah
& $py -m invoice_gen.benchmark --model qwen2.5:3b --cases 1 --seeds 42
```

Zeitmessung mit alter Stichprobenlogik und aktueller Exportpipeline. Die vollständige Reihe erzeugt 14 610 Belege und benötigt entsprechend Speicherplatz.

```powershell
foreach ($n in 10,100,500,1000,3000,10000) {
    $w = if ($n -lt 500) { 1 } else { 3 }
    & .\.venv\Scripts\python.exe -m scripts.measure_demo $n --workers $w
}
```

Die [Messmethodik](evaluation-methodology.md) erklärt, warum eine gute technische Prüfung und eine hohe Extraktionsgenauigkeit verschiedene Aussagen sind.
