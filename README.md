# Bulut Model

Ekran kartın yetmediğinde büyük bir Ollama modelini, saatlik kiralanan bir ekran kartında çalıştırır.
Vast.ai'de uygun makineyi bulur, sen fiyatı onaylayınca kiralar, modeli kurar ve bu bilgisayara
`http://127.0.0.1:11435` adresinden bağlar. İşin bitince makineyi siler.

**[Windows paketini indir](https://github.com/bartualperen/bulut-model/releases)** (Windows 10/11, deneme sürümü)

![Sohbet ekranı: solda modelle sohbet, sağda harcama, kalan süre ve bitirme düğmesi](paket/ekran.jpg)

## Pencere uygulaması

**Windows 10/11:** [Releases](https://github.com/bartualperen/bulut-model/releases) sayfasındaki zip'i indir ve tamamını
bir klasöre çıkar. Python ya da başka bir şey kurman gerekmez.

1. `Kontrol.bat` hiçbir şey kiralamadan bu bilgisayarda her şeyin çalışıp çalışmadığına bakar.
2. `BulutModel.bat` programı açar.

- Windows "kişisel bilgisayarınızı korudu" derse: **Ek bilgi > Yine de çalıştır**.
- Program ilk açılışta Vast.ai hesabını bağlamayı adım adım anlatır. Herkes **kendi** hesabını ve kredisini kullanır.
- Model seç, makineyi ve fiyatı onayla, 5–15 dakika bekle, pencerede sohbet et. Aynı anda başka programlar da
  gösterilen Ollama adresini kullanabilir.
- **Pencereyi kapatmak makineyi kapatmaz**, ücret işlemeye devam eder. Bitirmek için **Bitir ve makineyi sil**'e bas.
  Unutursan makine kullanılmayınca (30 dk) ya da süresi dolunca kendini siler.

**Linux:** Depoyu indirip `./bulut-model pencere` çalıştır (Python 3.12 ve OpenSSH yeterli).

Pencere, bilgisayarındaki Edge ya da Chrome ile açılan yerel bir sayfadır; internetten ya da ağdan erişilemez.
Ayarlar ve anahtar Windows'ta `%LOCALAPPDATA%\bulut-model` klasöründedir.

### Windows paketini üretmek

Windows gerekmez. Python'un [taşınabilir paketini](https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip)
indirip şunu çalıştır; sonuç `dist/` klasörüne yazılır:

```bash
python3 paket/zip_yap.py python-3.14.11-embed-amd64.zip
```

Tek dosyalık `.exe` isteyen Windows'ta `pyinstaller paket/BulutModel.spec` kullanabilir (henüz denenmedi).

## Komut satırı

Python 3 ve `ssh` dışında bir şey gerekmez. Pencereyle aynı oturumu gösterir. Ollama Desktop Manager'ın **Cloud**
sayfası da bu aracı kullanır; onunla kurulduysa komut `bulut-model` olarak her yerden çalışır.

## İlk kurulum (bir kez)

1. Vast.ai'de hesap aç, kredi yükle. Otomatik yüklemeyi (auto billing) kapalı tut.
2. <https://cloud.vast.ai/manage-keys/> sayfasından API anahtarı al. Yetki seçebiliyorsan
   `misc`, `user_read`, `instance_read` ve `instance_write` yeterli.
3. `bulut-model kur` çalıştırıp anahtarı yapıştır (ekranda görünmez).

## Kullanım

| Komut | Ne yapar |
|---|---|
| `bulut-model pencere` | Pencere uygulamasını açar |
| `bulut-model kontrol` | Bu bilgisayarda gerekenler çalışıyor mu bakar, kiralamaz |
| `bulut-model ara qwen3:32b` | Uygun makineleri ve fiyatı gösterir, **kiralamaz** |
| `bulut-model baslat qwen3:32b` | Fiyatı gösterir, onayınla kiralar ve modeli açar |
| `bulut-model durum` | Kalan süre, tahmini harcama, açık kalmış makineler |
| `bulut-model baglan` | Bilgisayar yeniden başladıysa bağlantıyı geri kurar |
| `bulut-model baglam [MODEL]` | Açık makinedeki modeli GPU'ya sığan en büyük bağlama getirir (`--token 32768`: sabit değer) |
| `bulut-model uzat 2` | Açık oturumu 2 saat uzatır; model kesilmez, `max_oturum_usd` sınırı aşılmaz |
| `bulut-model ayar oto_uzat=0` | Kullanılırken kendiliğinden uzatmayı kapatır (aşağıya bak) |
| `bulut-model iptal` | Süren kurulumu durdurur ve makineyi siler |
| `bulut-model ayar saat=2` | Kalıcı sınırları gösterir ya da değiştirir |
| `bulut-model bitir` | Makineyi siler ve silindiğini doğrular |

Seçenekler: `--saat 2`, `--max-saatlik 0.40`, `--max-oturum 1.50`, `--baglam 16384`, `--port 11436`. Bağlam verilmezse makinede ölçülüp GPU'ya sığan en büyüğü ayarlanır.

Ollama Manager, oradan başlatılan oturuma kendiliğinden geçer. Terminalden başlattıysan sol alttaki **Cloud**'a bas.

## Para güvenliği

- Varsayılan sınırlar: en çok **$0,60/saat**, oturum başına **$3**, **3 saat**, 30 dk boşta kalma.
  Kredi azsa süre ona göre kısalır.
- Makine **kendi içinden** de kendini siler (süre dolunca, boşta kalınca, kurulum yarım kalınca).
  Bu bilgisayar kapalı olsa da çalışır. Bu yetki doğrulanmadan makine kullanılmaz.
- Kendini silemezse bu bilgisayardaki arka plan süreci siler.
- Kurulum bozulursa ya da Ctrl-C'ye basarsan makine silinir ve silindiği kontrol edilir.
- Araç yalnızca kendi `bulut-model-` etiketli makinelerine dokunur.
- "SİLİNEMEDİ" uyarısı görürsen <https://cloud.vast.ai/instances/> sayfasından elle sil.
- **Otomatik uzatma:** Bitişe 10 dakika kala son 15 dakikada model kullanıldıysa süre birer saat uzar. Toplam harcama
  `max_oturum_usd` sınırını aşamaz; sınır oturum sürerken de değiştirilebilir. Makine uzatılamıyorsa silinir ve aynı
  model aynı adreste yeni bir makinede açılır (arada birkaç dakika kesinti olur). Bu bilgisayar kapalıysa uzatma olmaz,
  makine süresinde silinir. Kapatmak için: `bulut-model ayar oto_uzat=0`

Ucuz ama yavaş eski kartlar (örneğin Tesla P40) elenir; sınır `min_bellek_hizi` ayarıdır.

Harcama tahminidir. Yanıtların yükleme trafiği ve Vast.ai'nin kendi hesabı küçük fark yaratabilir.

## Gizlilik

Ollama internete açılmaz, yalnızca SSH tünelinden erişilir. API anahtarın makineye gönderilmez.
Yine de makine başkasına aittir: gerçek müşteri verisi gönderme.

## Kalıcı ayarlar

`~/.config/bulut-model/config.json`, Windows'ta `%LOCALAPPDATA%\bulut-model\config.json` (hepsi isteğe bağlı):

```json
{"max_saatlik_usd": 0.4, "max_oturum_usd": 2, "saat": 2, "bosta_dakika": 20, "haric_ulkeler": ["CN"]}
```

## Test

`tests/calistir.sh` sahte bir Vast.ai ile çalışır, kredi harcamaz. Windows'ta: `pip install pytest asyncssh`, sonra
`python -m pytest tests/test_sistem.py tests/test_secim.py tests/test_pencere.py`.
