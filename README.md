# SDS extraction

This Python pipeline reads Safety Data Sheet (SDS) PDFs and writes each product's trade name, revision date and hazard statement codes (H and EUH) to a CSV file. Includes an optional vision model processing part for harder cases.

The results for the three supplied PDFs are in [products.csv](output/products.csv).

## Getting started

You'll need Python 3.10 or later. From the project directory, create and activate a virtual environment.

| Platform | Create | Activate |
|---|---|---|
| Windows (PowerShell) | `python -m venv .venv` | `.\.venv\Scripts\Activate.ps1` |
| Linux or macOS | `python3 -m venv .venv` | `source .venv/bin/activate` |

You can process the supplied PDFs and run the tests without Ollama.

```sh
python -m pip install -r requirements.txt
python run_extraction.py
python -m pytest -q
```

## Command line

| Argument | Description |
|---|---|
| `input` | A single PDF or a directory of PDFs (default `input/`). |
| `--output FILE` | Path to the CSV (default `output/products.csv`). Creates missing directories and overwrites the file if it exists. |
| `--llm off` | Runs offline and flags any fields that would otherwise need the model. |
| `--llm auto` (default) | Uses the model when the rules leave a choice between possible names or dates. |
| `--llm on` | Also checks names and dates the rules could already extract and flags conflicts. |
| `-h`, `--help` | Shows the command line options. |

```sh
# Process just the Bison sheet offline
python run_extraction.py input/assSDS-128374293.pdf --llm off --output output/bison.csv
```

The CSV has one row per PDF. Failed fields are empty with the reason in `error`, so you can still use the other values.

The script returns `0` on success, `1` if any rows need checking and `2` for invalid arguments. Each run writes a timestamped log in `logs/`.

## Using a vision model (optional)

Once you've [installed Ollama](https://ollama.com/download), start the app or run `ollama serve` in another terminal. Download the model once with `ollama pull qwen3-vl:2b-instruct`.

If you already have a server, set `OLLAMA_BASE_URL` in the terminal where you run Python. For example, use `$env:OLLAMA_BASE_URL = "http://your-server:11434"` in PowerShell or `export OLLAMA_BASE_URL="http://your-server:11434"` in Bash.

| Variable | Default | What to set |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Server URL without `/api/chat` |
| `OLLAMA_MODEL` | `qwen3-vl:2b-instruct` | Name and tag of a vision model available on that server |
| `OLLAMA_API_KEY` | Unset | Optional bearer token if your server requires one |

Only Ollama has been tested. Another server would need to support images and JSON schemas through Ollama's [chat API](https://docs.ollama.com/api/chat). An OpenAI-compatible `/v1` endpoint alone won't work.

```sh
# Try the examples that need the model
python run_extraction.py examples --output examples/results.csv
# Double-check the names and dates on the supplied sheets
python run_extraction.py input --llm on --output output/check.csv
```

The first command exits with `1` because one of the [examples](examples/results.csv) needs review. The second should give you the same CSV as the default run.

## How it works

The pipeline handles each field separately. In `auto` mode it only sends the model a crop of the relevant part of the page and the possible values for that field.

```mermaid
flowchart TD
    A["Read the field from the PDF"] --> B{"Rule check"}
    B -->|Clear result| C["Write the value to the CSV"]
    B -->|Multiple eligible names or dates| D["Show the model the crop and candidates"]
    B -->|Insufficient or conflicting evidence| E["Leave the field blank and record the reason"]
    D -->|Valid choice| C
    D -->|NONE or failed check| E
```

- **Trade name.** PyMuPDF's drawing order helps identify the visible name next to `Handelsnaam` in section 1.1. For example, on the Bison sheet, `BIS CONTACT KIT TR BD 100ML*6 NLFR` covers an older name that's still in the raw PDF data.
- **Revision date.** The script checks labels on the same line as each date in the first-page header and returns the revision date as `dd/mm/yyyy`. In [this table](examples/table-date.pdf) the extracted text lists both headings before either date, so the model uses the column layout to tell them apart.
- **Hazard codes.** A regular expression collects H and EUH codes in section 2.2, keeping each code once in document order. Reading up to section 2.3 catches Bison's EUH066 on the next page. This field never uses the model.

## Assessment details

### Results

All nine values matched what was visible on the supplied sheets. With the default settings the pipeline [processed all three PDFs](logs/20261213-215751-auto.log) in 0.21 seconds without calling the model. [Running it again with `--llm on`](logs/20261213-215909-on.log) took 141.8 seconds and produced the same CSV.

Four of the six calls with `--llm on` gave the model a choice between values. It picked the visible trade name for both Griffon and Bison, and the revision date for Kroon-Oil (out of three dates) and Bison (out of two). All four were option B. For Kroon-Oil's name and Griffon's date it could only accept or reject the one value it was given.

The [example run](logs/20261213-215807-auto.log) took 61.3 seconds. The model picked the right date from the table (option A) and from the [Dutch sentence](examples/semantic-date.pdf) (option C), and the visible name in the [image example](examples/image-fallback.pdf) (option A).

I timed each run once with Python 3.12.5 and PyMuPDF 1.26.3 on Windows. The model ran remotely on the CPU of my self-hosted Linux server.

| Ollama setting | Value |
|---|---|
| Server version | 0.40.22 |
| Model | `qwen3-vl:2b-instruct` |
| Temperature / seed | 0 / 42 |
| Context window | 4096 tokens |
| Maximum output | 64 tokens |
| Thinking | Disabled |

### Why use an LLM here?

My first impression was that there would be no need for LLM processing, given the stated business rules and the sample input. The rules narrow down quite precisely what to look for and where to look for it, and the three supplied PDFs are so similarly structured that the same extraction logic works for all three.

When I started experimenting I did run into the issue with the hidden trade names, which I could mostly solve by looking at the order in which the PDF was drawn. What I found interesting was how difficult it can be to tell from the text alone whether you've actually got the right answer. If the script had returned `BISON KIT TRANSPARANT`, even a separate check to see whether that name appeared next to `Handelsnaam` in section 1.1 would have passed.

Having worked on ingesting all kinds of documents, up to 30 years old, I'd be hesitant to assume we'd see as little variation in a larger sample. PDFs are made for people to read visually. If you're lucky, the underlying text is structured in a way that's easy to process with code as well. In my experience you can't always rely on that, although if a supplier guarantees a certain level of quality and structure you can design your solution and choices around that assumption.

Going back to the visual nature of PDFs, for example, you would probably find the revision date just as easily if the supplier moved the label from the left of the date to just above it. That small change failed in an earlier version of my parser. It's simple to account for a layout like that once you've seen it. The question is where you draw the line and at what point the cost/benefit of adding more rules and exceptions stops making sense.

That's where I think a vision model could be useful. It can use both the semantics and the layout to work out which value belongs to a field. Whether that's worth the extra processing time and cost depends very much on how varied the actual input is. If the rest of the sheets look much like these three, there's very little to gain here.

### LLM implementation

Assuming we have a lot of documents to get through, throughput and cost (while maintaining a certain quality level) would weigh heavily in my choice of model. I could send every PDF in its entirety to GPT 6.3 Astra Ultracode, but for the trade name all I really want is for it to look at one line. I'd want to find the smallest model that can reliably answer that question. That's why I started with a 2B vision model and a small context window, only sending it the relevant cropped image.

One of my concerns with using a small model was how easily it might miss a detail like the difference between a `0` and an `O` in `GRF SILICONE S-200 TR CQ 300ML*12 L001`. The [prompt](llm.py) gives the model the names we found and asks which one it sees. The JSON schema limits the answer to a letter or `NONE`. This allows us to leverage the model's visual understanding while making sure it can't invent or mistype a value. It can still pick the wrong one, though.

While testing, I noticed that when given a single candidate, the model would sometimes pick it even when the image showed something entirely different. In [this example](examples/missing-candidate.pdf), the visible trade name is `Mareva Finish 24`, while the only name available in the text layer is `Mareva Basis 10`. Despite having the option to answer `NONE`, the model picked the latter.

For that reason, the script flags a single covered trade name for manual review without consulting the model. The same applies to a single unlabelled date.

### Assumptions and limitations

- **Trade name.** I kept the full name printed next to `Handelsnaam`, including quantities, given the requirement to extract it unchanged. I'd check with the relevant team whether they want the quantities as part of the name.
- **Revision date.** I've assumed day-first dates throughout. The script will happily read `03/04/2026` as April 3rd even if the supplier meant March 4th, so I'd ask which date formats to expect per supplier. The script only looks for the labels from the assignment plus the Dutch `herzien op` and `Datum herziening`, on the same line as the date. A label such as `Previous revision date` would still be read as the revision date, and a label placed above its date isn't recognised. Without a label, the model picks between the dates in the header, or the field goes to review if there's only one.
- **Hazard codes.** Griffon says `Niet van toepassing` under `Gevarenaanduidingen`, yet lists `EUH208` and `EUH210` under `Aanvullende gegevens`. I've included them anyway because the assignment asks for any matching codes in 2.2. I'd confirm whether these should go in the same field and how to handle suffixes like `H361f`, since they technically can exist according to the codes spec.

The script also expects selectable text, otherwise OCR or full model processing would be required. It also only recognises a limited set of Dutch and English labels. Also, only trade names are checked for overlays.

### Next steps

Mainly getting more clarity on the larger set of input. This will inform all design decisions.

- **Labelled sample.** Collect a sample of sheets from different suppliers and languages, and record the correct values for each. For every field, count how often a wrong value would go through and how often someone has to check it manually.
- **Open questions.** Settle the points under assumptions with the relevant team, i.e. quantities in the name, supplemental `EUH` codes, suffixed codes and date formats.
- **Model reliability.** Before relying on the model, check on that sample whether its answer changes when the candidates are listed in a different order, and whether it answers `NONE` when the right value is missing.
- **Overlays.** Apply the drawing order check to dates and hazard codes as well, if the sample shows overlays there too.

### AI assistance

I used Codex for collaborative brainstorming regarding solution design. Also for some core implementation details and most of the testing implementation.
All output was manually reviewed, tested and approved.
