"use strict";
const $ = id => document.getElementById(id);
const ONERI = [
  ["qwen3.8:27b", 17.7, "Genel amaçlı"], ["qwen3-coder:30b", 18.6, "Kod yazma"], ["gemma4:31b", 20.4, "Genel amaçlı, çok dilli"],
  ["gpt-oss:20b", 13.8, "Küçük ve hızlı"], ["deepseek-r1:32b", 19.9, "Adım adım düşünür"], ["mistral-small3.2:24b", 15.2, "Genel amaçlı, hafif"]];
const DURAKLAR = ["Makine kiralanıyor", "Makine açılıyor", "Güvenli bağlantı ve silme koruması kuruluyor", "Model indiriliyor", "Model ekran kartına yükleniyor"];
const GORUNUM = ["yukleniyor", "kurulum", "secim", "ilerleme", "sorun", "hazir"];

let jeton = "", D = null, okundu = 0, kopuk = "", sonuc = null, istek = null, gecmis = [], etiket = null;
let uyarilar = {}, gizlenen = new Set(), beklenen = null;

// ── yardımcılar ──
function el(ad, ozellik = {}, ...cocuk) {
  const e = document.createElement(ad);
  for (const [k, v] of Object.entries(ozellik)) k === "on" ? e.addEventListener("click", v) : k in e ? e[k] = v : e.setAttribute(k, v);
  e.append(...cocuk);
  return e;
}
const say = (v, n = 0) => Number(v || 0).toLocaleString("tr-TR", { minimumFractionDigits: n, maximumFractionDigits: n });
const usd = (v, n = 2) => "$" + say(v, n);
const saatte = sn => new Date(sn * 1000).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
function sure(sn) {
  const dk = Math.max(0, Math.round(sn / 60));
  return dk < 60 ? dk + " dk" : dk % 60 ? `${Math.floor(dk / 60)} sa ${dk % 60} dk` : dk / 60 + " saat";
}
const gecen = () => (Date.now() - okundu) / 1000;
const simdi = () => D.simdi + gecen();
const harcanan = () => D.tahmini_usd + (D.acik ? gecen() / 3600 * D.oturum.dph : 0);

async function cagir(ad, veri = {}, ek = {}) {
  let y;
  try {
    y = await fetch("/api/" + ad, { method: "POST", headers: { "X-Jeton": jeton }, body: JSON.stringify(veri), ...ek });
  } catch (e) {
    if (e.name !== "AbortError") $("kapandi").hidden = false;
    throw e;
  }
  if (!y.ok) throw new Error((await y.json().catch(() => ({}))).hata || "Beklenmeyen hata (" + y.status + ")");
  return ek.signal ? y : y.json();
}

function uyar(ad, metin, ...dugme) {
  if (metin ? uyarilar[ad]?.metin === metin : !uyarilar[ad]) return;
  if (metin) uyarilar[ad] = { metin, dugme }; else delete uyarilar[ad];
  $("uyarilar").replaceChildren(...Object.entries(uyarilar).map(([k, u]) =>
    el("div", { className: k === "bilgi" ? "" : "kotu" }, el("span", { textContent: u.metin }), ...u.dugme,
      ...(u.dugme.length ? [] : [el("button", { className: "ikinci", textContent: "Tamam", on: () => uyar(k) })]))));
}

// Düğme iş bitene kadar kapalı kalır, hata üstte görünür.
async function yap(dugme, yazi, is) {
  const eski = dugme.textContent;
  dugme.disabled = true;
  dugme.textContent = yazi;
  uyar("hata");
  try { return await is(); } catch (e) { if (e.name !== "AbortError" && e.name !== "TypeError") uyar("hata", e.message); }
  finally { dugme.disabled = false; dugme.textContent = eski; }
}

// ── durum ──
async function oku(tam) {
  try {
    const y = await cagir("durum", { tam });
    D = { ...D, ...y };
    okundu = Date.now();
    if (tam) kopuk = "";
  } catch (e) {
    if (tam && e.name !== "TypeError") kopuk = e.message; else if (!D) uyar("hata", e.message);
  }
  ciz();
}

function gorunum() {
  if (!D) return "yukleniyor";
  const i = D.ilerleme || {};
  if (i.durum === "calisiyor" && ["baslat", "bitir"].includes(i.islem)) return "ilerleme";
  if (D.acik) return D.oturum.asama === "hazir" ? "hazir" : "sorun";
  return D.anahtar ? "secim" : "kurulum";
}

function ciz() {
  const g = gorunum();
  for (const x of GORUNUM) $("g-" + x).hidden = x !== g;
  if (!D) return;
  const i = D.ilerleme || {}, o = D.oturum || {}, a = D.ayarlar;
  $("ayar-ac").hidden = !D.anahtar;
  $("kredi").hidden = D.kredi == null || !D.anahtar;
  $("kredi").textContent = "Kredi " + usd(D.kredi);
  uyar("ag", kopuk && D.anahtar ? "Bilgiler güncel olmayabilir. " + kopuk : "", dugme("Yeniden dene", () => oku(true)));
  uyar("ssh", D.ssh ? "" : "Programın çalışması için OpenSSH istemcisi gerekiyor. Windows'ta: Ayarlar > Sistem > İsteğe bağlı özellikler > Özellik ekle > OpenSSH İstemcisi. Kurduktan sonra programı yeniden aç.", dugme("Kontrol et", () => oku(false)));
  const kalan = (D.acik_kalan || []).length;
  uyar("kalan", kalan && ["secim", "hazir"].includes(g) ? `Önceden açık kalmış ${kalan} makine var, ücret işliyor olabilir.` : "",
    dugme("Vast.ai'de bak", () => cagir("ac", { ne: "makineler" })), ...(g === "secim" ? [dugme("Sil", bitir, "tehlike")] : []));
  uyar("tunel", g === "hazir" && !D.tunel && !beklenen ? "Bu bilgisayarın makineyle bağlantısı kapalı. Makine açık ve ücret işliyor." : "",
    dugme("Yeniden bağlan", e => yap(e.target, "Bağlanıyor…", async () => { await cagir("baglan"); await oku(false); })));
  if (g === "secim" && i.islem === "baslat" && i.durum === "hata" && !gizlenen.has(i.zaman) && D.simdi - i.zaman < 3600)
    uyar("islem", i.hata, dugme("Tamam", () => { gizlenen.add(i.zaman); uyar("islem"); }));
  else uyar("islem");

  if (g === "ilerleme") cizIlerleme(i);
  if (g === "secim") {
    $("sinirlar").replaceChildren(`Sınırların: saatte en çok ${usd(a.max_saatlik_usd)}, oturum başına en çok ${usd(a.max_oturum_usd)} ve ${sure(a.saat * 3600)}. Kullanılmayan makine ${a.bosta_dakika} dakika sonra silinir. `,
      el("button", { className: "bag", textContent: "Değiştir", on: ayarAc }));
    $("son-oturum").textContent = o.model ? `Son oturum: ${o.model}, ${D.kapanis}, yaklaşık ${usd(D.tahmini_usd)}.` : "";
  }
  if (g === "hazir") {
    if (etiket !== o.etiket) { etiket = o.etiket; temizle(); if (!D.gpu) oku(true); }
    cizTaksimetre();
    uyar("bilgi", i.uyari && !gizlenen.has(i.uyari) ? i.uyari : "", dugme("Tamam", () => { gizlenen.add(i.uyari); uyar("bilgi"); }));
  } else uyar("bilgi");
}
const dugme = (yazi, on, sinif = "ikinci") => el("button", { className: sinif, textContent: yazi, on });

function cizIlerleme(i) {
  const siliniyor = i.islem === "bitir" || i.temizlik || beklenen === "iptal";
  $("i-baslik").textContent = i.islem === "bitir" ? "Makine siliniyor" : siliniyor ? "Kurulum durduruluyor" : i.model + " hazırlanıyor";
  $("i-alt").textContent = siliniyor ? "Silindiği Vast.ai'den doğrulanana kadar bekleniyor."
    : [i.gpu, i.dph && usd(i.dph, 3) + "/saat", i.deneme > 1 && i.deneme + ". makine", i.basla && sure(D.simdi - i.basla) + " geçti"].filter(Boolean).join(", ");
  $("i-adimlar").hidden = siliniyor;
  $("i-iptal").hidden = siliniyor;
  $("i-not").textContent = siliniyor ? i.metin : "Genellikle 5–15 dakika sürer. Pencereyi kapatabilirsin, kurulum devam eder. Bir sorun çıkarsa makine kendiliğinden silinir.";
  const n = i.adim || 0;
  $("i-adimlar").replaceChildren(...DURAKLAR.map((ad, k) => {
    const li = el("li", { className: k + 1 < n ? "bitti" : k + 1 === n || (!n && !k) ? "simdi" : "" }, n || k ? ad : "Uygun makine aranıyor");
    if (k + 1 === n) {
      if (i.toplam) li.append(el("small", { textContent: `${say(i.inen / 1e9, 1)} / ${say(i.toplam / 1e9, 1)} GB` }), el("progress", { max: i.toplam, value: i.inen }));
      else if (n === 5) li.append(el("small", { textContent: i.metin }));
    }
    return li;
  }));
}

function cizTaksimetre() {
  const o = D.oturum, h = harcanan(), sinir = o.butce || D.ayarlar.max_oturum_usd, kalan = o.bitis - simdi();
  const [tam, kesir] = say(h, 4).split(",");
  $("t-model").textContent = o.model;
  $("t-gpu").textContent = o.gpu;
  $("t-tutar").replaceChildren("$" + tam + "," + kesir.slice(0, 2), el("small", { textContent: kesir.slice(2) }));
  $("t-sinir").value = Math.min(1, h / sinir);
  $("t-saatlik").textContent = usd(o.dph, 3) + "/saat";
  $("t-sinir-yazi").textContent = "sınır " + usd(sinir);
  $("t-kalan").textContent = kalan > 0 ? sure(kalan) : "doldu";
  $("t-bitis").textContent = saatte(o.bitis);
  $("t-baglam").textContent = o.baglam ? say(o.baglam) + " token" : "bilinmiyor";
  $("t-vram").textContent = D.gpu ? `${say(D.gpu.vram_mib / 1024, 1)} / ${say(D.gpu.vram_toplam_mib / 1024)} GB` : "okunuyor…";
  $("t-adres").textContent = "http://127.0.0.1:" + o.yerel_port;
}

// ── model seçimi ──
$("oneriler").append(...ONERI.map(([ad, gb, ne]) => el("button", { type: "button", on: () => { $("model").value = ad; ara(); } },
  el("b", { textContent: ad }), el("span", { textContent: `${ne}, ${say(gb, 1)} GB` }))));

async function ara() {
  const model = $("model").value.trim(), d = $("f-ara").querySelector("button");
  if (!model || d.disabled) return;
  for (const b of $("oneriler").children) b.setAttribute("aria-pressed", b.firstChild.textContent === model);
  $("sonuclar").hidden = true;
  await yap(d, "Aranıyor…", async () => {
    sonuc = await cagir("ara", { model });
    $("sonuc-baslik").textContent = `${sonuc.model} için uygun makineler`;
    $("sonuc-alt").textContent = `Model ${say(sonuc.boyut / 1e9, 1)} GB, en az ${say(Math.ceil(sonuc.vram / 1024))} GB ekran kartı belleği gerekiyor. Toplamı en ucuza gelen üstte.`;
    $("teklifler").replaceChildren(...sonuc.teklifler.map(t => el("li", {},
      el("div", {}, el("b", { textContent: `${t.gpu}, ${t.vram_gb} GB` }),
        el("small", { textContent: `${t.konum || "Konum bilinmiyor"}, güvenilirlik %${say(t.guvenilirlik * 100, 1)}, model ~${t.indirme_dk} dakikada iner` })),
      el("div", { className: "fiyat" }, el("b", { textContent: usd(t.dph, 3) + "/saat" }), el("small", { textContent: `${sure(t.saat * 3600)} için en çok ${usd(t.en_cok_usd)}` })),
      el("button", { className: "ikinci", textContent: "Kirala", on: () => kirala(t) }))));
    $("sonuclar").hidden = false;
    $("sonuclar").scrollIntoView({ block: "nearest" });
  });
}
$("f-ara").addEventListener("submit", e => { e.preventDefault(); ara(); });

function ozet(kutu, ...satir) { kutu.replaceChildren(...satir.map(([a, b]) => el("div", {}, el("span", { textContent: a }), el("span", { textContent: b })))); }
function sor(ad) {
  const d = $(ad);
  d.returnValue = "";
  d.showModal();
  return new Promise(r => d.addEventListener("close", () => r(d.returnValue === "evet"), { once: true }));
}

async function kirala(t) {
  const a = D.ayarlar;
  ozet($("k-ozet"), ["Model", sonuc.model], ["Makine", `${t.gpu}, ${t.konum || "konum bilinmiyor"}`], ["Saatlik ücret", usd(t.dph, 3)], [`${sure(t.saat * 3600)} için en çok`, usd(t.en_cok_usd)]);
  $("k-not").textContent = `Makine o sırada kapılırsa ya da açılmazsa, saati en çok ${usd(t.tavan, 3)} olan başka biri kiralanır. `
    + `${a.bosta_dakika} dakika kullanılmazsa kendini siler.` + (a.oto_uzat ? ` Süre dolarken modeli kullanıyorsan toplam ${usd(a.max_oturum_usd)} sınırına kadar kendiliğinden uzar.` : "");
  if (!await sor("d-kirala")) return;
  const d = [...$("teklifler").querySelectorAll("button")];
  d.forEach(b => b.disabled = true);
  uyar("hata");
  try { await cagir("baslat", { model: sonuc.model, teklif: t.id, tavan: t.tavan }); $("sonuclar").hidden = true; }
  catch (e) { uyar("hata", e.message); }
  d.forEach(b => b.disabled = false);
  oku(false);
}

$("i-iptal").addEventListener("click", async () => {
  beklenen = "iptal"; ciz();
  try { await cagir("iptal"); } catch (e) { beklenen = null; uyar("hata", e.message); }
});

// ── oturum ──
async function bitir() {
  const kalan = (D.acik_kalan || []).length;
  $("b-metin").textContent = (D.acik ? "Kiralanan makine ve içindeki model silinir, ücret durur. " : "Açık kalan makineler silinir, ücret durur. ")
    + (D.acik && kalan ? `Önceden açık kalmış ${kalan} makine de silinir. ` : "") + "Bu bilgisayardaki dosyalara dokunulmaz.";
  if (!await sor("d-bitir")) return;
  istek?.abort();
  uyar("hata");
  try { await cagir("bitir", { hepsi: kalan > 0 }); } catch (e) { uyar("hata", e.message); }
  oku(false);
}
$("t-bitir").addEventListener("click", bitir);
$("s-sil").addEventListener("click", bitir);

$("t-uzat").addEventListener("click", async () => {
  const o = D.oturum, toplam = harcanan() + (Math.max(0, o.bitis - simdi()) / 3600 + 1) * o.dph, sinir = D.ayarlar.max_oturum_usd;
  ozet($("u-ozet"), ["Yeni silinme saati", saatte(o.bitis + 3600)], ["Ek ücret", "yaklaşık " + usd(o.dph)], ["Oturum toplamı en çok", usd(toplam)]);
  $("u-evet").disabled = toplam > sinir;
  $("u-not").textContent = toplam > sinir ? `Oturum sınırın ${usd(sinir)}. Uzatmak için önce Ayarlar'dan bu sınırı yükselt.` : "Model bu sırada çalışmaya devam eder.";
  if (await sor("d-uzat")) yap($("t-uzat"), "Uzatılıyor…", async () => { await cagir("uzat", { saat: 1 }); await oku(false); });
});
$("t-adres").addEventListener("click", async e => {
  const adres = e.target.textContent;
  try { await navigator.clipboard.writeText(adres); e.target.textContent = "Kopyalandı"; setTimeout(ciz, 1500); } catch { getSelection().selectAllChildren(e.target); }
});

// ── sohbet ──
function temizle() {
  istek?.abort();
  gecmis = [];
  $("mesajlar").replaceChildren($("bos-sohbet"));
  $("bos-sohbet").hidden = false;
}
$("yeni-sohbet").addEventListener("click", () => { temizle(); $("yazi").focus(); });

function satirici(kutu, metin) {  // `kod` ve **kalın**; her şey düz metin olarak eklenir
  for (const p of metin.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
    if (/^`.+`$/.test(p)) kutu.append(el("code", { textContent: p.slice(1, -1) }));
    else if (/^\*\*.+\*\*$/.test(p)) kutu.append(el("b", { textContent: p.slice(2, -2) }));
    else if (p) kutu.append(p);
  }
}
function bicimle(metin) {
  const cikti = [];
  metin.split(/^\s*```/m).forEach((parca, n) => {
    if (n % 2) return cikti.push(el("pre", {}, el("code", { textContent: parca.replace(/^[^\n]*\n?/, "").replace(/\n$/, "") })));
    for (const p of parca.split(/\n\s*\n/)) {
      const m = p.replace(/^\n+|\s+$/g, "");
      if (!m) continue;
      const baslik = m.match(/^#{1,6} +([^\n]+)\n?/);
      if (baslik) { const h = el("h3"); satirici(h, baslik[1]); cikti.push(h); }
      const kalan = baslik ? m.slice(baslik[0].length) : m;
      if (kalan) { const e = el("p"); satirici(e, kalan); cikti.push(e); }
    }
  });
  return cikti;
}

async function gonder() {
  const metin = $("yazi").value.trim();
  if (!metin || istek) return;
  $("yazi").value = ""; boyla();
  $("bos-sohbet").hidden = true;
  gecmis.push({ role: "user", content: metin });
  const kutu = $("mesajlar"), govde = el("div"), dusunce = el("div"), ozetY = el("summary", { textContent: "Düşünüyor…" });
  const dusun = el("details", { hidden: true }, ozetY, dusunce), alt = el("footer", { textContent: "Yanıt bekleniyor…" });
  kutu.append(el("div", { className: "ben", textContent: metin }), el("article", { className: "model" }, dusun, govde, alt));
  kutu.scrollTop = kutu.scrollHeight;
  const bu = istek = new AbortController(), basla = Date.now(), gonderilen = gecmis;
  $("gonder").textContent = "Durdur";
  let yanit = "", dusunme = "", son = null, hata = "", cizildi = 0;
  const goster = bitti => {
    const altta = kutu.scrollHeight - kutu.scrollTop - kutu.clientHeight < 80;
    if (dusunme) { dusun.hidden = false; dusunce.textContent = dusunme; }
    govde.replaceChildren(...bicimle(yanit));
    if (yanit && dusunme && ozetY.textContent === "Düşünüyor…") ozetY.textContent = `${say(Math.max(1, (Date.now() - basla) / 1000))} saniye düşündü`;
    if (!bitti) alt.textContent = yanit || dusunme ? "Yazıyor…" : "Yanıt bekleniyor…";
    if (altta) kutu.scrollTop = kutu.scrollHeight;
    cizildi = Date.now();
  };
  try {
    const y = await cagir("sohbet", { mesajlar: gonderilen }, { signal: bu.signal });
    const okuyucu = y.body.pipeThrough(new TextDecoderStream()).getReader();
    let artik = "";
    for (;;) {
      const { value, done } = await okuyucu.read();
      const satirlar = (artik + (value || "")).split("\n");
      artik = done ? "" : satirlar.pop();
      for (const s of satirlar) {
        if (!s.trim()) continue;
        const v = JSON.parse(s);
        if (v.error) hata = v.error;
        yanit += v.message?.content || "";
        dusunme += v.message?.thinking || "";
        if (v.done) son = v;
      }
      if (done) break;
      if (Date.now() - cizildi > 80) goster(false);
    }
    if (!son && !hata) hata = "Bağlantı koptu, yanıt yarım kaldı.";
  } catch (e) {
    if (e.name !== "AbortError") hata = e.name === "TypeError" ? "Bağlantı koptu, yanıt yarım kaldı." : e.message;
  }
  goster(true);
  if (yanit) gonderilen.push({ role: "assistant", content: yanit }); else gonderilen.pop();
  alt.replaceChildren();
  if (hata) alt.append(el("span", { className: "hata", textContent: hata }));
  else if (son?.eval_duration) alt.append(el("span", { textContent: `${say(son.eval_count / son.eval_duration * 1e9)} token/sn` }));
  else if (!son) alt.append(el("span", { textContent: "Durduruldu" }));
  if (yanit) alt.append(el("button", { type: "button", className: "bag", textContent: "Kopyala", on: async e => { await navigator.clipboard.writeText(yanit); e.target.textContent = "Kopyalandı"; } }));
  if (istek === bu) { istek = null; $("gonder").textContent = "Gönder"; }
}
$("f-sohbet").addEventListener("submit", e => { e.preventDefault(); istek ? istek.abort() : gonder(); });
$("yazi").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); gonder(); }
  if (e.key === "Escape") istek?.abort();
});
function boyla() { const y = $("yazi"); y.style.height = "auto"; y.style.height = y.scrollHeight + 2 + "px"; }
$("yazi").addEventListener("input", boyla);

// ── anahtar ve ayarlar ──
$("f-anahtar").addEventListener("submit", e => {
  e.preventDefault();
  yap(e.target.querySelector("button"), "Deneniyor…", async () => {
    await cagir("kur", { anahtar: $("anahtar").value });
    $("anahtar").value = "";
    await oku(true);
  });
});
function ayarAc() {
  const a = D.ayarlar, f = $("f-ayar");
  for (const g of f.querySelectorAll("input")) {
    if (g.type === "checkbox") g.checked = !!a[g.name];
    else g.value = Array.isArray(a[g.name]) ? a[g.name].join(", ") : String(a[g.name]).replace(".", ",");
  }
  $("a-hata").hidden = true;
  $("a-anahtar").hidden = D.acik;
  $("d-ayar").showModal();
}
$("ayar-ac").addEventListener("click", ayarAc);
$("a-kapat").addEventListener("click", () => $("d-ayar").close());
$("f-ayar").addEventListener("submit", async e => {
  e.preventDefault();
  const yeni = {};
  for (const g of e.target.querySelectorAll("input")) {
    if (g.type === "checkbox") yeni[g.name] = g.checked ? 1 : 0;
    else if (g.name === "haric_ulkeler") yeni[g.name] = g.value.toUpperCase().split(/[\s,]+/).filter(Boolean);
    else yeni[g.name] = g.value.trim() ? Number(g.value.trim().replace(",", ".")) : null;
  }
  const bozuk = Object.entries(yeni).find(([, v]) => v === null || Number.isNaN(v));
  try {
    if (bozuk) throw new Error("Bu alana bir sayı yaz: " + e.target.elements[bozuk[0]].closest("label").firstChild.textContent);
    await cagir("ayar", yeni);
    $("d-ayar").close();
    $("sonuclar").hidden = true;
    oku(false);
  } catch (h) { $("a-hata").textContent = h.message; $("a-hata").hidden = false; }
});
$("a-anahtar").addEventListener("click", async () => {
  try { await cagir("anahtar_sil"); $("d-ayar").close(); oku(false); }
  catch (h) { $("a-hata").textContent = h.message; $("a-hata").hidden = false; }
});
document.addEventListener("click", e => {
  const ne = e.target.closest("[data-ac]")?.dataset.ac;
  if (ne) cagir("ac", { ne }).catch(() => {});
});

// ── açılış ──
async function dongu(tam, ara) {
  for (;;) {
    await new Promise(r => setTimeout(r, ara()));
    if (!$("kapandi").hidden) return;
    if (!tam || D?.anahtar) await oku(tam);
    if (!tam && gorunum() !== "ilerleme") beklenen = null;
  }
}
(async () => {
  try {
    const kod = location.hash.slice(1);
    if (kod) {
      jeton = (await cagir("giris", { kod })).jeton;
      sessionStorage.jeton = jeton;
      history.replaceState(null, "", "/");
    } else jeton = sessionStorage.jeton || "";
    // Bu bağlantı kapanınca program pencerenin kapandığını anlar.
    fetch("/api/canli", { method: "POST", headers: { "X-Jeton": jeton }, body: "{}" }).then(async y => {
      if (y.ok) for (const o = y.body.getReader(); !(await o.read()).done;);
    }).catch(() => {}).finally(() => { $("kapandi").hidden = false; });
    await oku(false);
    if (D?.anahtar) oku(true);
    dongu(false, () => gorunum() === "ilerleme" ? 1000 : 3000);
    dongu(true, () => 20000);
    setInterval(() => { if (D && gorunum() === "hazir" && $("t-adres").textContent !== "Kopyalandı") cizTaksimetre(); }, 1000);
  } catch (e) { uyar("hata", e.message); }
})();
