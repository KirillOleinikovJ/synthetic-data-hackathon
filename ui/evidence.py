"""Saved experiments and a review sheet for a qualified reviewer."""
import csv
import json
from collections import Counter
from io import StringIO
from pathlib import Path
import streamlit as st
from invoice_gen.medical_v2 import scenarios

DEMO=Path(__file__).resolve().parents[1]/"examples/university"


def read(name):
    return json.loads((DEMO/name).read_bytes())


def review_rows(rows):
    counts=Counter(r.get("indication") for r in rows)
    examples={}
    for r in rows:
        key=r.get("indication")
        visits=r.get("service_codes_by_visit") or []
        if key and len(visits)>len(examples.get(key,[])):
            examples[key]=visits
    result=[]
    for p in scenarios().values():
        key=p["id"]
        result.append({"Profil":key,"Fachrichtung":p["specialty"],"Anlass":p["label"],
            "Anzahl":counts[key],"Leitziffer":p["lead"],
            "Beispielverlauf":" → ".join("+".join(v) for v in examples.get(key,[])),
            "Mögliche Folgeziffern":", ".join(p["follow_up"]),
            "Alter ab":p["min_age"],"Termine":"–".join(map(str,p["visits"])),
            "Fachprüfung":"Offen","Kommentar":"","Geprüft von":"","Datum":""})
    return sorted(result,key=lambda r:-r["Anzahl"])


def review(rows):
    with st.expander("Medizinische Fachprüfung vorbereiten"):
        data=review_rows(rows)
        st.warning("Die Bibliothek erlaubt derzeit alle diagnostischen Folgeziffern desselben Fachgebiets. Ob sie zum Anlass passen, muss fachlich geprüft werden.")
        st.caption("Prüfbogen der 48 Projektprofile mit der jeweils längsten beobachteten Besuchsfolge. Bitte Anlass, Alter, Abfolge und Wiederholung prüfen. Keine externe Freigabe hinterlegt.")
        st.dataframe(data,hide_index=True)
        out=StringIO()
        writer=csv.DictWriter(out,fieldnames=data[0].keys(),delimiter=";")
        writer.writeheader()
        writer.writerows(data)
        st.download_button("Prüfbogen herunterladen",out.getvalue().encode("utf-8-sig"),file_name="fachpruefung.csv")


def experiments():
    st.subheader("Helfen mehr Fallprofile beim Lesen?")
    st.caption("Gespeichertes Ergebnis · 400 Trainingsbelege pro Variante, drei Zufallsstarts. Gemessen wird die vollständige Ziffernmenge je PDF, ohne Reihenfolge oder Wiederholungen.")
    data=read("profiles.json")["tests"]
    table=[]
    for name,label in [("timeline","500 Rechnungen · neues Layout"),("control","12 Auszüge · anderer PDF-Generator")]:
        test=data[name]
        for k,title in [("narrow","9 Profile"),("wide","48 Profile"),("catalog","Katalogsuche")]:
            result=test[k]
            table.append({"Test":label,"Verfahren":title,"Alle Ziffern richtig":f"{result['exact']:.1%}",
                          "Mikro-F1":round(result["f1"],3),"Streuung F1":round(result["sd"],3) if "sd" in result else "–"})
    st.dataframe(table,hide_index=True)
    st.info("Mehr Profile helfen beim zurückgehaltenen Studio-Layout. Bei den separat erstellten Auszügen scheitern beide Lernverfahren an der vollständigen Ziffernmenge. Externe Rechnungen fehlen.")
    with st.expander("Welche Fehler erkennt die technische Prüfung?"):
        old=read("challenge-before.json")
        new=read("challenge.json")
        st.caption("Gespeicherter Test · je 100 Kopien pro Fehlerart, geänderte JSON-Werte mit neu berechneten Prüfsummen. Gemessen wird nur der Paarvergleich.")
        st.dataframe([{"Änderung":k,"Früher beanstandet":old["errors"][k],"Jetzt beanstandet":v}
                      for k,v in new["errors"].items()],hide_index=True)
        st.caption("Original = unveränderte Inhalte. Ein Treffer dort wäre ein Fehlalarm. Andere Fehlerarten können unentdeckt bleiben.")
    with st.expander("Brauchen bekannte Tabellen eine KI?"):
        trial=read("column-test.json")
        st.caption("Gespeicherte Stichprobe · dieselben 100 digitalen Studio-Rechnungen. Im Versuch wird die Spaltenwahl je Überschriftenpaar einmal abgefragt und wiederverwendet.")
        st.dataframe([{"Verfahren":label,"Exakt":trial[k]["outcomes"][0],"Fehler":trial[k]["outcomes"][1],
                      "Ausfälle":trial[k]["outcomes"][2],"Modellaufrufe":trial[k]["calls"],
                      "Sekunden":round(trial[k]["seconds"],2)}
                      for k,label in [("rules","Tabellenregeln"),("hybrid","Spaltenwahl mit Qwen")]],hide_index=True)
        st.write("In diesem Versuch war die KI langsamer und brachte keinen zusätzlichen Treffer. Beide Methoden kennen den Tabellenaufbau.")
    with st.expander("Wie gut sind Scans lesbar?"):
        path=DEMO/"ocr.json"
        if path.exists():
            rows=read("ocr.json")["results"]
            table=[]
            for level in dict.fromkeys(r["level"] for r in rows):
                sample=[r for r in rows if r["level"]==level]
                table.append({"Qualität":level,"PDF":len(sample),"Nummer erkannt":sum(r["number"] for r in sample),
                              "Endsumme erkannt":sum(r["total"] for r in sample)})
            st.dataframe(table,hide_index=True)
            st.caption("Tesseract.js · dieselben sechs Dokumente je Stufe. Die Prüfung umfasst die Nummer und den beschrifteten Endbetrag, keine Einzelzeilen.")
        st.caption("Gespeicherter Einzelversuch mit OCR und Qwen unter Modellbewertung → Offline-Beispiel.")
