import os
from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

print("== Kullanılabilir modeller ==")
for m in client.models.list():
    actions = ",".join(m.supported_actions or [])
    print(f"{m.name:55} {actions}")

text_model = os.environ["GEMINI_TEXT_MODEL"]
print(f"\n== Test: {text_model} ==")
try:
    r = client.models.generate_content(model=text_model, contents="Tek kelime: merhaba de.")
    print("OK:", r.text)
except Exception as e:
    print("HATA:", e)