"""Gemini API sarmalayıcısı.

- Günlük çağrı sayacı (yerel güvenlik freni)
- 429/500/503 için artan bekleme (exponential backoff)
- Bir modelin günlük kotası dolarsa .env'deki yedek modellere geçiş
Model adları koda gömülü değil: GEMINI_TEXT_MODEL ve GEMINI_TEXT_FALLBACKS (virgülle ayrılmış).
"""
import json
import os
import time
from datetime import date

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from stylosphere.config import ROOT

load_dotenv(ROOT / ".env")
USAGE_FILE = ROOT / "data" / "gemini_usage.json"


class QuotaExceeded(Exception):
    """Bir modelin ücretsiz günlük kotası doldu (veya bu model için kota yok)."""


class LocalLimitReached(QuotaExceeded):
    """Kendi koyduğumuz günlük çağrı sınırı doldu (modeller arası geçişle çözülmez)."""


def calls_today() -> int:
    try:
        data = json.loads(USAGE_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return 0
    return data.get(date.today().isoformat(), 0)


class GeminiClient:
    def __init__(self, api_key: str | None = None, text_model: str | None = None,
                 daily_limit: int | None = None, fallbacks: list[str] | None = None):
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        primary = text_model or os.environ["GEMINI_TEXT_MODEL"]
        if fallbacks is None:
            fallbacks = [m.strip() for m in os.environ.get("GEMINI_TEXT_FALLBACKS", "").split(",") if m.strip()]
        self.models = list(dict.fromkeys([primary, *fallbacks]))
        self.daily_limit = daily_limit or int(os.environ.get("GEMINI_DAILY_CALL_LIMIT", "200"))
        self._exhausted: set[str] = set()      # bu çalıştırmada kotası dolan modeller

    @property
    def text_model(self) -> str:
        return self.models[0]

    def _count_call(self) -> None:
        used = calls_today()
        if used >= self.daily_limit:
            raise LocalLimitReached(f"Günlük çağrı limiti doldu ({used}/{self.daily_limit}).")
        USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        USAGE_FILE.write_text(json.dumps({date.today().isoformat(): used + 1}))

    def _generate_one(self, model, contents, config, schema, retries):
        for attempt in range(retries):
            self._count_call()
            try:
                r = self.client.models.generate_content(model=model, contents=contents, config=config)
                if schema is None:
                    return r.text
                return r.parsed if r.parsed is not None else schema.model_validate_json(r.text)
            except errors.APIError as e:
                msg = str(e)
                if e.code == 429 and ("limit: 0" in msg or "PerDay" in msg or "per day" in msg):
                    raise QuotaExceeded(f"{model}: ücretsiz günlük kota doldu veya kota yok.\n{msg[:400]}") from e
                if e.code in (429, 500, 503) and attempt < retries - 1:
                    wait = 5 * 2 ** attempt
                    print(f"  {model} {e.code}, {wait} sn bekleniyor...")
                    time.sleep(wait)
                    continue
                raise
        raise RuntimeError("Gemini çağrısı başarısız oldu")

    def generate(self, contents, schema=None, retries: int = 5, temperature: float = 0.2):
        """schema (pydantic sınıfı) verilirse doğrulanmış nesne, verilmezse metin döndürür."""
        config = types.GenerateContentConfig(temperature=temperature)
        if schema is not None:
            config.response_mime_type = "application/json"
            config.response_schema = schema
        last_error = None
        for model in self.models:
            if model in self._exhausted:
                continue
            try:
                return self._generate_one(model, contents, config, schema, retries)
            except LocalLimitReached:
                raise
            except QuotaExceeded as e:
                print(f"  {model} kotası doldu, sonraki modele geçiliyor...")
                self._exhausted.add(model)
                last_error = e
        raise last_error or QuotaExceeded("Hiçbir modelde kota kalmadı.")