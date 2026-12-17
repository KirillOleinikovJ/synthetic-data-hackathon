# Technical reference for the original generator

Archived CLI examples, experiments, pricing and implementation notes. For current UI instructions use the [Studio guide](../README.md).

## Install

PowerShell on this machine blocks `Activate.ps1`. Run these commands from the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## API key

Copy `.env.example` to `.env` and set:

- `OPENAI_API_KEY`
- `OPENAI_MODEL` (a model that supports structured outputs)
- `OPENAI_BASE_URL` only if you use an OpenAI-compatible endpoint

`.env` is gitignored. The offline generator works without an API key. Gemini and Ollama have separate settings. A failed LLM call is not replaced by that demo.

## Run

Rule-based demo (no API):

```powershell
.\.venv\Scripts\python.exe generate_invoice.py --mode rule-based --scenario dermatochalasis_bds --count 2
```

LLM mode:

```powershell
.\.venv\Scripts\python.exe generate_invoice.py --mode llm --scenario ptosis_bds --count 1 --request "Outpatient bilateral ptosis, private invoice"
```

Interface:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

### Patient cohorts

The **Specialty** selector opens the named medical area. **Default · Random across specialties** draws from supported scenarios that fit the selected service period in a seeded random order. It shuffles the available scenarios again after all have appeared. Choose **Cardiology**, **Nephrology**, or **Cardiology + nephrology** to build linked synthetic patients, documented conditions and visits. Choose patient counts for heart failure, chronic kidney disease and both conditions, then choose dates, seed and invoice format. The rule-based workspace supports up to 50 patients. LLM planning, when configured, supports up to 10.

Both condition modules in `data/outpatient_modules.json` reuse the same outpatient consultation template. Conditions are recorded as present with an unspecified stage or subtype (ICD-10-GM I50.9 and N18.9). The optional follow-up interval is a synthetic scheduling parameter. The initial visit generates a GOÄ consultation invoice. Follow-up visits are clinical dataset records. This edition records group membership and linked visits for software testing. It does not simulate clinical progression, lab values or medication.

The separate `cohort.json` export links patients, conditions and visits. Patient IDs and billed visit invoice numbers match the invoice exports. The validation report lists the group counts, codes, module version, seed and outcomes of the invoice and linkage checks. Choose **Ophthalmology** or **ENT** for the existing invoice scenarios.

Each run creates `output/run-<timestamp>-<id>/` and leaves older runs in place. The folder contains invoice files in the selected formats and a separate `report.json` with settings, versions, timing and validation results.

A rule-based invoice run supports up to 100 cases. Fixed cohorts support 50 patients and optional LLM runs support 10 cases. In Streamlit, filter by specialty, choose one or more scenarios, and select **PDF**, **JSON** or **PDF + JSON**. The invoice ZIP contains only the selected invoice files. Download the validation report separately. In the CLI the equivalent option is `--format pdf|json|both`, with both formats selected by default.

- Ophthalmology includes `dermatochalasis_bds`, `entropium` and `ptosis_bds` with at least 21 days between the start and end of the service period.
- Otolaryngology includes `ent_audiometry` for one outpatient consultation and pure-tone audiometry visit (GOÄ Anlage B.I Nr. 1 and J Nr. 1403). A single service day is enough. The scenario describes the reason for the visit and leaves the diagnosis and hearing thresholds unspecified. It uses factor 1.8 for GOÄ 1403 under the standard technical fee threshold. A default synthetic visit totals €27.30, including GOÄ 1 with factor 2.3.

```powershell
.\.venv\Scripts\python.exe generate_invoice.py --mode rule-based --scenarios dermatochalasis_bds,ent_audiometry --count 4 --seed 42
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

Tests mock the API. A live call happens only when you run `--mode llm` with a key.

## Training datasets

### Оценка строк счёта

Откройте **Рабочий раздел → Оценка строк счёта → Пример Qwen**.
Один реальный ответ локальной Qwen2.5:3B лежит в
`examples/line_evaluation/prediction.json`. Модели передавался только текст
синтетического `invoice.pdf`, извлечённый pypdf, и инструкция извлечь пять
полей каждой строки в печатном порядке с цифровым кодом в виде строки.
Параметры Ollama: JSON, temperature 0, seed 42. Эталон хранится в
`invoice.json`. Это одиночная демонстрация оценки цифрового PDF.

Чтобы проверить другую модель, загрузите исходный JSON генератора и JSON
предсказаний либо выберите счета из последнего набора. Привязка идёт по
`invoice_number`. В наборе `manifest.jsonl` содержит имена соответствующих PDF
и JSON в `pairs/`, а также макет. При ручной загрузке манифест и PDF
необязательны. Для нескольких предсказаний используйте объект
`{"invoices": [ ... ]}`, где каждый элемент имеет структуру примера.
Отсутствующий в предсказаниях эталонный счёт считается полностью пропущенным.
Для явного пустого ответа передавайте `line_items: []` с номером счёта.

Пять обязательных полей строки повторяют схему генератора:
`service_date`, `code`, `quantity`, `factor`, `line_total_eur`.
Допустимы даты YYYY-MM-DD и DD.MM.YYYY, десятичные числа с точкой или
запятой. Код — строка цифр; ведущие нули сохраняются. Допуск в евро
применяется только к сумме строки, включительно; по умолчанию он равен нулю.
Дополнительные `page` и `row_number` — положительные целые с единицы.
Если указаны номера строк, они нужны для всех строк документа; при указании
страниц упорядочивание идёт по паре (страница, строка). Иначе используется
порядок массива. Идентификаторы визитов и предоставленные координаты строк
сохраняются в отчёте. Эталон не содержит номеров страниц.

Сопоставление сохраняет порядок и минимизирует стоимость по пяти полям
динамическим программированием: 2 за неверное поле, 5 за пропуск или лишнюю
строку, 11 за пару без единого совпадения. При равной стоимости сначала
выбирается пара, затем пропуск, затем лишняя строка. Одинаковые коды не
схлопываются. Полностью одинаковые строки без отдельного идентификатора
различаются только положением.

Code precision/recall/F1 используют пересечение **мультимножеств** кодов
внутри каждого счёта и суммирование по набору. Для точности поля и доли
полных совпадений знаменатель — все позиции выравнивания, включая пропуски
и лишние строки. Метрика целого счёта требует полного совпадения всех
пяти полей и количества строк. Материалы сохраняются как контекст и
оцениваются отдельно от услуг только в будущих версиях. Неопределённые
доли записываются как null. Отчёт содержит ошибки и позиции строк, макет,
сценарий и специальность. Суммарная оценка не меняется при фильтрации таблицы.

```powershell
python -m invoice_gen.line_evaluation --reference examples/line_evaluation/invoice.json --prediction examples/line_evaluation/prediction.json --amount-tolerance 0 --output report-lines.json
```

For multi-service encounters select **Быстрый пример → Добавить сложные
офтальмологические визиты**. This option reuses three configured ophthalmic
surgical pathways. Service dates group procedures, anaesthesia and eligible
surcharges. Materials remain separate invoice items. The manifest includes
`service_codes_by_visit` for every invoice. Use at least 21 days and five
allowed visits for the full mix.

To reproduce the extraction experiment, install `requirements-evaluation.txt`,
then run these commands from the repository root:

```powershell
python generate_invoice.py --training-dataset --complex-visits --balance-specialties --count 600 --seed 731
python scripts/evaluate_extraction.py <run-folder> extraction-study.json
```

The evaluation learns to predict the set of billed GOÄ codes from the
embedded text of a digital PDF. It holds out the statement layout and excludes
its code multisets from training. The small, simple-only and augmented arms
use the same classifier. Metrics on these synthetic documents measure neither
scan OCR performance nor transfer to real invoices.

On Windows run `start_studio.bat`. The generator opens in Russian. For a live
demo leave **Быстрый пример** selected and click **Сгенерировать счета**.
The **Счёт и разметка** tab displays a PDF beside its expected fields. Open
**Разнообразие набора** to inspect coverage. For AI planning choose **Gemini**
or **Локальный ИИ**. The other workspaces are under **Рабочий раздел**.

From the command line run:

```powershell
.\.venv\Scripts\python.exe generate_invoice.py --training-dataset --count 3000 --seed 42
```

The training mode pairs every PDF with a JSON record. It supports up to 10,000
invoices per run with independently assigned letter, practice and statement
layouts. Longer statements have a continuation page. In free diagnostic mode each invoice draws up to
eight diagnostic visits from one selected specialty, with one approved
diagnostic procedure per service date and at most one separately billed
consultation. The supported procedures come from the existing diagnostic
profiles and are checked against the pinned GOÄ schedule. The billing checks
cover the implemented rules. The generated dates and service sequences are
synthetic.

For AI planning, set `GEMINI_API_KEY` and optionally `GEMINI_MODEL` (defaults to
`gemini-3.5-flash-lite`), or use the existing `OPENAI_*` configuration.
For local AI planning, set `TRAINING_OLLAMA_MODEL` to a model available on the
local Ollama server, for example `qwen2.5:3b`. In Streamlit, **Local AI**
also lets you enter the installed model when no provider is configured.
The environment setting has priority over cloud integrations. The model
receives the request, selected settings and eligible service descriptions.
Python checks the returned pools, chooses combinations, renders the PDFs
and writes the matching JSON labels.

```powershell
.\.venv\Scripts\python.exe generate_invoice.py --training-dataset --mode llm --count 3000 --seed 42 --request "ENT and cardiology examples with multiple visits and dense service tables"
```

One successful planning call supplies reusable pools for the whole run. The
model can propose new visit sequences using eligible codes, and invalid plans
can be corrected up to two times before the run stops. When a plan exhausts
its distinct structures, the generator distributes the remaining examples
across the structures it found. The report counts exact structures and also
compares compositions ignoring visit order. These measures describe coverage,
not the effect on a downstream model.

The run folder contains `invoices.zip`, `manifest.jsonl`, `report.json`,
`plan.json` and the individual PDF/JSON pairs. The manifest maps each PDF to
its matching label and records layout, visit codes and SHA-256 fingerprints.
Use **Verify invoice ZIP** with the corresponding report to check the archive.
In Streamlit use **Saved plan**, or pass `--training-plan path/to/plan.json` in
rule-based mode to replay with the same seed, dates, age range, invoice count,
software and tariff snapshot.

## What the model is allowed to do

The live model selects one configured variant for the requested case. Python validates the selection and plan, fills fictional identity with Faker, calculates amounts with Decimal, and writes the selected invoice formats.

Up to two correction attempts are sent back with the validator errors. After that the run stops with those errors.

The user text is sent as data. Requests that mention a recognized pathway outside the selection are rejected. The selected scenario controls the available services.

## Pricing

- Points: [GOÄ Anlage](https://www.gesetze-im-internet.de/go__1982/anlage.html)
- Factors: [GOÄ § 5](https://www.gesetze-im-internet.de/go__1982/__5.html). Personal services 1.0–3.5, threshold 2.3. Zuschläge 440–449 stay at factor 1.0.
- Point value used here: 0.0582873 EUR (0.114 DM / 1.95583).
- Rounding: Einfachsatz is half-up to the cent, then the line (Einfachsatz × factor × quantity) is half-up to the cent. Ziffer 34 at 2.3 is 40.23 EUR, which matches the sample invoices. A single multiply of points × point value × factor gives 40.22 and is not used.
- Materials (`OP-Set`, `Vicryl-Naht 6-0`, `Steri-Set`) are sample-invoice amounts, not GOÄ points.

Demo factor caps are per code in `data/demo_scenarios.json`. The eyelid profile includes a synthetic higher-factor example for GOÄ 1311 with a justification. Individual applicability requires review. GOÄ 1306 stays at most 2.3 in this demo. Suture removal (2007) and dressing (200) are follow-up events only, and only in scenarios that list them. Entropion does not include dressing 200.

## Official GOÄ reference

The source snapshot in `reference/goae-official.zip` comes from the official GOÄ XML download. The importer extracts named positions across sections B–P and retains the source XML build and SHA-256. Positions with context-dependent or unstated points remain visible with a blank value. Section A references positions in other sections.

```powershell
.\.venv\Scripts\python.exe scripts/import_goae_schedule.py --xml-zip reference/goae-official.zip
```

The app lets you browse the downloaded positions and shows which ones are configured for generation. To expand generation, add a reviewed case configuration and test its applicable billing rules. The checked-in service catalogue retains scenario-specific descriptions and pricing limits. Every billed line is also checked against the official snapshot during generation.

## Validation results

The interface and `report.json` show requested, passed, failed and unprocessed cases per scenario. The pass rate uses processed cases as its denominator. A rejected response records the case number, stage, attempt and exact errors, including errors that are corrected on retry. If validation stops a batch, the interface and CLI display its diagnostics. Invoice files are saved after all cases pass.

The report gives counts by validation group, including the case scenario, required fields, dates, amounts, implemented GOÄ constraints and base amounts from the official XML. It also reports service rows, distinct GOÄ codes and synthetic patient IDs in the batch. JSON is parsed back into the invoice model and compared to the validated record. The PDF check verifies the file signature and end marker. These checks support invoice ingestion, mapping and arithmetic tests. Clinical realism and full billing compliance require further validation.

Other recorded checks include:

- share of LLM replies that match the schema
- invoices that passed the implemented rules
- rejected replies and correction attempts
- unique invoice IDs
- how many different service-code sets were produced
- generation time

In Rule-based demo, set **Seed** in the interface or pass `--seed 42` in the CLI. Leaving the field blank or omitting the flag generates a seed and shows it with the results. Use the seed and generation settings recorded in `report.json` with the same catalog and software versions to reproduce the invoice JSON and PDF files, including invoice and patient IDs. The report, run folder and ZIP container can differ between runs. LLM case plans can vary across runs.

`python -m invoice_gen.accuracy` only checks catalog arithmetic against the Anlage and writes a new folder under `output/`. It is not a score for the synthetic cases.

## Limits

- The training workspace covers four specialties. Clinical accuracy and similarity to real populations require independent reference data.
- Rules were checked against the Anlage and the sample PDFs. They are not a complete GOÄ commentary.
- Sample PDFs sometimes bill combinations the Anlage excludes (5 together with 6, or 1240 beside 5/6). The demo follows the Anlage.
- Personal data is fictional. That is not a formal privacy guarantee.
- Live LLM behaviour depends on the configured model and was verified only when a key was present.

## Extending configured cases

The specialty selector and default draw discover invoice profiles from
`data/demo_scenarios.json` and patient groups from `data/outpatient_modules.json`.
An invoice profile may set its specialty directly. Optional `specialty_labels` provide
display translations. Each condition module declares its clinical specialty. The
billing specialty for its consultation comes from the outpatient template.

Each invoice profile has ordered `event_steps`. A step selects one of its
`choices` using the seeded variation index. Each choice specifies a catalog
code and day offset. Optional `cycle` and `active` select which variations
include the step. Explicit factors and justifications may be supplied within
the profile bounds. Steps describe synthetic scheduling, not clinical recommendations.
Adding a profile using existing supported services and constraints requires
configuration and evidence. A new kind of billing constraint requires validation
logic and tests before enabling affected services.

The report records the generation version, rule provenance, and official tariff
snapshot hash. Per-rule legal validity dates are currently unknown. Counts of
observed billed codes, billing specialties, and distinct service sets describe
the generated batch. No population reference distribution is configured.



## Exact procedure counts and replay

In **Batch design → Exact service counts**, select diagnostic GOÄ procedures
from one or several specialties and enter the number of invoices for each one.
The total is calculated automatically (1–100). Each patient has exactly one
targeted primary procedure. The separate consultation setting still applies.
The generator shuffles the patients using the seed, checks the primary code on
each assembled invoice before export, and reports requested and observed counts.

Download the generation recipe to retain the procedure counts, age range,
service period, consultation setting, seed, export formats and catalog versions.
Choose **Replay saved recipe** and upload the JSON to repeat that batch.
With the same software and catalog, both invoice formats reproduce byte for byte.
Recipes contain generation settings only. A different tariff snapshot or
generator version is rejected. Use the invoice code filter to inspect matching
invoices in any batch while retaining statistics for the full run.

**Verify invoice ZIP** compares a downloaded invoice archive against the
SHA-256 fingerprints in its original validation report. It identifies missing,
changed, unexpected and duplicate files without extracting the archive.
This checks file integrity relative to the supplied report. Reports from
earlier versions lack fingerprints.

## Patient timelines

Select **Patient timelines** to generate separate diagnostic invoices for repeat
visits. Choose 2–8 procedures, their day offsets and the number of fictional
patients (maximum 100 invoices total). The service period must accommodate the
final visit. The age range applies at the first visit. Each patient's first
date is drawn within the available period and the remaining dates follow the
chosen offsets. The default example uses days 0, 7 and 14.

Each visit bills one supported primary procedure at the simple rate. The visit
date is also the invoice date. The sequence and intervals are synthetic test
settings and have no clinical interpretation. The generator retains the full
patient identity across invoices and validates patient references, visit dates,
procedure codes and invoice identifiers before exporting the batch.
Select a patient to inspect the ordered invoices and cumulative billed amount.
Download all patient timelines as JSON, alongside the existing invoice exports
and integrity report. Identical settings and seed reproduce the invoice files.
