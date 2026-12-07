import json
from pathlib import Path

import streamlit as st
from invoice_gen.batch_review import save_score, score_summary_path, selection_digest

from invoice_gen.line_evaluation import FIELDS, decode, evaluate

STATUS = {"correct": "✅ Совпала", "incorrect": "⚠️ Ошибка поля", "missing": "➖ Пропущена", "extra": "➕ Лишняя"}
LABELS = dict(zip(FIELDS, ("Дата", "GOÄ", "Количество", "Коэффициент", "Сумма")))
DEMO = Path(__file__).resolve().parents[1] / "examples/line_evaluation"


def show_line_evaluation():
    st.subheader("Оценка строк счёта")
    st.caption("Оценщик сопоставляет строки JSON. В примере Qwen использован текст цифрового PDF. Распознавание сканов здесь не выполняется.")
    current = st.session_state.get("training_report")
    sources = ["Пример Qwen", "Загрузить эталоны"]
    root = DEMO.parents[1]/"output"
    batches = sorted(root.glob("training-*/report.json"), reverse=True)
    example_report = DEMO.parent/"visit-batch"/"report.json"
    if example_report.is_file():
        batches.append(example_report)
    if batches:
        sources.append("Сохранённая партия")
    if current:
        sources.append("Последний набор")
    source = st.radio("Источник эталонов", sources, horizontal=True)
    tolerance = st.number_input("Абсолютный допуск суммы, EUR", min_value=0.0, value=0.0, step=0.01, format="%.4f")
    uploaded = st.file_uploader("Предсказания модели (.json)", type="json", key="eval_predictions")
    batch_name = source
    metadata = {}
    pdfs = {}
    try:
        if source == "Пример Qwen":
            st.caption("Локальная Qwen2.5:3B получила извлечённый из PDF текст. Ниже — сравнение её ответа с разметкой.")
            refs = [decode((DEMO / "invoice.json").read_bytes())]
            ident = refs[0]["invoice_number"]
            pdfs[ident] = str(DEMO / "invoice.pdf")
            metadata[ident] = {"layout": "practice"}
            st.download_button("Пример JSON предсказаний", (DEMO / "prediction.json").read_bytes(),
                               file_name="prediction.json", mime="application/json")
        elif source in {"Последний набор","Сохранённая партия"}:
            if source == "Сохранённая партия":
                path = st.selectbox("Партия", batches, format_func=lambda p: p.parent.name)
                current = dict(json.loads(path.read_bytes()), run_dir=str(path.parent))
            batch_name = Path(current["run_dir"]).name
            items = {r["invoice_number"]: r for r in current["invoices"]}
            selected = st.multiselect("Счета для оценки", list(items), default=list(items))
            folder = Path(current["run_dir"]) / "pairs"
            refs = [decode((folder / items[n]["files"]["json"]).read_bytes()) for n in selected]
            pdfs = {n: str(folder / items[n]["files"]["pdf"]) for n in selected}
            metadata = items
        else:
            files = st.file_uploader("Эталонные JSON генератора", type="json", accept_multiple_files=True)
            refs = [decode(f.getvalue()) for f in files]
            manifest = st.file_uploader("Манифест с макетами (необязательно)", type="jsonl")
            if manifest:
                for line in manifest.getvalue().splitlines():
                    item = decode(line)
                    if not isinstance(item, dict) or not isinstance(item.get("invoice_number"), str) or not isinstance(item.get("layout"), str):
                        raise ValueError("Строке манифеста нужны invoice_number и layout.")
                    metadata[item["invoice_number"]] = item
        if not refs or (not uploaded and source != "Пример Qwen"):
            st.info("Выберите эталоны и загрузите файл предсказаний.")
            return
        payload = decode(uploaded.getvalue() if uploaded else (DEMO / "prediction.json").read_bytes())
        report = evaluate(refs, payload, str(tolerance), metadata)
    except (ValueError, KeyError, OSError) as exc:
        st.error(str(exc))
        return
    columns = st.columns(3)
    for col, field, label in zip(columns, ("code_f1", "exact_lines", "exact_invoices"),
                                 ("F1 кодов с повторами", "Строк совпало целиком", "Счетов совпало целиком")):
        value = report[field]
        col.metric(label, "—" if value is None else f"{value:.1%}")
    st.caption("Точность полей учитывает пропуски и лишние строки. Допуск применяется только к сумме.")
    st.table([{"Поле": LABELS[k], "Точность": f"{v:.1%}", "Ошибок": report["field_errors"][k]}
              for k,v in report["field_accuracy"].items()])
    st.write(" · ".join(f"{STATUS[k]}: {v}" for k,v in report["counts"].items()))
    precision = report["code_precision"]
    st.caption(f"Precision кодов: {precision:.1%}" if precision is not None else "Precision кодов: —")
    st.caption(f"Recall кодов: {report['code_recall']:.1%}")
    rows = report["rows"]
    field_filter = st.multiselect("Ошибки в полях", FIELDS, format_func=LABELS.get)
    if field_filter:
        rows = [r for r in rows if set(field_filter).intersection(r["errors"])]
    filters = st.columns(4)
    for col, field, label in zip(filters, ("layout","specialty","scenario","status"), ("Макет","Специальность","Случай","Тип результата")):
        options = sorted({r[field] for r in rows})
        selected = col.multiselect(label, options, format_func=lambda x: STATUS.get(x,x))
        if selected:
            rows = [r for r in rows if r[field] in selected]
    if rows:
        ident = st.selectbox("Счёт", sorted({r["invoice_number"] for r in rows}))
        left, right = st.columns([1, 1])
        pdf = pdfs.get(ident)
        if pdf is None:
            pdf = left.file_uploader(f"PDF для {ident} (необязательно)", type="pdf", key=f"eval_pdf_{ident}")
        if pdf:
            left.pdf(pdf, height=550)
        visible = []
        for r in rows:
            if r["invoice_number"] != ident:
                continue
            row = {"Статус": STATUS[r["status"]], "№ эталона": r["ref_index"], "№ модели": r["pred_index"]}
            for f in FIELDS:
                a = (r["reference"] or {}).get(f, "—")
                b = (r["prediction"] or {}).get(f, "—")
                row[LABELS[f]] = f"{'✗' if f in r['errors'] else '✓'} {a} → {b}"
            visible.append(row)
        with right.expander("Эталонный JSON"):
            st.json(json.dumps(next(ref for ref in refs if ref["invoice_number"]==ident), ensure_ascii=False, default=str))
        docs = payload.get("invoices",[payload])
        with right.expander("JSON модели"):
            doc = next((d for d in docs if d["invoice_number"]==ident), None)
            if doc is None:
                st.write("Модель пропустила документ.")
            else:
                st.json(json.dumps(doc, ensure_ascii=False, default=str))
        right.caption("Эталон → предсказание")
        right.dataframe(visible, hide_index=True)
    errors = [r for r in rows if r["status"] != "correct"]
    st.download_button(f"Скачать ошибки по фильтрам ({len(errors)})", json.dumps(errors, ensure_ascii=False, default=str),
                       file_name="line-errors.json", mime="application/json")
    if errors:
        from collections import Counter
        counts = Counter((row["specialty"],row["scenario"],field) for row in errors for field in row["errors"])
        st.dataframe([{"Специальность":area,"Случай":case,"Поле":LABELS[field],"Ошибок":n}
                      for (area,case,field),n in counts.most_common()], hide_index=True)
    model = st.text_input("Название модели", value="Qwen2.5:3B" if source=="Пример Qwen" and not uploaded else "")
    if st.button("Сохранить оценку", disabled=not model.strip()):
        path = save_score(root, model, batch_name, refs, metadata, report)
        st.success(f"Оценка сохранена · {path.stem}")
    export = {**report, "cohort": selection_digest(refs,metadata), "batch": batch_name, "model": model.strip()}
    st.download_button("Скачать отчёт оценки", json.dumps(export, ensure_ascii=False, indent=2, default=str),
                       file_name="line-evaluation.json", mime="application/json")

def show_history(root):
    st.subheader("Сравнение запусков оценки")
    paths = sorted((root/"evaluations").glob("*.json"), reverse=True)
    if not paths:
        st.info("Откройте «Оценка строк счёта», оцените предсказания и сохраните результат.")
        return
    runs = {p.stem: json.loads(score_summary_path(p).read_bytes()) for p in paths}
    same = st.checkbox("Только одинаковая выборка и параметры", value=True)
    options = list(runs)
    if same:
        base = runs[st.selectbox("Опорный запуск", options, format_func=lambda k: f"{runs[k]['model']} · {k}")]
        options = [k for k,r in runs.items() if r["cohort"]==base["cohort"] and r["parameters"]==base["parameters"]]
    selected = st.multiselect("Запуски", options, default=options[:3], format_func=lambda k:f"{runs[k]['model']} · {k}")
    st.dataframe([{"Модель":r["model"],"Партия":r["batch"],"Дата UTC":r["at"],"Счетов":r["invoice_count"],
                   "F1 кодов":r["code_f1"], "Точные строки":r["exact_lines"],"Точные счета":r["exact_invoices"],
                   "Допуск EUR":r["parameters"]["amount_tolerance_eur"]}
                  for k in selected for r in [runs[k]]], hide_index=True)
    st.dataframe([{"Запуск":k, "Модель":runs[k]["model"], **{LABELS[f]:v for f,v in runs[k]["field_accuracy"].items()}}
                  for k in selected], hide_index=True)
    st.write("**Результаты по сценариям**")
    st.dataframe([{"Запуск":k,"Модель":runs[k]["model"],"Случай":name,
                   **{STATUS[s]:counts.get(s,0) for s in STATUS}}
                  for k in selected for name,counts in runs[k]["breakdown"]["scenario"].items()], hide_index=True)
