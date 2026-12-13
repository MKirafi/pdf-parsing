# Practical assessment: Extracting product information from safety data sheets

## Background

The company sells and stocks a wide range of technical products, including chemicals that may be classified as dangerous goods.

If a warehouse incident occurs, the fire department needs to know which products are present, their quantities and their locations to plan a response that minimizes risks and damage.

To support this, we need to prepare product information and combine it with live inventory data. This assignment covers extracting a small subset of the product master data. Linking inventory records, integrating with the master data management system and building reports are outside the scope.

## Your task

Safety Data Sheets (SDSs) contain information about chemical products, their hazards, safe handling and emergency measures.

You will receive three examples of real SDSs linked to three different products.

Build a small, reusable **Python pipeline to extract information from the supplied SDS documents for subsequent import into a master data management system**.

## What to extract

Extract the following  attributes from each document:

| Field | Definition | Where to find it | Requirements |
| --- | --- | --- | --- |
| **Trade name** | The commercial name of the product, exactly as written. Exclude UFI and other product identifiers. | Section **1.1 — Product identifier**, usually labelled “Trade name,” “Product name” or “Handelsnaam.” | Extract the trade name without changing it, in the original language of the SDS. |
| **Revision date** | The date of the latest SDS revision. | Usually in the document header. Look for “Revision date,” “Date of revision” or “Revisiedatum.” | Return it in a standardized format dd/mm/yyyy |
| **Hazard statements of the mixures** | The hazard codes, in the format H{\d{3}} or EUH{\d{3}},  are standardized codes that describe the nature and severity of potential dangers. | Section **2.2 — Label elements**, under “Hazard statements” or “Gevarenaanduidingen.” | Extract the list of H-codes, comma separated. |

Where requirements are ambiguous or incomplete, make reasonable assumptions, document your decisions and identify what you would clarify with stakeholders before production.

## What to submit

### 1. Code

Provide a Git repository containing the source code, dependency information and instructions for running the pipeline.

### 2. Extracted data

Provide the resulting structured data for all three documents in your chosen schema. JSON, CSV, a db or another suitable format is acceptable.

### 3. Logs and run information

Include logs from your extraction runs that allow us to understand what ran and investigate failures. 

### 4. Documentation

Include a concise Markdown file in the repository covering:

- How the solution works and how to run it.
- Decisions made, assumptions and the reasons behind them.
- Known limitations.
- Run details: model name, version/tag, runtime/platform, relevant settings (temperature, context window), and prompt design.
- If assignment runs out of 4 hour limit (see Assignment rules) before you finalize it, further implementation plan.

Keep the documentation proportionate to the time limit; a short, specific explanation is sufficient.

## Assignment rules

You have **seven days** to submit the assignment, working at a time convenient for you.

Please spend **no more than four hours** on the assignment. If you reach the time limit, submit what you have and explain what you would do next. Incomplete work with explanation and clear priorities is totally acceptable.

You may choose your approach, models and libraries. Local models, including models run through Ollama, are an option - we recognize the limitations of small local models and will take those constraints into account when assessing results. Purchasing access or having special hardware is not expected. 

**AI coding assistants and agents are allowed.** Briefly describe how you used them and how you verified their output. You are responsible for the submitted solution and should be prepared to explain its behaviour, decisions and limitations.

 Focus on a clear, maintainable prototype. A user interface, production infrastructure and an extensive comparison of models are not required.

