# Strategien für medizinische Rechnungen

Unter **Datensatz erstellen** zunächst die Fachgebiete und Gesamtzahl festlegen. Der Modus regelt die Herkunft des Plans. Die Strategie regelt die Auswahl innerhalb zulässiger Möglichkeiten.

- **Ausgewogen** verteilt die Layouts annähernd gleich und wechselt bei planbaren Besuchsfolgen zwischen Profilgruppen. Die optionale Zielquote bevorzugt zusätzliche unterschiedliche Sets aus einer begrenzten Kandidatenmenge pro Fach. Sie ist keine Garantie. Der Schieber im Studio startet bei 60 %, das Vergleichsskript ohne Ziel bei 0 %.
- **Realitätsnah** verwendet Beispielgewichte. Eine Folge mit v Besuchen erhält das Gewicht 1/v². Layouts werden mit Zurücklegen gezogen. Ohne Datei sind ihre Gewichte gleich. Nur freigegebene aggregierte Zahlen verwenden, beispielsweise `{"letter":30,"practice":70}` bei Auswahl genau dieser Layouts. Keine Kalibrierung an realen Daten.
- **Grenzfälle** bevorzugt längere und wiederholte Folgen und mischt kurze Fälle ein. Die tatsächliche Seitenzahl hängt vom Inhalt und Layout ab.

Exakte Fach- und Layoutmengen gehen vor. Bei fest geplanten Einzelfällen, importierten Plänen oder festgelegten Profilen ist die Auswahl eingeschränkt. Eigene Vorlagen folgen ihrer eigenen Felddefinition.

## Erweiterte Einstellungen

Reguläre Termine liegen montags bis freitags. Samstag und Sonntag lassen sich getrennt einschalten. Freie Tage als ISO-Daten eingeben. Der Mindestabstand begrenzt das verfügbare Terminraster. Feste Profilabstände bleiben beim Verschieben erhalten. Bei unmöglicher Terminfolge den Zeitraum vergrößern. Rechnungsdatum und Zahlungsziel dürfen auf Wochenenden fallen. Standardmäßig liegt die Ausstellung 0 bis 10 Tage nach der letzten Leistung, die Fälligkeit 10 bis 30 Tage danach. Ein festes Datum überschreibt den zugehörigen Zufallsabstand.

Die Auswahl der Faktoren betrifft frei wählbare Beratungen. Mengen, Material und andere Faktoren bleiben an die geprüften Fallregeln gebunden. Für den Eingriffsanteil regelbasiert, gemischt, mit Augenheilkunde, fünf möglichen Besuchen und ausreichend langem Zeitraum arbeiten. Der Anteil wird auf ganze Belege gerundet.

## Wiederholen

Plan, Konfiguration, Katalogstand, Softwareversion und Startwert zusammen aufbewahren. Alte Pläne mit historischer Stichprobenlogik können weiterhin feste Daten ergeben. Eine erneute Modellanfrage kann trotz gleichem Startwert abweichen. Für einen direkten Vergleich den bestätigten Plan laden. Die Prozesse ändern weder die Reihenfolge noch den Prüfauftrag.
