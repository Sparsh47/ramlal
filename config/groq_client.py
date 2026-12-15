import os
from functools import lru_cache

from dotenv import load_dotenv
from groq import Groq

load_dotenv()

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


@lru_cache(maxsize=1)
def _client() -> Groq:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise RuntimeError("Set GROQ_API_KEY to enable Groq requests")
    return Groq(api_key=key, timeout=30, max_retries=1)


def ask_hermes(prompt: str, system: str = "You are a helpful assistant") -> str:
    response = _client().chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": system,
            },
            {
                "role": "user",
                "content": prompt,
            }
        ]
    )

    if not response.choices or not response.choices[0].message.content:
        raise ValueError("Groq returned no content")
    return response.choices[0].message.content.strip()
