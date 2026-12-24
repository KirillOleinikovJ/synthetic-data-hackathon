# Medizinischer Umfang

## Zählweise

Im Ausgangsstand gab es vier allgemeine Fachprofile im Standardlauf, daneben 25 auswählbare Fallprofile (10 Trainingsfälle, 12 diagnostische Profile und 3 Eingriffspfade). Die separate Demobibliothek überlappt damit. Im archivierten Trainingskorpus trugen 525 von 600 Rechnungen den Anlass „Ambulante Diagnostik“.

Die neue Standardbibliothek in [medical_v2.json](../data/medical_v2.json) enthält 48 synthetische Profile. 36 unterscheiden sich durch die führende Untersuchung. 12 weitere beschreiben gezielt deren Wiederholung an verschiedenen Terminen. Verteilung nach Fachgebiet:

|Kardiologie|Pneumologie|Augenheilkunde|HNO|
|---:|---:|---:|---:|
|7|10|22|9|

Eine Kennung ist keine eigenständige Krankheit. Für die Zuordnung zählen Leituntersuchung, Wiederholung, Fachgebiet und zugelassene Folgeziffern. Eine Wiederholung ohne eigenes Serienprofil bleibt im Grundprofil. Die übrigen Fallbibliotheken bleiben separat nutzbar. Es gibt keine bestätigten ICD-10-GM-Zuordnungen. Altersgrenzen, Besuchsprofile und Anlässe sind Modellannahmen.

## GOÄ

|Ebene|Ausgangsstand|v2|
|---|---:|---:|
|Amtliche Momentaufnahme, Einträge|2844|2844|
|Lokale Ziffern mit passender Punktzahl|163|163|
|Reguläre Diagnostik einschließlich Beratung|32|37|
|Eingriffsprofile einschließlich Überschneidungen|17|17|
|Vereinigung mit Tarif- und Profilprüfung|48|50|
|Experimentell, getrennt|6|6|

Die [amtliche Anlage](https://www.gesetze-im-internet.de/go__1982/anlage.html) und der lokale XML-Auszug liefern für 1201, 1202, 1227, 1241 und 1244 jeweils 89, 74, 248, 152 und 50 Punkte. Die ersten drei waren bereits in Eingriffsprofilen enthalten. Die Erweiterung nutzt alle fünf in der Diagnostik. Im alten lokalen 1000er-Lauf erschienen 32 Ziffern, im neuen 1000er-Lauf 37. Das ist eine Beobachtung dieser Läufe. Der Prüfumfang entspricht keiner vollständigen GOÄ-Abdeckung.

## Prüfen

Vor der Ausgabe werden Plan und verfügbare Ziffern geprüft. Die Rechnungsprüfung umfasst je nach Profil Mengen, Faktoren, Termine, Ein- und Ausschlüsse, Voraussetzungen, Auslagen, Summen und Dokumentabgleich. Zusätzliche Regeln in medical_v2.findings betreffen leere Positionen, Alter am ersten Termin, Rechnungsdatum, Fallzuordnung, Wiederholungen und Beratung. Im Standardprofil gilt eine Untersuchung je Tag mit Menge und Faktor eins sowie höchstens eine Beratung am ersten Tag. Diese vereinfachte Auswahl begrenzt das Projekt. Sie ist keine allgemeine Aussage über die GOÄ. Eingriffe verwenden eigene Profile.

Neurologie und Gastroenterologie sind experimentell mit je drei Ziffern verfügbar. Weitere Fachrichtungen brauchen geprüfte Tarife, Profilregeln, positive und negative Tests sowie eine fachliche Überprüfung.
