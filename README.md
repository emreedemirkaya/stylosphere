# Stylosphere

Kişisel kombin asistanı. Her sabah hava durumuna ve seçtiğin tarza göre gardırobundan kombin seçer,
Telegram'dan gönderir. Bilgisayarında çalışan botla istediğin an `/kombin` komutuyla anlık kombin alırsın;
kombin kartı avatarının yanında parçaların görselleriyle gelir.

**Maliyet: 0.** Yalnızca ücretsiz servisler kullanılır: Gemini API (ücretsiz katman), Open-Meteo (anahtar
gerekmez), Telegram Bot API ve GitHub Actions. Hiçbir serviste faturalandırma açma.

## Nasıl çalışır

```
Sabah 08:00  ->  GitHub Actions  ->  hava + kombin (metin)  ->  Telegram
Her an       ->  yerel bot (bilgisayar açıkken)  ->  /kombin, butonlar, kart + avatar
```

- **Sabah bildirimi (GitHub Actions):** `scripts/morning_actions.py` hava durumunu çeker, `config/settings.yaml`
  içindeki `daily_bundle` için kombin üretir ve düz metin olarak gönderir. Fotoğraflar kullanılmaz; gardırop
  etiketleri `WARDROBE_JSON` Secret'ından okunur.
- **Yerel bot:** `scripts/run_bot.py` Telegram'ı long polling ile dinler (public adres gerekmez). Yalnızca
  `TELEGRAM_OWNER_ID` olan hesaba cevap verir. Bilgisayar kapalı/uykudaysa komutlar çalışmaz, sabah bildirimi
  etkilenmez.
- **Kombin motoru:** Önce kural filtresi (hissedilen sıcaklık, yağış saatleri, rüzgar, UV, tarz ve resmiyet),
  sonra aday kombinler arasından Gemini seçip açıklama yazar. Gemini yoksa, kota doluysa ya da 30 sn içinde
  cevap vermezse kural tabanlı yedek motor devreye girer. Gemini yalnızca gardıroptaki ID'lerle cevap verebilir,
  ID'ler doğrulanır.

## Kurulum

Gereksinim: Python 3.11+ (3.12 ile denendi).

```bash
git clone <repo-adresin> stylosphere && cd stylosphere
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # sonra .env dosyasını doldur
```

`.env` içeriği:

| Değişken | Açıklama |
|---|---|
| `GEMINI_API_KEY` | Google AI Studio'dan alınan anahtar (faturalandırmayı AÇMA) |
| `GEMINI_TEXT_MODEL` | Ana metin modeli (ör. `gemini-3.5-flash`) |
| `GEMINI_TEXT_FALLBACKS` | Yedek modeller, virgülle ayrılmış; kota dolarsa sırayla denenir |
| `GEMINI_MAX_SECONDS` | Bir kombin için Gemini'ye verilen toplam süre (varsayılan 30) |
| `GEMINI_DAILY_CALL_LIMIT` | Yerel günlük çağrı sınırı (güvenlik freni) |
| `TELEGRAM_BOT_TOKEN` | BotFather'dan alınan token |
| `TELEGRAM_OWNER_ID` | Senin Telegram chat ID'n (bota `/start` yazınca gösterilir) |

Model adları koda gömülü değildir; güncel adları `python scripts/check_models.py` ile listeleyebilirsin.
Ücretsiz katmanda görsel üretim kapalı olduğu için kartlar yerelde Pillow ile çizilir (avatar yerelde kalır).

**Telegram botu:** Telegram'da @BotFather > `/newbot` > ad ve kullanıcı adı (`bot` ile bitmeli) > token'ı `.env`'ye yaz.
Botu ilk kez `TELEGRAM_OWNER_ID` boşken başlatırsan kurulum modunda açılır; `/start` yaz, chat ID'n gelir,
`.env`'ye ekleyip botu yeniden başlat.

## Gardırop

1. Fotoğrafları `wardrobe/` altındaki klasörlere koy: `ustler`, `altlar`, `ceketler`, `montlar`,
   `ayakkabilar`, `aksesuarlar`. Her fotoğrafta tek parça, düz/açık arka plan, ön görünüm, iyi ışık.
2. `python scripts/prepare_photos.py` HEIC dosyalarını JPG'ye çevirir, yönü düzeltir, parçayı kırpar.
3. `python scripts/tag_wardrobe.py tag` her parçayı Gemini ile etiketler (kategori, renk, desen, kalıp,
   sıcaklık, su geçirmezlik, mevsim, resmiyet 1-5, uygun tarzlar). Etiketler `data/wardrobe.json` dosyasına yazılır.
   Kota biterse kaldığı yerden devam edersin; sadece yeni/değişen fotoğraflar gönderilir.
4. Kontrol ve düzeltme:
   ```bash
   python scripts/tag_wardrobe.py show                      # tablo
   python scripts/tag_wardrobe.py report                    # tarz bazında eksik parçalar
   python scripts/tag_wardrobe.py set ID styles=gunluk,spor formality=2 color=siyah
   ```
   Düzeltilebilen alanlar: `type`, `color`, `pattern`, `fit`, `warmth`, `waterproof`, `seasons`, `formality`, `styles`, `description`.
5. Kart için arka planı silinmiş görseller (isteğe bağlı): `python scripts/make_cutouts.py`
   (veya fotoğraflarını zaten düz arka planda çektiysen kart bunu otomatik yapar).
6. **Gardırobu değiştirdiysen Actions'a da yansıt:**
   ```bash
   gh secret set WARDROBE_JSON < data/wardrobe.json
   ```

**Avatar:** `avatar/avatar.jpg` olarak koy (tek kişi, tam boy, önden, sade arka plan, dikey). Arka planı yerelde
silinir (`data/avatar_cutout.png`); avatar hiçbir servise gönderilmez. Değiştirirsen otomatik yenilenir.

## Telegram komutları

| Komut | Ne yapar |
|---|---|
| `/start` | Chat ID'ni gösterir |
| `/kombin [tarz]` | Anlık kombin + kart (örn. `/kombin spor`, `/kombin yarı resmi`) |
| `/alternatif [tarz]` | Aynı hava için farklı kombin |
| `/sabah` | Sabah paketini hemen gönderir (deneme) |
| `/tarzlar`, `/tarz <ad>` | Tarzları listeler / varsayılan tarzı değiştirir |
| `/sehir <ad>` | Şehri değiştirir (örn. `/sehir Çorlu, Tekirdağ`) |
| `/saat HH:MM` | Yerel botun sabah saati (Actions saati için aşağıya bak) |
| `/toplutasima [aç\|kapat]` | Soğukta toplu taşıma ipuçları |
| `/gardirop` | Gardırop özeti ve eksikler |
| `/yardim` | Komut listesi |

Kombinin altındaki butonlarla tarz değiştirebilir, `Başka kombin` isteyebilir, `Giydim ✅` ile giydiğini
işaretleyebilirsin (son 7 gün tekrar önerilmez; geçmişe yalnızca bu buton yazar).

Botu çalıştırmak için: `python scripts/run_bot.py` (durdurmak için `Ctrl+C`).

## GitHub Actions ile sabah bildirimi

Workflow: `.github/workflows/morning.yml`. Repo Settings > Secrets and variables > Actions altında:

- **Secrets:** `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_ID`, `WARDROBE_JSON`
- **Variables:** `GEMINI_TEXT_MODEL`, `GEMINI_TEXT_FALLBACKS`

Komutla ekleme: `gh secret set ADI --body "değer"` ve `gh variable set ADI --body "değer"`.

- **Saat:** GitHub cron saati UTC'dir (Türkiye UTC+3). İş akışı hedef saatten 20 dk önce başlar, kombini
  hazırlar ve hedef saate kadar bekler (cron'lar gecikebildiği için). Saati değiştirmek için workflow'daki `cron`
  (UTC) ve `TARGET_TIME` (TR saati) değerlerini birlikte güncelle ve push'la.
- **Elle çalıştırma:** `gh workflow run morning.yml` (hemen gönderir). Sonuç: `gh run watch`.
- **Çift mesaj olmasın:** `config/settings.yaml` içinde `morning_enabled: false` olduğundan yerel bot kendi sabah
  mesajını göndermez.
- **Sınırlar:** GitHub zamanlaması en iyi çaba esaslıdır, birkaç dakika (nadiren daha fazla) gecikebilir.
  Actions mesajında kart/avatar yoktur; yerel bottaki `Giydim` geçmişi Actions ile paylaşılmaz (Actions her gün
  tarihe bağlı çeşitlilikle farklı kombin seçer). Ücretsiz planda özel repolarda aylık dakika sınırı vardır
  (günde yaklaşık 25 dk kullanılır).

## Yeni tarz ekleme

`config/styles.yaml` içinde bir blok kopyalayıp düzenle; kodda değişiklik gerekmez:

```yaml
styles:
  kokteyl:                         # anahtar: küçük harf, boşluksuz
    name: "Kokteyl"                # ekranda görünen ad
    enabled: true                  # false ise kullanılmaz
    description: "Resmi olmayan şık davetler"
    formality: [3, 4]              # parçaların uygun resmiyet aralığı (1-5)
    feels_warmer_by: [5, 8]        # isteğe bağlı: hareketli tarzlarda hissedilen sıcaklığa eklenen pay (°C)
    transit_tips: true             # false ise toplu taşıma ipucu verilmez
    requires: {ust: 2, alt: 2, ayakkabi: 1}   # eksik raporu: gerekli parça sayıları
    recommended: {ceket: 1}
    rules:                         # stilist için yazılı kurallar
      - "Tek bir vurgu parçası kullan"
```

Sonra `python scripts/tag_wardrobe.py tag --force` ile parçaları yeniden etiketle (ya da tek tek
`set ID styles=...`). Yeni tarzın botta butonu otomatik çıkar. Kategori anahtarları: `ust`, `alt`, `ceket`,
`mont`, `ayakkabi`, `aksesuar`. Sabah paketini `settings.yaml > daily_bundle` ile değiştirirsin.

## Kombin kuralları (özet)

- Sıcaklık (hissedilen, 08:00-22:00 ortalaması): 25°C üstü hafif; 18-25 tek kat; 10-18 ceket; 0-10 mont;
  0 altı mont + bere. Sporda hareketle ısınma payı eklenir. Gün içi fark 8°C'yi aşarsa çıkarılabilir katman.
- Yağmur: ihtimal %30 ve üstü ya da 0,2 mm; yağış saatleri mesajda yazılır. Rüzgar 30 km/s ve üstü.
- Renk: nötr taban, en fazla 1 vurgu rengi, en fazla 1 desenli parça. Silüet dengesi (oversize-slim).
- Tarzlar karışmaz (resmide spor parça, sporda resmi parça yok). Uygun parça yoksa dürüst uyarı verilir.

## Kota ve hata yönetimi

- Gemini kotası model başınadır; bir modelin günlük kotası dolarsa 1 saat atlanır ve sıradaki yedek modele geçilir.
- 429/500/503 hatalarında artan bekleme uygulanır, ama kombin başına toplam süre `GEMINI_MAX_SECONDS` ile sınırlıdır.
- Her çağrı `data/gemini_usage.json` içinde sayılır (`GEMINI_DAILY_CALL_LIMIT`).
- Aynı gün + aynı hava + aynı tarz + aynı gardırop için sonuçlar `data/outfit_cache.json` içinde önbelleğe alınır.
- Gemini hiç cevap vermezse kural tabanlı yedek motor kombin ve şablon açıklama üretir.
- Loglar `logs/stylosphere.log` dosyasındadır (1 MB'ta döner, 3 yedek).

## Güvenlik

- Bot yalnızca `TELEGRAM_OWNER_ID`'ye cevap verir; diğerleri loglanır ama cevap almaz.
- `.env`, `wardrobe/`, `avatar/`, `data/`, `outputs/`, `logs/` git'e girmez (`.gitignore`).
- Fotoğraflar yalnızca yerelde durur. Gemini'ye giden tek görsel veri, etiketleme sırasında küçültülmüş kıyafet
  fotoğraflarıdır; avatar hiçbir yere gönderilmez. Ücretsiz Gemini katmanında gönderilen içeriğin ürün geliştirmede
  kullanılabileceğini unutma; kıyafet fotoğraflarında yüz, evrak ya da kişisel bilgi olmasın.
- Token'ı/anahtarı sızdırdığını düşünürsen BotFather'da `/revoke` ile token'ı, AI Studio'da anahtarı yenile.

## Sorun giderme

| Sorun | Çözüm |
|---|---|
| Bot sana da cevap vermiyor | `.env` içinde `TELEGRAM_OWNER_ID` yalnızca rakam olmalı; değiştirince botu yeniden başlat |
| `Conflict: terminated by other getUpdates` | Aynı token ile iki bot çalışıyor; birini kapat |
| Kombin dakikalar sürüyor | Log'da `Kombin üretimi X sn` satırına bak; Gemini yoğunsa 30 sn sonra yedek motor devreye girer |
| `429 ... limit: 0` | O model için ücretsiz kota yok; `GEMINI_TEXT_FALLBACKS` listesindeki başka modellere geçilir |
| Sabah mesajı gelmedi | Repo > Actions sekmesinde son çalıştırmanın logunu aç (`gh run view --log`) |
| Şehir bulunamadı | `settings.yaml` içine `latitude` / `longitude` ekle ya da `/sehir ad, il` kullan |
| Kartta yanlış kırpılmış parça | `python scripts/make_cutouts.py --force` ya da fotoğrafı daha sade arka planda çek |

Eski kartları temizlemek için: `find outputs -name "*.png" -mtime +30 -delete`

## İsteğe bağlı: yerel botu bilgisayar açılınca otomatik başlatmak (macOS)

`~/Library/LaunchAgents/com.stylosphere.bot.plist` dosyası oluşturup `ProgramArguments` olarak
`.venv/bin/python` ve `scripts/run_bot.py` yollarını, `WorkingDirectory` olarak proje klasörünü ver;
`RunAtLoad` ve `KeepAlive` true olsun. Yükle: `launchctl bootstrap gui/$(id -u) <plist yolu>`; yeniden başlat:
`launchctl kickstart -k gui/$(id -u)/com.stylosphere.bot`. Bilgisayar uykuya girince bot da uyur.

## Proje yapısı

```
config/        settings.yaml, styles.yaml
src/stylosphere/  weather, wardrobe, engine, card, bot, botlib, schedule, morning, gemini_client, ...
scripts/       run_bot, tag_wardrobe, prepare_photos, make_cutouts, make_card, test_engine,
               morning_actions, check_models
tests/         pytest testleri (python -m pytest -v)
.github/workflows/morning.yml   sabah bildirimi
wardrobe/, avatar/, data/, outputs/, logs/   yerel veriler (git'e girmez)
```