# PDF Accessibility OpenAI

Uses OpenAI models (cloud) to write alternate text for figures and formulas, table summaries and MathML for formulas. Requires an OpenAI API key; the rendered tags (or the MathML) are sent to OpenAI. For PDF output without watermarks, a **PDFix SDK** license is required.

## Table of Contents

- [PDF Accessibility OpenAI](#pdf-accessibility-openai)
  - [Getting started](#getting-started)
  - [Usage](#usage)
  - [Commands](#commands)
  - [Arguments](#arguments)
  - [Params JSON](#params-json)
  - [How it works](#how-it-works)
  - [Exit codes](#exit-codes)
  - [Examples](#examples)
  - [Help \& support](#help--support)
  - [Licenses](#licenses)

## Getting started

You need Docker installed and an OpenAI API key. The first run downloads the image and may take longer than later runs.

## Usage

Mount a folder into the container and run a subcommand:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest <command> [options]
```

## Commands

- `generate-alt-text`: Alternate text for figures and formulas (PDF → PDF, image → TXT, MathML XML → TXT)
- `generate-table-summary`: Table summaries (PDF → PDF, image → TXT)
- `generate-mathml`: MathML for formulas (PDF → PDF, image → XML)

The output extension selects the mode: `.pdf` processes the tags of a tagged PDF, `.txt` / `.xml` processes one image (JPG, JPEG, PNG or BMP) or, for `generate-alt-text`, one MathML XML file.

## Arguments

### Common (all three commands)

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--openai-key` | yes | String | OpenAI API key |
| `--input`, `-i` | yes | Path to `.pdf`, image or `.xml` as supported by the command | Input file |
| `--output`, `-o` | yes | Path to `.pdf`, `.txt` or `.xml` as supported by the command | Output file; its folder must exist |
| `--password` | no | String (default: empty) | Password to open a password-protected PDF |
| `--model` | no | One of `chat-latest`, `gpt-4.1`, `gpt-4.1-mini`, `gpt-4o`, `gpt-4o-mini`, `gpt-5`, `gpt-5-mini`, `gpt-5-nano`, `gpt-5.2`, `gpt-5.4-mini`, `gpt-5.4-nano`, `gpt-5.5`, `gpt-5.6-luna`, `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-6-astra`, `o3` (default `gpt-4o-mini`) | OpenAI model; your OpenAI project must have access to it |
| `--prompt` | no | Text (default: prompt of the command, see `prompts/`) | Your own prompt; `{lang}` and `{math_ml_version}` are replaced |
| `--params` | no | Path to a `.json` file | Tag filter for PDF → PDF (see [Params JSON](#params-json)) |
| `--overwrite` | no | Boolean (default `false`) | PDF → PDF: replace existing alternate text / summary / MathML of the same version |
| `--tags-count` | no | Integer (default `2`) | PDF → PDF: surrounding tags added to the prompt as context, half before and half after the tag |
| `--zoom` | no | Float 1.0–4.0 (default `2.0`) | PDF → PDF: zoom level for rendering each tag into an image |
| `--name` | no | String | PDFix license name (PDF → PDF) |
| `--key` | no | String | PDFix license key (PDF → PDF) |
| `--verbose`, `-v` | no | Boolean (default `false`) | Also log prompts and answers |

### `generate-alt-text` and `generate-table-summary`

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--lang` | no | Language name (default `English`) | Language of the answer, for example `German` or `Slovenčina` |

### `generate-mathml`

| Option | Required | Type / expected value | Description |
|---|:---:|---|---|
| `--mathml-version` | no | One of `mathml-1`, `mathml-2`, `mathml-3`, `mathml-4` (default `mathml-4`) | MathML version asked from OpenAI; also the name of the associated file (`mathml-4.xml`) |

## Params JSON

`--params` points to a JSON array of parameter objects. Each object has at least `name` and `value`; the CLI reads those fields to decide which tags to process (PDF → PDF only).

### `tag_names`

`tag_names` is an ECMAScript regular expression matching tag names, or a template `tag_update` object.

Example (`examples/params_alt_text.json`) — match `Figure` or `Formula` tags:

```json
[
    {
        "title": "Tags",
        "desc": "Specify the tags using a ECMAScript regular expression or define them by template tag_update",
        "name": "tag_names",
        "type": "tag",
        "value": "Figure|Formula",
        "values": [
            {
                "desc": "All tags",
                "value": ".*"
            }
        ]
    }
]
```

Use `"value": ".*"` to match all tags. Command-specific defaults when `--params` is omitted:

| Command | Default `tag_names` |
|---|---|
| `generate-alt-text` | `Figure\|Formula` |
| `generate-table-summary` | `Table` |
| `generate-mathml` | `Formula` |

## How it works

- **PDF → PDF:** every tag matching `tag_names` (tags inside a matching tag are not visited) is rendered from its first page at `--zoom` into a JPEG and sent to OpenAI with the prompt and the text of the surrounding tags (`--tags-count`). Without `--overwrite`, tags that already have alternate text, a table summary or a MathML associated file of the version are skipped. Tags without a page or bounding box are skipped with a warning.
- **Results in the PDF:** alternate text goes to the tag's `Alt`; the table summary to the `Summary` attribute of the `Table` attribute object; MathML to an associated file (AF) of the tag: file `mathml-<n>.xml`, AFRelationship `Supplement`, subtype `application/mathml+xml`, added as the first AF and created by PDFix SDK like in PDFix Desktop.
- **MathML is checked:** code fences and text around the `math` element are removed, named entities such as `&lambda;` are replaced with their characters, the MathML namespace is added and the formula is wrapped in `semantics` with the annotation `Generated by OpenAI`. An answer without well-formed MathML leaves the tag unchanged (PDF, warning) or fails with error 35 (image → XML).
- **Errors in PDF → PDF:** an error of one tag (an OpenAI request error 30, invalid MathML 35, no text 36, rendering 23) is logged as a warning and the next tag is processed; the log ends with the number of unchanged tags. Errors that would fail for every tag (31 key, 32 quota, 33 service or connection, 34 model) stop the run, and no output is saved.
- **Image / XML → file:** the image (or MathML) is sent with the prompt of the command; the answer is saved as it is (MathML checked as above). An empty answer fails with error 36.
- **Language:** `--lang` is put into the prompt; the language names offered in PDFix Desktop (for example `Slovenčina`) are sent together with their English name.
- **Checks before processing:** output extension (17) and folder (13), input (14 / 15 / 16), zoom (18), params (11 / 12), OpenAI key (19), then the PDFix license.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success (PDF → PDF also when some tags were not changed, see the warnings) |
| 1 | Unexpected error (`Failed to run the program:` + traceback) |
| 10 | Invalid arguments or no command |
| 11 | Invalid regex or template in `tag_names` |
| 12 | Missing or invalid params file / parameters |
| 13 | Output folder does not exist |
| 14 | Input file is not an existing PDF |
| 15 | Input file is not an existing, readable image (JPG, JPEG, PNG or BMP) |
| 16 | Input file is not an existing MathML XML file |
| 17 | Wrong output extension (`.pdf` or `.txt` for `generate-alt-text` / `generate-table-summary`, `.pdf` or `.xml` for `generate-mathml`) |
| 18 | Zoom is not between 1.0 and 4.0 |
| 19 | OpenAI API key is missing |
| 20–27 | PDFix SDK errors (20 initialize, 21 activate, 22 authorize, 23 render, 24 open, 25 save, 26 no tags, 27 load template); the SDK error is logged on its own line |
| 30 | OpenAI request error (with the OpenAI message) |
| 31 | OpenAI API key is not valid |
| 32 | OpenAI rate limit or quota exceeded |
| 33 | OpenAI service unavailable or not reachable |
| 34 | OpenAI model is not available for the API key |
| 35 | OpenAI did not return valid MathML |
| 36 | OpenAI returned no text |
| 37 | PDF is password-protected (remove the password, or pass it with `--password`) |

## Examples

Alternate text for Figure and Formula tags:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest \
  generate-alt-text --openai-key "${OPENAI_API_KEY}" \
  --name "${LICENSE_NAME}" --key "${LICENSE_KEY}" \
  -i /data/input.pdf -o /data/output.pdf \
  --params /data/examples/params_alt_text.json --lang German --overwrite true
```

Table summaries in a PDF:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest \
  generate-table-summary --openai-key "${OPENAI_API_KEY}" \
  --name "${LICENSE_NAME}" --key "${LICENSE_KEY}" \
  -i /data/input.pdf -o /data/output.pdf
```

MathML for Formula tags, rendered at zoom 3:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest \
  generate-mathml --openai-key "${OPENAI_API_KEY}" \
  --name "${LICENSE_NAME}" --key "${LICENSE_KEY}" \
  -i /data/input.pdf -o /data/output.pdf --zoom 3.0 --mathml-version mathml-3
```

MathML from a formula image, then alternate text from that MathML:

```bash
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest \
  generate-mathml --openai-key "${OPENAI_API_KEY}" -i /data/formula.jpg -o /data/formula.xml
docker run --rm -v "$(pwd)":/data -w /data pdfix/pdf-accessibility-openai:latest \
  generate-alt-text --openai-key "${OPENAI_API_KEY}" -i /data/formula.xml -o /data/formula.txt
```

## Help & support

For PDFix SDK licensing or issues, contact `support@pdfix.net`.

## Licenses

- [PDFix Terms](https://pdfix.net/terms)
- [OpenAI policies](https://openai.com/policies/)
