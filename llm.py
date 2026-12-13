"""Ask Ollama to select an existing PDF value from a small image crop."""

import json
import logging
import os
from time import perf_counter

log = logging.getLogger(__name__)

MODEL = os.getenv("OLLAMA_MODEL", "qwen3-vl:2b-instruct")
BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
SETTINGS = {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 64}

PROMPTS = {
    "trade name": (
        "Choose the ID of the candidate that exactly matches the VISIBLE trade name "
        "(Handelsnaam, Trade name or Product name) in the image. "
        "Ignore separate product identifiers."
    ),
    "revision date": (
        "The image shows the header of a safety data sheet. Choose the ID of the "
        "candidate that is the revision date, the date the content was last revised. "
        "Print dates and first issue dates are not revision dates."
    ),
}


def choose(field: str, image: bytes, candidates: list[str]) -> str:
    """Return the original text so the model never has to transcribe a value."""
    from ollama import Client

    choices = {chr(ord("A") + i): value for i, value in enumerate(candidates)}
    prompt = (
        f"{PROMPTS[field]} If none matches or the answer is unclear, choose NONE. "
        f"Return only the choice as JSON. Candidates: {json.dumps(choices)}"
    )

    # NONE allows for unnacounted for edgecases.
    schema = {
        "type": "object",
        "properties": {"choice": {"type": "string", "enum": [*choices, "NONE"]}},
        "required": ["choice"],
        "additionalProperties": False,
    }
    message = {"role": "user", "content": prompt, "images": [image]}

    log.info("Asking %s for %s | candidates=%s", MODEL, field, choices)
    started = perf_counter()
    try:
        with Client(host=BASE_URL, timeout=90) as client:
            response = client.chat(
                model=MODEL,
                messages=[message],
                format=schema,
                options=SETTINGS,
                think=False,
            )
    except Exception as exc:
        log.error("Ollama %s | %s: %s", field, type(exc).__name__, exc)
        raise ValueError(f"Ollama request failed ({type(exc).__name__})") from exc
    finally:
        log.info("Ollama %s | elapsed=%.3fs", field, perf_counter() - started)

    # Check the returned ID locally even though decoding uses a JSON schema.
    try:
        answer = json.loads(response.message.content or "")
    except json.JSONDecodeError as exc:
        raise ValueError("Ollama returned invalid JSON") from exc

    choice = answer.get("choice") if isinstance(answer, dict) else None
    log.info("Model choice for %s = %r", field, choice)

    if choice == "NONE":
        raise ValueError(f"No candidate clearly matches the {field}")
    if not isinstance(choice, str) or choice not in choices:
        raise ValueError("Model returned an unknown candidate ID")

    return choices[choice]
