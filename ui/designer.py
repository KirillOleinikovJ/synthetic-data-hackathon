"""German use case editor and preview/confirmation workflow."""
import hashlib
import json
from datetime import date
from typing import get_args

import streamlit as st

from invoice_gen.request_ui import provider_settings
from usecases.spec import Column, Kind, UseCaseSpec, Plan, blank, save
from usecases.designer import configure, example_fields, infer, quantity, propose
from usecases.store import sample, run


def split(value):
    return [s.strip() for s in (value or "").split(";") if s.strip()]


def key_for(*values):
    return hashlib.sha256(repr(values).encode()).hexdigest()[:16]


def review(spec,key):
    name=st.text_input("Name der Vorlage",spec.name,key=key+"name")
    kind=st.selectbox("Dokumentart",["Rechnung","Dokument","Tabelle"],
        index=["Rechnung","Dokument","Tabelle"].index(spec.document_type),key=key+"type")
    st.caption("Häufigkeit 100 % bedeutet Pflichtfeld. Betragsgrenzen in Euro, Anteile in Prozent und Zahlungsziele in Tagen angeben. Auswahlwerte mit Semikolon trennen.")
    rows=[{"Feld":f.label,"Typ":f.kind,"Von":f.low,"Bis":f.high,"Werte":"; ".join(f.choices),
           "Häufigkeit (%)":f.chance,"Bezug":f.source,"Zweiter Bezug":f.second,
           "Nur wenn":f.condition,"Gleich":f.equals} for f in spec.fields]
    st.caption("Für Berechnungen vorherige Felder unter „Bezug“ angeben. Beispiel für eine Bedingung → Nur wenn = Status, Gleich = Reguliert.")
    edited=st.data_editor(rows,num_rows="dynamic",hide_index=True,key=key+"fields",width="stretch",
        column_config={"Typ":st.column_config.SelectboxColumn(options=list(get_args(Kind)),required=True),
        "Feld":st.column_config.TextColumn(required=True),"Häufigkeit (%)":st.column_config.NumberColumn(min_value=1,max_value=100,default=100)})
    data=spec.model_dump()
    data.update(name=name,document_type=kind,fields=[],confirmed=False)
    if kind=="Rechnung":
        left,right=st.columns(2)
        data["labor"]=split(left.text_input("Leistungen",value="; ".join(spec.labor),key=key+"labor"))
        data["parts"]=split(right.text_input("Ersatzteile (optional)",value="; ".join(spec.parts),key=key+"parts"))
        data["tax_percent"]=left.number_input("Umsatzsteuer (%)",0,100,spec.tax_percent,key=key+"tax")
        data["max_items"]=right.number_input("Positionen höchstens",1,80,spec.max_items,key=key+"max")
        st.caption("Menge × Einzelpreis je Position. Steuer auf die Nettosumme, kaufmännisch auf Cent gerundet. Der Satz ist eine konfigurierbare Annahme.")
    else:
        data.update(parts=[],labor=[],tax_percent=0)
    data["formats"]=["JSON",*st.multiselect("Zusätzliche Formate zur JSON-Referenz",["CSV","PDF"],
                  [f for f in spec.formats if f!="JSON"],key=key+"formats")]
    data["layouts"]=st.multiselect("Dokumentlayouts",["Klassisch","Kompakt"],spec.layouts or ["Klassisch"],
                                  key=key+"layouts") if "PDF" in data["formats"] else []
    for r in edited:
        original=next((f for f in spec.fields if f.label==r["Feld"]),None)
        field=Column(label=r["Feld"],kind=r["Typ"],low=1 if r["Von"] is None else r["Von"],
                     high=100 if r["Bis"] is None else r["Bis"],choices=split(r["Werte"]),
                     chance=r["Häufigkeit (%)"] or 100,source=r["Bezug"] or "",second=r["Zweiter Bezug"] or "",
                     condition=r["Nur wenn"] or "",equals=r["Gleich"] or "",origin="Vorgabe")
        if original and original.model_dump(exclude={"origin"})==field.model_dump(exclude={"origin"}):
            field.origin=original.origin
        data["fields"].append(field)
    draft=UseCaseSpec.model_validate(data)
    if draft.model_dump(exclude={"confirmed","fields"})!=spec.model_dump(exclude={"confirmed","fields"}):
        draft.origin="Vorgabe"
    st.caption("Regelherkunft · "+draft.origin+"  |  Felder · "+", ".join(sorted({f.origin for f in draft.fields})))
    return draft


def design(root,base):
    custom=base is None
    title=st.text_input("Name des Anwendungsfalls","Eigener Beleg") if custom else base.name
    text=st.text_area("Welche Dokumente benötigen Sie?",key="example_text",height=100,max_chars=4000,
        placeholder="Erstelle 20 Kfz-Rechnungen mit Ersatzteilen, Arbeitszeit und 19 % Umsatzsteuer.")
    amount=quantity(text)
    count=st.number_input("Anzahl der Dokumente",1,10000,amount or 10,key="size_"+str(amount))
    ref=st.file_uploader("Beispieldatei (optional)",type=["pdf","csv","json","jpg","jpeg","png"],
        help="Nur synthetische Beispiele bis 2 MB. Keine echten Personen- oder Gesundheitsdaten verwenden.")
    st.caption("Beispiele bleiben lokal. Nur erkannte Feldnamen werden vorgeschlagen. Bitte vor dem Speichern auf personenbezogene Angaben prüfen.")
    if ref and ref.size>2_000_000:
        st.warning("Bitte eine Beispieldatei bis 2 MB auswählen.")
        return
    columns=example_fields(ref.name,ref.getvalue()) if ref else []
    if columns:
        st.write("Erkannte Spalten · "+", ".join(c.label for c in columns))
    with st.expander("Erweiterte Einstellungen"):
        seed=st.number_input("Zufallsstartwert",0,2147483647,42)
        period=st.date_input("Zeitraum",(date(2025,1,1),date(2025,12,31)),format="DD.MM.YYYY")
        ai=st.checkbox("Vorlage mit KI entwerfen")
        rules=st.text_area("Zusätzliche Wünsche an die KI",max_chars=2000) if ai else ""
        provider,model,_,select=provider_settings() if ai else ("Lokal","","",None)
        if ai:
            st.caption("Nur Name, Beschreibung und Regelwünsche gehen an den gewählten Anbieter. Kein automatischer Anbieterwechsel.")
        if "last_valid_plan" in st.session_state:
            st.download_button("Letzten bestätigten Plan sichern",st.session_state.last_valid_plan,
                               file_name="letzter-plan.json",on_click="ignore")
        imported=st.file_uploader("Vorlage oder vollständigen Plan laden",type="json",key="recipe_upload")
    if amount and amount!=count and not imported:
        st.warning("Die Anzahl weicht vom Text ab. Bitte Text oder Anzahl korrigieren.")
        return
    if len(period)!=2:
        st.info("Bitte beide Datumsgrenzen wählen.")
        return
    if imported and imported.size>500000:
        st.error("Bitte eine Konfiguration bis 500 KB wählen.")
        return
    payload=imported.getvalue() if imported else None
    signature=key_for(base,title,text,count,columns,seed,period,model,provider,ai,rules,payload)
    state=st.session_state
    if state.get("design_signature")!=signature:
        state.design_signature=signature
        for k in ("draft","proof","published","approval"):
            state.pop(k,None)
    if not ai and not imported:
        st.caption("Die lokale Auswertung erkennt Vorlagen, Mengen, Formate und einfache Steuerangaben. Bitte weitere Wünsche im Entwurf ergänzen.")
    if st.button("Entwurf erstellen",type="secondary" if "draft" in state else "primary",disabled=bool(ai and not select and not imported)):
        usage=None
        notes=[]
        replay=None
        if imported:
            if len(payload)>500000:
                raise ValueError("Die Vorlage ist zu groß.")
            obj=json.loads(payload)
            if not isinstance(obj,dict):
                raise ValueError("Bitte einen gespeicherten Plan oder eine Vorlage laden.")
            if "spec" in obj:
                replay=Plan.model_validate_json(payload)
                draft=replay.spec
            else:
                draft=UseCaseSpec.model_validate_json(payload)
        elif ai:
            with st.spinner("Die KI entwirft die Vorlage …"):
                draft,notes,calls=propose(title,text,rules,select,compact="Ollama" in provider)
            usage=dict(provider=provider,model=model,calls=calls,cost=None)
        else:
            template=infer(text)
            if not base and not template and not columns and not text.strip():
                raise ValueError("Bitte einen Anwendungsfall beschreiben oder eine Beispieldatei wählen.")
            draft=configure(base or (template or blank)(),text)
            if custom and title!="Eigener Beleg":
                draft=UseCaseSpec.model_validate({**draft.model_dump(),"name":title})
            if custom and not template:
                notes.append("Keine fertige Vorlage erkannt. Bitte die vorgeschlagenen Felder und Regeln selbst ergänzen.")
        if not imported:
            labels={f.label.casefold() for f in draft.fields}
            additions=[f for f in columns if f.label.casefold() not in labels]
            draft=UseCaseSpec.model_validate({**draft.model_dump(),"fields":[*draft.fields,*additions]})
        if not imported and not ai and text:
            notes.append("Nur die unten sichtbaren Felder, Formate und Regeln werden angewendet. Prüfen Sie, ob etwas fehlt.")
        state.draft=(draft,notes,usage,replay)
        state.pop("proof",None)
        state.pop("published",None)
        state.revision=state.get("revision",0)+1
    if "draft" not in state:
        return
    draft,notes,usage,replay=state.draft
    st.subheader("2 · Felder und Regeln prüfen")
    if replay:
        count,seed,period=replay.count,replay.seed,(replay.start,replay.end)
        st.info(f"Gespeicherter Plan hat Vorrang · {count} Dokumente · Startwert {seed} · {period[0]} bis {period[1]}")
    for note in notes:
        st.warning(note)
    if usage:
        st.caption(f"{usage['model']} · {usage['calls']} Modellaufrufe · Kosten unbekannt")
    key=signature+str(state.revision)
    spec=review(draft,key)
    stamp=key+spec.id
    if state.get("approval")!=stamp:
        state.approval=stamp
        state.pop("proof",None)
        state.pop("published",None)
    if not st.checkbox("Ich habe alle Felder und Regeln geprüft und bestätige diese Konfiguration. Eine fachrechtliche Prüfung erfolgt nicht.",key="ok"+stamp):
        state.pop("proof",None)
        return
    spec.confirmed=True
    plan=Plan(spec=spec,count=count,seed=seed,start=period[0],end=period[1])
    state.last_valid_plan=plan.model_dump_json(indent=2)
    if st.button("Vorlage lokal speichern"):
        save(root,spec)
        st.success("Vorlage gespeichert. Sie steht auf der Startseite zur Verfügung.")
    st.subheader("3 · Vorschau")
    if st.button("Vorschau erstellen" if "proof" not in state else "Vorschau aktualisieren"):
        state.proof=list(sample(plan))
    if "proof" not in state:
        return
    preview=state.proof
    st.caption(f"{len(preview)} von {count} Dokumenten · dieselben Werte im Export")
    if not spec.layouts:
        st.dataframe([r for r,_ in preview],hide_index=True)
    i=st.selectbox("Beispieldokument",range(len(preview)),format_func=lambda n:preview[n][0]["id"])
    row,pdf=preview[i]
    if pdf:
        a,b=st.columns(2)
        a.pdf(pdf,height=490)
        with b.expander("Referenzdaten anzeigen"):
            st.json(row,expanded=1)
    else:
        with st.expander("Referenzdaten anzeigen"):
            st.json(row,expanded=1)
    st.subheader("4 · Datensatz erstellen")
    if "published" not in state and st.button("Datensatz generieren",type="primary"):
        progress=st.progress(0)
        state.published=run(plan,root,lambda n,total:progress.progress(n/total,text=f"Erstellt und geprüft · {n} von {total}"),usage)
        progress.empty()
    if "published" in state:
        st.success("Die technischen Prüfungen sind abgeschlossen.")
        st.button("Datensatz öffnen",type="primary",on_click=state.update,
                  args=({"page":"Meine Datensätze","workspace":"Weitere Dokumente","chosen_run":state.published},))
