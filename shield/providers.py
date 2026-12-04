# Engineered by uncoalesced
"""Model backends behind one seam. Reasoners speak the OpenAI chat protocol: GPT-6 Luna (OpenAI) and NVIDIA NIM differ only
in base_url/key/model. Gemini is the 'perceive' backend (audio + images -> text) because Luna takes no audio.
Order and choice: SHIELD_PROVIDER = auto | openai | nim. Keys only from env: OPENAI_API_KEY, NVIDIA_API_KEY, GEMINI_API_KEY."""
import base64
import json
import os
from dataclasses import dataclass
from typing import Optional


class ProviderError(RuntimeError):
    pass


@dataclass
class Reasoner:
    name: str
    base_url: Optional[str]
    key: str
    model: str
    vision: bool
    effort: bool = False          # sends reasoning_effort (GPT-6 family). Chat Completions only allows tools with effort 'none'

    def chat(self, messages, tools=None, images=None, effort="none", max_tokens=900, timeout=25):
        """-> {"content": str, "tool_calls": [{"id","name","args"}], "message": assistant message dict (to append to history)}"""
        from openai import OpenAI
        msgs = [dict(m) for m in messages]
        if images:
            if not self.vision:
                raise ProviderError(f"{self.name} model has no vision")
            parts = [{"type": "text", "text": msgs[-1]["content"]}] + [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}
                for data, mime in images]
            msgs[-1] = {**msgs[-1], "content": parts}
        if self.effort:
            kw = {"model": self.model, "messages": msgs, "max_completion_tokens": max_tokens,
                  "extra_body": {"reasoning_effort": effort}}
        else:
            kw = {"model": self.model, "messages": msgs, "max_tokens": max_tokens, "temperature": 0.2}
        if tools:
            kw["tools"] = [{"type": "function", "function": t} for t in tools]
        try:
            r = OpenAI(api_key=self.key, base_url=self.base_url, timeout=timeout, max_retries=0).chat.completions.create(**kw)
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        m = r.choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "args": json.loads(c.function.arguments or "{}")}
                 for c in (m.tool_calls or [])]
        msg = {"role": "assistant", "content": m.content or ""}
        if calls:
            msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": json.dumps(c["args"])}} for c in calls]
        return {"content": m.content or "", "tool_calls": calls, "message": msg}


def reasoners() -> list:
    """Configured reasoners in preference order (primary first, the other as fallback)."""
    pref = os.environ.get("SHIELD_PROVIDER", "auto")
    out = []
    if os.environ.get("OPENAI_API_KEY"):
        out.append(Reasoner("openai", os.environ.get("OPENAI_BASE_URL"), os.environ["OPENAI_API_KEY"],
                            os.environ.get("OPENAI_MODEL", "gpt-6-luna"), vision=True, effort=True))
    if os.environ.get("NVIDIA_API_KEY"):
        out.append(Reasoner("nim", os.environ.get("NIM_BASE_URL", "https://integrate.api.nvidia.com/v1"),
                            os.environ["NVIDIA_API_KEY"],
                            os.environ.get("NIM_MODEL", "nvidia/nemotron-3-ultra-550b-a55b"),   # confirm exact id on build.nvidia.com
                            vision=os.environ.get("NIM_VISION") == "1"))
    if pref == "nim":
        out.sort(key=lambda r: r.name != "nim")
    return out


def perceive(data: bytes, mime: str) -> str:
    """Audio or image -> faithful text (transcription / OCR) via Gemini. Luna has no audio, so this is the audio path."""
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        raise ProviderError("no GEMINI_API_KEY: paste the transcript instead, or set a key for audio/screenshot input")
    from google import genai
    from google.genai import types
    prompt = ("Transcribe this audio faithfully, keeping the original language and any Hinglish, digits and spelled-out ids. "
              if mime.startswith("audio") else
              "Read all text in this image faithfully (OCR), including numbers, UPI ids, links and sender names. ") + \
             "Output only the text, no commentary."
    try:
        r = genai.Client().models.generate_content(
            model=os.environ.get("SHIELD_PERCEIVE_MODEL", "gemini-2.5-flash"),
            contents=[prompt, types.Part.from_bytes(data=data, mime_type=mime)])
    except Exception as e:
        raise ProviderError(f"gemini: {type(e).__name__}: {e}") from e
    return (r.text or "").strip()
