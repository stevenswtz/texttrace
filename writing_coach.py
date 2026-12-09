"""Local writing feedback, protected edits, and a bounded generation interface."""
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from html import escape
from importlib.util import find_spec
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import threading
from typing import Protocol
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from local_tools import writing_feedback

MAX_PASSAGE = 1800
from dataset import MAX_CHARS

MAX_DRAFT = MAX_CHARS
LEVELS = (
    "Light Edit",
    "Natural Academic Rewrite",
    "Structural Revision",
)
STYLES = ("Natural Undergraduate English", "Formal Academic English", "Simple and Clear English")
STYLE_GUIDANCE = (
    "Use ordinary, precise undergraduate English. Keep first person when the author uses it.",
    "Use precise academic phrasing and explicit logical connections. Avoid inflated vocabulary.",
    "Use direct wording and shorter sentences where helpful. Keep technical terms that carry meaning.",
)
DIRECTIVES = (
    "Fix clear errors or redundant wording only. Keep the order and most of the wording.",
    "Remove fillers, fix awkward grammar and clarify the author's reasoning with the smallest useful edit.",
    "Make the main claim easy to find. Group supporting points and make their relationship explicit.",
)
REFERENCE_HEADING = re.compile(r"^\s*(?:references|bibliography|works cited)\s*(?:[:\r\n]|$)", re.I)
PROTECTED = re.compile(
    r'https?://[^\s<>]+|“[^”\n]+”|"[^"\n]+"|‘[^’\n]+’|(?<!\w)\x27[^\x27\n]+\x27(?!\w)'
    r'|\[[^\]\n]*\d[^\]\n]*\]|\([^()\n]*\b(?:1[5-9]|20)\d{2}[a-z]?[^()\n]*\)'
    r'|\$\$[\s\S]+?\$\$|\$[^$\n]+\$|[`][^`\n]+[`]'
    r'|\b\w+(?:\s*[=±×÷^≤≥≠<>]\s*[\w.()+*/−-]+)+'
    r'|(?<!\w)[−+-]?\d+(?:[.,:/−–-]\d+)*(?:[ \t]?(?:°[CF]|%|ms\b|kg\b|mL\b|mg\b|km\b|Hz\b|°))?'
    r'|\b[A-Z]{2,}[A-Z0-9]*\b|\b[A-Z][a-z]+(?:[ -]+[A-Z][a-z]+)+\b'
)
GEOGRAPHIC = r"\b(?:town|city|village|county|district|province|municipal|regional|rural|urban|suburban|domestic|overseas|local)\b"
MARKER = re.compile(r"\[\[KEEP_\d+\]\]")
EDIT_RULES = (
    (r"\bin order to\b", "to", "Use a shorter expression for purpose."),
    (r"\bdue to the fact that\b", "because", "State the cause directly."),
    (r"\bin spite of the fact that\b", "although", "Replace wordy concession with 'although'."),
    (r"\bat this point in time\b", "now", "Use a shorter time expression."),
    (r"\bin the event that\b", "if", "Use 'if' instead of wordy conditional phrasing."),
    (r"\bfor the purpose of\b", "for", "Use 'for' for a cleaner expression of purpose."),
    (r"\bhas the ability to\b", "can", "Replace wordy modal phrasing with 'can'."),
    (r"\bhave the ability to\b", "can", "Replace wordy modal phrasing with 'can'."),
    (r"\ba large number of\b", "many", "Use a more direct quantifier."),
    (r"\bin close proximity to\b", "near", "Use 'near' instead of wordy spatial phrasing."),
    (r"\bmake a decision\b", "decide", "Use the stronger verb directly."),
    (r"\btake into consideration\b", "consider", "Use the direct verb 'consider'."),
    (r"\butilize\b", "use", "Prefer plain verb 'use' over 'utilize'."),
    (r"\butilizes\b", "uses", "Prefer plain verb 'uses' over 'utilizes'."),
    (r"\butilizing\b", "using", "Prefer plain verb 'using' over 'utilizing'."),
    (r"\bwith regard to\b", "regarding", "Tighten prepositional phrase."),
    (r"\ba total of\s+(?=\d)", "", "The number already gives the total."),
    (r"\b(the|a|an|of|to)\s+\1\b", r"\1", "Check the adjacent repeated word."),
)
MODEL_DIR = Path(__file__).resolve().parent / "data/v32/parallel/model"
MODEL_NAME = "Qwen3-4B (MLX, local)"
_GENERATION_SLOT = threading.Lock()


@dataclass(frozen=True)
class Feedback:
    passage: str
    reason: str
    revision: str
    change: str


def paragraph_spans(text):
    start = 0
    for separator in re.finditer(r"(?:\r?\n)[ \t]*(?:\r?\n)(?:[ \t]*\r?\n)*", text):
        if text[start:separator.start()].strip():
            yield start, separator.start()
        start = separator.end()
    if text[start:].strip():
        yield start, len(text)


def feedback(text):
    """Heuristics flag a passage for review. Only narrow copyedits provide replacement prose."""
    protections = [m.span() for m in PROTECTED.finditer(text)]
    findings = []
    for pattern, replacement, reason in EDIT_RULES:
        for match in re.finditer(pattern, text, re.I):
            if any(match.start() < end and start < match.end() for start, end in protections):
                continue
            change = match.expand(replacement)
            if match.group()[0].isupper():
                change = change[:1].upper() + change[1:]
            findings.append(Feedback(match.group(), reason, change or "(remove)", "Shorten wording."))
            if len(findings) >= 8:
                break
        if len(findings) >= 8:
            break
    for pattern, reason, action in (
        (r"\b(?:many (?:people|things|ways)|various factors|very important|a significant impact)\b",
         "This wording may be too broad for readers to evaluate.", "Name the specific group, effect or factor you mean."),
        (r"\b(?:clearly|obviously|undoubtedly|proves that|studies show)\b",
         "The strength of the claim may exceed the evidence stated here.", "Add evidence you can verify, qualify the claim or describe your reasoning."),
        (r"\b(?:therefore|thus|consequently)\b",
         "Check whether the previous claim actually supports this inference.", "Explain the link between the premise and the conclusion."),
        (r"\b(?:in today's world|it is worth noting that|furthermore|moreover|in conclusion)\b",
         "This transition may add little information.", "State the relationship to the previous idea directly."),
        (r"\b(?:gonna|kinda|sorta|whilst|henceforth)\b",
         "This change in register may stand out in the surrounding prose.", "Check how the expression fits your audience and voice."),
    ):
        match = re.search(pattern, text, re.I)
        if match:
            findings.append(Feedback(match.group(), reason, "Author input needed", action))
    longest = max(re.split(r"(?<=[.!?])\s+", text), key=lambda s: len(s.split()))
    if len(longest.split()) > 32:
        findings.append(Feedback(longest, "This sentence carries several ideas or details.",
                                 "Author input needed", "Consider separating the main claim from its qualification or example."))
    for repeated in writing_feedback(text)["repeated_phrases"][:3]:
        phrase = repeated["phrase"]
        original_match = re.search(r"\b" + r"\W+".join(map(re.escape, phrase.split())) + r"\b", text, re.I)
        if original_match:
            findings.append(Feedback(original_match.group(), f"This phrase appears {repeated['count']} times.",
                                     "Author input needed", "Remove redundant uses; retain repeated technical terms if needed."))
    return findings


def light_edit(text, locked=()):
    masked, values = protect(text, locked)
    for pattern, replacement, _ in EDIT_RULES:
        def replace(match):
            revised = match.expand(replacement)
            return revised[:1].upper() + revised[1:] if match.group()[0].isupper() else revised
        if "(?=\\d)" in pattern:
            pattern = pattern.replace(r"(?=\d)", r"(?=\[\[KEEP_)")
        masked = re.sub(pattern, replace, masked, flags=re.I)
    return restore(masked, values)


def protected_pattern(locked):
    literals = [re.escape(term) for term in sorted(locked, key=len, reverse=True)]
    return re.compile("|".join([*literals, PROTECTED.pattern]))


def protect(text, locked=()):
    if MARKER.search(text):
        raise ValueError("This passage contains reserved edit markers.")
    values = []
    def replace(match):
        values.append(match.group())
        return f"[[KEEP_{len(values) - 1}]]"
    return protected_pattern(locked).sub(replace, text), values


def restore(revised, values):
    required = [f"[[KEEP_{i}]]" for i in range(len(values))]
    actual = MARKER.findall(revised)
    if actual != required:
        missing = [value for marker, value in zip(required, values) if marker not in actual]
        detail = " Missing: " + ", ".join(repr(value[:65]) for value in missing[:4]) if missing else ""
        raise ValueError("The draft changed, omitted or rearranged protected text." + detail)
    return MARKER.sub(lambda match: values[int(match.group()[7:-2])], revised)



_AUXILIARY_TENSE = {
    "am": "present", "is": "present", "are": "present", "was": "past", "were": "past",
    "has": "present", "have": "present", "had": "past",
    "do": "present", "does": "present", "did": "past",
}
_AUXILIARY_FAMILIES = ({"am", "is", "are", "was", "were"}, {"has", "have", "had"}, {"do", "does", "did"})


def changed_auxiliary_tense(original, revision):
    """Flag a local tense substitution bounded by unchanged words."""
    before, after = (re.findall(r"\b[\w]+(?:[’'][\w]+)?\b", text.casefold()) for text in (original, revision))
    for op, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op != "replace" or b-a != 1 or d-c != 1 or not a or not c or b == len(before) or d == len(after):
            continue
        source, target = before[a], after[c]
        if before[a-1] != after[c-1] or before[b] != after[d]:
            continue
        if any({source, target} <= family for family in _AUXILIARY_FAMILIES):
            if _AUXILIARY_TENSE[source] != _AUXILIARY_TENSE[target]:
                return source, target
    return None



_QUANTITY_FOLLOWER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)*)\s+([a-z][a-z-]*)\b", re.I)


def reassigned_quantities(original, revision):
    """Detect reordered values attached to the same set of following words."""
    before, after = (Counter(_QUANTITY_FOLLOWER.findall(text.casefold())) for text in (original, revision))
    if before == after or len(before) < 2:
        return False
    return all(Counter(pair[column] for pair in before.elements()) ==
               Counter(pair[column] for pair in after.elements()) for column in (0, 1))


def check_revision(original, revision, locked=()):
    if not revision.strip() or len(revision) > MAX_PASSAGE * 2:
        raise ValueError("The draft is empty or too long.")
    before_protected = Counter(PROTECTED.findall(original))
    after_protected = Counter(PROTECTED.findall(revision))
    changed = list((before_protected - after_protected) + (after_protected - before_protected))
    changed.extend(term for term in locked if original.count(term) != revision.count(term))
    if changed:
        raise ValueError("The draft changed protected content: " + ", ".join(repr(item[:65]) for item in changed[:4]))
    if re.search(r"(?im)^\s*(?:revised (?:paragraph|text|version)|here is (?:the|a) revised)\s*[:\n]", revision):
        raise ValueError("The model returned commentary instead of just the revised passage.")
    if revision.lstrip().startswith(("{", "```")):
        raise ValueError("The model returned structured content instead of revised prose.")
    modality = re.compile(r"\b(?:propos(?:al|e|ed)|recommend(?:ation|s|ed)?)\b", re.I)
    if modality.search(original) and not modality.search(revision):
        raise ValueError("The draft removed wording that marked a proposal or uncertainty.")
    for name, pattern in (
        ("Negation", r"\b(?:not|never|no|without|cannot|neither|nor)\b|n[’']t\b"),
        ("Modal wording", r"\b(?:must|should|shall|would|could|can|may|might|will)\b"),
        ("Time reference", r"\b(?:before|after|during|until|since|formerly|currently|yesterday|today|tomorrow|(?:last|next|this)\s+(?:week|month|year|summer|winter|spring|autumn|fall|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))\b"),
        ("Geographic qualifier", GEOGRAPHIC),
    ):
        before_count = Counter(re.findall(pattern, original.lower()))
        after_count = Counter(re.findall(pattern, revision.lower()))
        if before_count != after_count:
            removed = ", ".join((before_count - after_count).elements()) or "none"
            added = ", ".join((after_count - before_count).elements()) or "none"
            raise ValueError(f"{name} changed. Removed: {removed}. Added: {added}.")
    if reassigned_quantities(original, revision):
        raise ValueError("The draft reassigned numerical values to different terms.")
    tense = changed_auxiliary_tense(original, revision)
    if tense:
        raise ValueError(f"Verb tense changed from {tense[0]!r} to {tense[1]!r}.")
    normalized = [" ".join(part.lower().split()) for part in sentences(revision)]
    repeated = Counter(part for part in normalized if len(part) >= 25)
    prior = Counter(" ".join(part.lower().split()) for part in sentences(original))
    if any(count > 1 and count > prior[part] for part, count in repeated.items()):
        raise ValueError("The model introduced a repeated sentence.")
    words = lambda value: set(re.findall(r"\b[\w'-]+\b", value.lower()))
    before, after = words(original), words(revision)
    notes = []
    if before and len(before & after) / len(before) < .55:
        notes.append("Much of the wording changed. Review each claim and technical term closely.")
    if len(revision) > len(original) * 1.5 or len(revision) < len(original) * .6:
        notes.append("The passage length changed substantially. Check for added or missing ideas.")
    for british, american in (("colour", "color"), ("centre", "center"), ("organise", "organize"),
                              ("neighbour", "neighbor"), ("behaviour", "behavior"), ("analyse", "analyze")):
        if (british in before and american in after and american not in before
                or american in before and british in after and british not in before):
            notes.append(f"Spelling variant changed between {british} and {american}. Review your preferred dialect.")
    return notes


class RewriteProvider(Protocol):
    name: str

    def generate(self, instruction: str, passage: str) -> str: ...


class CoachError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class LocalMLX:
    name = MODEL_NAME

    @staticmethod
    def availability():
        if not (MODEL_DIR / "model.safetensors").is_file():
            return "The local model files are missing. Rules-based feedback is available."
        if sys.platform != "darwin" or platform.machine() != "arm64" or find_spec("mlx_lm") is None:
            return "The model requires MLX-LM on Apple Silicon."
        return None

    def generate(self, instruction, passage):
        response = self.generate_many([(instruction, passage)])[0]
        if isinstance(response, ValueError):
            raise response
        return response

    def generate_many(self, requests):
        unavailable = self.availability()
        if unavailable:
            raise CoachError("unavailable", unavailable)
        if not 1 <= len(requests) <= 6:
            raise CoachError("batch_size", "Select between one and six passages.")
        if not _GENERATION_SLOT.acquire(blocking=False):
            raise CoachError("busy", "The local model is already revising a passage. Try again shortly.")
        try:
            env = {key: value for key, value in os.environ.items() if key in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT")}
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                       TOKENIZERS_PARALLELISM="false")
            payload = [{"instruction": instruction, "passage": passage} for instruction, passage in requests]
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("coach_mlx_worker.py")), str(MODEL_DIR)],
                input=json.dumps(payload), text=True, capture_output=True, timeout=min(180, 45 + 30 * len(payload)),
                env=env, check=False,
            )
            if result.returncode:
                raise CoachError("runtime", "Local generation failed. Check the pinned files, MLX installation and GPU access.")
            responses = json.loads(result.stdout)
            if not isinstance(responses, list) or len(responses) != len(payload):
                raise TypeError
            drafts = []
            for response in responses:
                if not isinstance(response, dict) or not isinstance(response.get("text"), str):
                    raise TypeError
                drafts.append(CoachError("truncated", "The model reached its output limit. Try a shorter passage.")
                              if response.get("truncated") else response["text"].strip())
            return drafts
        except subprocess.TimeoutExpired as exc:
            raise CoachError("timeout", "Local generation timed out. Try a shorter passage or smaller batch.") from exc
        except (OSError, TypeError, json.JSONDecodeError) as exc:
            raise CoachError("response", "Local generation returned an unreadable response.") from exc
        finally:
            _GENERATION_SLOT.release()


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class LocalOpenAICompat:
    """Loopback-only OpenAI-compatible local LLM provider (Ollama, LM Studio, llama.cpp).

    Configured via environment variables:
      - TEXTTRACE_LOCAL_LLM_URL (e.g. http://127.0.0.1:11434/v1)
      - TEXTTRACE_LOCAL_LLM_MODEL (default: llama3.2)
    Non-loopback URLs are rejected to preserve TextTrace's local-only privacy boundary.
    """

    def __init__(self, base_url=None, model=None, timeout=60):
        self.base_url = (base_url if base_url is not None else os.environ.get("TEXTTRACE_LOCAL_LLM_URL", "")).strip().rstrip("/")
        self.model = (model if model is not None else os.environ.get("TEXTTRACE_LOCAL_LLM_MODEL", "llama3.2")).strip() or "llama3.2"
        self.timeout = max(5, min(180, int(timeout)))
        self.name = f"local_openai_compat:{self.model}"

    @staticmethod
    def validate_loopback_url(url: str) -> str | None:
        if not url:
            return "TEXTTRACE_LOCAL_LLM_URL is not configured."
        from urllib.parse import urlparse
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return "Local LLM URL must use http or https."
        if (parsed.hostname or "").lower() not in _LOOPBACK_HOSTS:
            return "Refusing non-loopback LLM endpoint; TextTrace only allows 127.0.0.1, localhost, or ::1."
        return None

    def availability(self):
        return self.validate_loopback_url(self.base_url)

    def generate(self, instruction, passage):
        unavailable = self.availability()
        if unavailable:
            raise CoachError("unavailable", unavailable)
        from urllib import request as urlrequest, error as urlerror
        endpoint = self.base_url if self.base_url.endswith("/chat/completions") else f"{self.base_url}/chat/completions"
        body = json.dumps({
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": passage},
            ],
        }).encode("utf-8")
        req = urlrequest.Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlrequest.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            raise CoachError("runtime", f"Local OpenAI-compatible endpoint unreachable at {self.base_url}.") from exc
        try:
            data = json.loads(raw)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise TypeError("Empty content")
            return content.strip()
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise CoachError("response", "Local OpenAI-compatible endpoint returned an unexpected payload.") from exc


class CloudAPIProvider:
    """Opt-in BYOK Cloud LLM provider for Rewrite Studio (OpenAI, Claude, Gemini, OpenRouter).

    Only activated when the user explicitly supplies an API key in Settings or env vars.
    Keys stay strictly in memory and are never written to disk or logs.
    """

    PRESETS = {
        "openai": ("https://api.openai.com/v1", "gpt-4o"),
        "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
        "openrouter": ("https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4"),
        "claude": ("https://api.anthropic.com/v1/messages", "claude-sonnet-4-20250514"),
    }

    def __init__(self, provider_type: str = "openai", api_key: str = "", base_url: str = "", model: str = "", timeout: int = 60):
        self.provider_type = (provider_type or "openai").strip().lower()
        default_url, default_model = self.PRESETS.get(self.provider_type, self.PRESETS["openai"])
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or default_url).strip().rstrip("/")
        self.model = (model or default_model).strip()
        self.timeout = max(10, min(180, int(timeout)))
        self.name = f"cloud_{self.provider_type}:{self.model}"

    def availability(self):
        if not self.api_key:
            return "No Cloud API key configured. Enter your API key in Settings to enable Cloud Rewrite."
        if not self.base_url.startswith("https://"):
            return "Cloud API URL must use https://."
        return None

    def generate(self, instruction: str, passage: str, *, temperature: float = 0.85, max_tokens: int = 1024) -> str:
        unavailable = self.availability()
        if unavailable:
            raise CoachError("unavailable", unavailable)
        from urllib import request as urlrequest, error as urlerror

        if self.provider_type == "claude" or "api.anthropic.com" in self.base_url:
            endpoint = self.base_url if self.base_url.endswith("/messages") else f"{self.base_url}/messages"
            body = json.dumps({
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": min(1.0, float(temperature)),
                "system": instruction,
                "messages": [{"role": "user", "content": passage}],
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            }
        else:
            endpoint = self.base_url if self.base_url.endswith("/chat/completions") else f"{self.base_url}/chat/completions"
            body = json.dumps({
                "model": self.model,
                "temperature": min(1.3, float(temperature)),
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": passage},
                ],
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }

        req = urlrequest.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urlrequest.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urlerror.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
            raise CoachError("runtime", f"Cloud API error ({exc.code}): {err_body}") from exc
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            raise CoachError("runtime", f"Cloud API unreachable: {exc}") from exc

        try:
            data = json.loads(raw)
            if "content" in data and isinstance(data["content"], list):
                content = "".join(b.get("text", "") for b in data["content"] if isinstance(b, dict))
            else:
                content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise TypeError("Empty content")
            return content.strip()
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise CoachError("response", "Cloud API returned an unexpected payload.") from exc


def detect_loopback_llm(timeout: float = 0.35) -> dict | None:
    """Probe common loopback-only OpenAI-compatible servers (Ollama, LM Studio) with a tiny timeout."""
    from urllib import request as urlrequest, error as urlerror
    candidates = (
        ("Ollama (local)", "http://127.0.0.1:11434/v1"),
        ("LM Studio (local)", "http://127.0.0.1:1234/v1"),
    )
    for label, base_url in candidates:
        try:
            req = urlrequest.Request(f"{base_url}/models", method="GET")
            with urlrequest.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
                if models:
                    return {"label": label, "base_url": base_url, "models": models[:12], "default_model": models[0]}
        except (urlerror.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
            continue
    return None


def resolve_local_provider():
    """Return configured loopback OpenAI-compatible provider if set, else LocalMLX."""
    if os.environ.get("TEXTTRACE_LOCAL_LLM_URL", "").strip():
        return LocalOpenAICompat()
    return LocalMLX()


def sentences(text):
    # Require a likely sentence opening to avoid splitting decimal values or most abbreviations.
    return re.split(r'(?<=[.!?])\s+(?=[A-Z“"])', text)


def make_edit(text, level, has_provider, structural_approved=False, locked=(), lead_sentence=None,
              style=STYLES[0], voice="", context=""):
    if not text.strip() or len(text) > MAX_PASSAGE:
        raise ValueError(f"Select one passage of 1–{MAX_PASSAGE:,} characters.")
    if REFERENCE_HEADING.match(text):
        raise ValueError("Reference list paragraphs are preserved. Select a prose paragraph.")
    if level not in LEVELS or style not in STYLES:
        raise ValueError("Unknown rewrite level or writing style.")
    if level == LEVELS[2] and not structural_approved:
        raise ValueError("Approve drafting a structural revision first.")
    draft = text
    if lead_sentence is not None:
        parts = sentences(text)
        if level != LEVELS[2] or not 0 <= lead_sentence < len(parts):
            raise ValueError("Choose a valid lead sentence.")
        if lead_sentence:
            parts.insert(0, parts.pop(lead_sentence))
            draft = " ".join(parts)
    if not has_provider:
        if level == LEVELS[2] and lead_sentence:
            return draft
        if level != LEVELS[0]:
            raise ValueError("This level needs the local model. Use the feedback to revise manually.")
        return light_edit(text, locked)

    masked, protections = protect(draft, locked)
    if any(re.search(r"<\|[^\n]{1,45}\|>", data) for data in (masked, voice, context)):
        raise ValueError("The passage or style sample contains reserved model markers.")
    instruction = (
        DIRECTIVES[LEVELS.index(level)] + " " + STYLE_GUIDANCE[STYLES.index(style)] +
        " Edit only the target. Keep each author's claim, uncertainty, chronology and point of view. "
        "Keep every [[KEEP_n]] marker exactly once and in order. Preserve technical terms. "
        "Never invent facts, examples, sources, evidence, or experiences. "
        "If the target already works, leave it alone. Return only the revised target."
    )
    if voice:
        instruction += " Match only the style sample's sentence rhythm and level of formality. Never reuse its content."
    if context:
        instruction += " Use neighboring text only to resolve references or transitions. Do not import its claims."
    payload = json.dumps({"target": masked, **({"neighboring_text": context[:600]} if context else {}),
                          **({"own_voice_sample": voice[:800]} if voice else {})}, ensure_ascii=False)
    return (instruction, payload), protections


def reviewed_draft(original, generated, protections, level, locked, style):
    try:
        revision = restore(generated, protections)
        notes = check_revision(original, revision, locked)
    except ValueError as exc:
        if level != LEVELS[2]:
            raise
        # A failed structural draft never enters the editor. Offer a separately validated copyedit.
        revision = light_edit(original, locked)
        notes = check_revision(original, revision, locked)
        return revision, ["Structural draft withheld because it changed protected wording or failed validation. "
                          "This preview only contains rules-based copyedits.", str(exc), *notes]
    if level == LEVELS[1] and style == STYLES[0] and not feedback(original):
        before, after = original.split(), revision.split()
        # Require substantial shortening before suggesting edits to passages with no specific findings.
        if revision != original and len(after) >= .80 * len(before):
            return original, ["Kept the original because the draft mainly rephrased it without a clear editing need."]
    return revision, notes


def suggest(text, level, provider=None, structural_approved=False, locked=(), lead_sentence=None,
            style=STYLES[0], voice="", context=""):
    edit = make_edit(text, level, provider is not None, structural_approved, locked, lead_sentence, style, voice, context)
    if isinstance(edit, str):
        revision = edit
    else:
        request, protections = edit
        return reviewed_draft(text, provider.generate(*request), protections, level, locked, style)
    return revision, check_revision(text, revision, locked)


def suggest_batch(items, level, provider, structural_approved, locked, style, voice):
    """Draft up to six independent passages with one model initialization."""
    results, requests, waiting = {}, [], {}
    for idx, text, context in items:
        try:
            edit = make_edit(text, level, provider is not None, structural_approved, locked,
                             style=style, voice=voice, context=context)
            if isinstance(edit, str):
                results[idx] = (edit, check_revision(text, edit, locked))
            else:
                request, protections = edit
                waiting[idx] = (text, protections)
                requests.append(request)
        except ValueError as exc:
            results[idx] = exc
    if requests:
        try:
            answers = provider.generate_many(requests)
        except ValueError as exc:
            answers = [exc] * len(waiting)
        for (idx, (original, protections)), answer in zip(waiting.items(), answers):
            try:
                if isinstance(answer, ValueError):
                    raise answer
                results[idx] = reviewed_draft(original, answer, protections, level, locked, style)
            except ValueError as exc:
                results[idx] = exc
    return results


def revision_chunks(text, span):
    """Split an oversized paragraph only at sentence boundaries outside protected text."""
    start, end = span
    if end - start <= MAX_PASSAGE:
        return [span]
    passage = text[start:end]
    guards = [m.span() for m in PROTECTED.finditer(passage)]
    units = []
    left = 0
    for match in re.finditer(r'(?<=[.!?])\s+(?=[A-Z“"])', passage):
        if any(a < match.start() < b for a, b in guards):
            continue
        units.append((start + left, start + match.start()))
        left = match.end()
    if left < len(passage):
        units.append((start + left, end))
    # Group neighboring short sentences without trimming the internal separators.
    groups = []
    for a, b in units:
        if groups and b - groups[-1][0] <= MAX_PASSAGE:
            groups[-1] = (groups[-1][0], b)
        else:
            groups.append((a, b))
    return groups


def export_docx(text):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ET.register_namespace("w", ns)
    w = "{" + ns + "}"
    document = ET.Element(w + "document")
    body = ET.SubElement(document, w + "body")
    for block in re.split(r"\r?\n[ \t]*\r?\n", text):
        paragraph = ET.SubElement(body, w + "p")
        run = ET.SubElement(paragraph, w + "r")
        for i, line in enumerate(block.splitlines() or [""]):
            if i:
                ET.SubElement(run, w + "br")
            node = ET.SubElement(run, w + "t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
            node.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", line)
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True))
    return output.getvalue()


def diff_html(original, revision):
    before, after = (re.findall(r"\s+|\w+|[^\w\s]", text) for text in (original, revision))
    parts = ['<div style="white-space:pre-wrap;overflow-wrap:anywhere">']
    for tag, start, end, new_start, new_end in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        removed = escape("".join(before[start:end]))
        added = escape("".join(after[new_start:new_end]))
        if tag == "equal":
            parts.append(removed)
        if tag in ("delete", "replace"):
            parts.append(f'<del style="color:#8c1730;background:#ffe5eb">{removed}</del>')
        if tag in ("insert", "replace"):
            if tag == "replace" and removed and added and not removed[-1].isspace() and not added[0].isspace():
                parts.append(' ')
            parts.append(f'<ins style="color:#135332;background:#d9f5e4">{added}</ins>')
    return "".join(parts) + "</div>"
